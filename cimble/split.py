"""Explicit, backed-up extraction of one Markdown memory section (POSIX)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import uuid
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .check import BACKLINK_RE, _first_nonempty_line, _strip_frontmatter
from .config import resolve_config, tomllib

SLUG = r"[a-z0-9]+(?:[-_][a-z0-9]+)*"
NOTE = rf"{SLUG}\.md"
SOURCE_NOTE = rf"(?:{NOTE}|README\.md)"
SOURCE = rf"memory/(?:{SLUG}/)*{SOURCE_NOTE}"
HISTORY = re.compile(rf"History: ({SLUG}) — (.+)")
DIGEST = re.compile(r"[0-9a-f]{64}")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
HEADING = re.compile(r"(#{1,6}) (\S.*)")
CODE = r"(?<![\\`])(?P<ticks>`+)(?!`)[^\n]*?(?<!`)(?P=ticks)(?!`)"
CODE_SPAN = re.compile(CODE)
LINK_TOKEN = re.compile(CODE + r"|\[[^\[\]\n]*\]\((?P<target>[^)\n]+)\)|[\[\]]")


class SplitError(ValueError):
    pass


def _absolute(value: str) -> Path:
    path = Path(value).absolute()
    if ".." in path.parts or path.anchor != "/":
        raise SplitError("project and backup paths must not traverse '..'")
    return path


@contextmanager
def _dir(path: Path | str, parent: int | None = None):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _path_dir(path: Path):
    with ExitStack() as stack:
        fd = stack.enter_context(_dir("/"))
        for part in path.parts[1:]:
            fd = stack.enter_context(_dir(part, fd))
        yield fd


@dataclass(frozen=True)
class File:
    data: bytes
    info: os.stat_result

    @property
    def fingerprint(self):
        s = self.info
        return (s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_ctime_ns, s.st_mtime_ns)

    @property
    def mode(self) -> int:
        return self.info.st_mode & 0o777


def _read(fd: int, name: str) -> File:
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise SplitError(f"not a singly linked regular file: {name}")
        result = File(f.read(), info)
        if File(b"", os.fstat(f.fileno())).fingerprint != result.fingerprint:
            raise SplitError(f"file changed while reading: {name}")
        return result


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _absent(fd: int, name: str) -> None:
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise SplitError(f"topic already exists: memory/{name}")


def _same(fd: int, name: str, expected: File) -> None:
    current = _read(fd, name)
    if current.fingerprint != expected.fingerprint or current.data != expected.data:
        raise SplitError(f"file changed during split: {name}")


def _same_dir(fd: int, other: int) -> None:
    if not os.path.samestat(os.fstat(fd), os.fstat(other)):
        raise SplitError("directory changed during split")


def _notes(stack: ExitStack, root: int, source: str) -> int | None:
    if source != "AGENTS.md" and not re.fullmatch(SOURCE, source):
        raise SplitError("source must be AGENTS.md or a note under memory/")
    try:
        fd = stack.enter_context(_dir("memory", root))
    except FileNotFoundError:
        if source == "AGENTS.md":
            return None
        raise
    for part in Path(source).parts[1:-1]:
        fd = stack.enter_context(_dir(part, fd))
    return fd


def _source_location(root: int, memory: int | None, source: str) -> tuple[int, str]:
    if source == "AGENTS.md":
        return root, source
    if memory is None or not re.fullmatch(SOURCE, source):
        raise SplitError("source must be AGENTS.md or an existing memory/<slug>.md")
    return memory, Path(source).name


def _markdown(text: str, level: int = 2) -> tuple[list[str], list[str], list[tuple[int, str | None]]]:
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]|\r(?!\n)", text) or text.startswith("\ufeff"):
        raise SplitError("unsupported Markdown encoding or line endings")
    lines = text.splitlines(keepends=True)
    live = [""] * len(lines)
    headings = []
    fence = ""
    frontmatter = bool(lines and lines[0].rstrip("\r\n") == "---")
    for i, raw in enumerate(lines):
        line = raw.rstrip("\r\n")
        if frontmatter:
            if i and line in ("---", "..."):
                frontmatter = False
            continue
        match = FENCE.fullmatch(line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = ""
            continue
        if match and (match[1][0] == "~" or "`" not in match[2]):
            if line.startswith(" "):
                raise SplitError("indented code fences are not supported")
            fence = match[1]
            continue
        live[i] = line
        if re.search(r"<[A-Za-z!?/]", CODE_SPAN.sub(" ", line)) or (
            re.fullmatch(r"\s*(?:=+|-+)\s*", line) and i and live[i-1].strip()
        ):
            raise SplitError("HTML or ambiguous Setext headings are not supported")
        heading = HEADING.fullmatch(line)
        if re.match(r"^[ \t]{0,3}#{1,6}(?:[ \t]|$)", line) and (
            not heading or re.search(r"\s#+\s*$", line)
        ):
            raise SplitError("use unindented ATX headings without closing hashes")
        if heading and (not level or len(heading[1]) <= level):
            headings.append((i, heading[2].rstrip() if len(heading[1]) == level else None))
    if frontmatter or fence:
        raise SplitError("unclosed frontmatter or code fence")
    titles = [title for _, title in headings if title is not None]
    if len(set(titles)) != len(titles):
        raise SplitError("duplicate ## heading")
    return lines, live, headings


def review_sections(text: str, config, *, instructions: bool):
    """Yield (heading line, last line, depth, title) for review, not permission to move."""
    lines, live, _ = _markdown(text, 0)
    limit = (config.claude_md_threshold if instructions else None) or config.file_threshold
    large = len(lines) > limit or (instructions and config.instruction_chars and len(text) > config.instruction_chars)
    stack = []
    sections = []
    for i, line in enumerate(live + ["# end"]):
        match = HEADING.fullmatch(line)
        if not match:
            continue
        level, title = len(match[1]), match[2].rstrip()
        while stack and stack[-1][1] >= level:
            start, depth, label, exempt = stack.pop()
            if depth > 1 and not exempt and (large or i - start - 1 > config.section_threshold):
                sections.append((start + 1, i, depth, label))
        stack.append((i, level, title, title in config.exempt_sections or any(s[3] for s in stack)))
    return sorted(sections)


def _check_links(lines: list[str], memory: int | None) -> None:
    # shortcut: only unambiguous inline links; add a Markdown parser if richer moves are needed.
    for match in LINK_TOKEN.finditer("\n".join(lines)):
        if match[0].startswith("`"):
            continue
        target = match["target"]
        if target is None:
            raise SplitError("reference links, wikilinks and ambiguous bracket markup are not supported")
        if memory is not None and re.fullmatch(NOTE, target):
            _read(memory, target)
        elif not (re.fullmatch(r"https?://[^\s<>\\()`]+", target) and urlsplit(target).hostname):
            raise SplitError(f"unsafe or context-dependent link: {target}")


def _check_backlink(root: int, source: str, text: str, topic: str, required: bool) -> None:
    seen = {source, topic}
    for _ in range(9):  # the proposed link consumes one hop of the audit limit of ten
        first = _first_nonempty_line(_strip_frontmatter(text.replace("\r\n", "\n"))) or ""
        if not first.startswith("↑"):
            if required:
                raise SplitError("scheduled split requires a valid backlink chain")
            return
        match = BACKLINK_RE.fullmatch(first)
        target = (match[1] or match[2]) if match else ""
        parent = Path(source).parent
        while target.startswith("../") and parent != Path("."):
            parent = parent.parent
            target = target[3:]
        if parent == Path(".") and target in ("AGENTS.md", "CLAUDE.md"):
            _read(root, target)
            return
        source = str(parent / target)
        if not re.fullmatch(SOURCE_NOTE, target) or not re.fullmatch(SOURCE, source) or source in seen:
            raise SplitError("unsafe or cyclic backlink")
        seen.add(source)
        with ExitStack() as stack:
            fd = _notes(stack, root, source)
            assert fd is not None
            text = _read(fd, target).data.decode("utf-8")
    raise SplitError("backlink chain is too deep")


@dataclass(frozen=True)
class Plan:
    fields: dict
    source: bytes
    topic: bytes

    @property
    def token(self) -> str:
        return _digest(json.dumps(self.fields, sort_keys=True).encode("utf-8"))


def _plan(args: argparse.Namespace, project: Path, root: int, memory: int | None, original: File) -> Plan | None:
    text = original.data.decode("utf-8")
    lines, live, headings = _markdown(text, args.level)
    settings = None
    if args.scheduled:
        if memory is None or args.source == "AGENTS.md" or args.level != 2 or args.reviewed or any(
            x is not None for x in (args.heading, args.slug, args.hint)
        ):
            raise SplitError("scheduled split takes only an explicit memory/<slug>.md source")
        try:
            config = tomllib.loads(_read(root, "cimble.toml").data.decode("utf-8")).get("cimble", {})
        except FileNotFoundError:
            config = {}
        if not isinstance(config, dict):
            raise SplitError("invalid [cimble] configuration")
        settings = resolve_config(project, toml_data=config)
        if settings.section_threshold < 1:
            raise SplitError("section threshold must be positive")
    elif not args.heading or not re.fullmatch(SLUG, args.slug or "") or not args.hint:
        raise SplitError("manual split requires --heading, a valid --slug and --hint")

    candidates = []
    seen_slugs = set()
    for j, (i, title) in enumerate(headings):
        end = headings[j + 1][0] if j + 1 < len(headings) else len(lines)
        if settings is not None and memory is not None:
            if not title or not title.startswith("History:"):
                continue
            marked = HISTORY.fullmatch(title)
            if not marked:
                raise SplitError("history heading must be 'History: <slug> — <title>'")
            slug, hint = marked.groups()
            if slug in seen_slugs:
                raise SplitError("duplicate history topic slug")
            seen_slugs.add(slug)
            stub = f"[{hint}]({slug}.md)"
            if "".join(lines[i+1:end]).strip() == stub:
                expected = f"↑ {Path(args.source).name}\n\n# {title}\n"
                if not _read(memory, f"{slug}.md").data.decode("utf-8").replace("\r\n", "\n").startswith(expected):
                    raise SplitError("history stub does not point to the expected topic")
                continue
            if title in settings.exempt_sections or end - i - 1 <= settings.section_threshold:
                continue
        elif title == args.heading:
            slug, hint = args.slug, args.hint
        else:
            continue
        candidates.append((i, end, title, slug, hint))
    if not candidates:
        if args.scheduled:
            return None
        raise SplitError("no ## heading matches exactly")
    i, end, title, slug, hint = candidates[0]
    if (hint.strip() != hint or not hint or len(hint) > 160
            or re.search(r"[\[\]<>\\`\x00-\x1f\x7f-\x9f\u2028\u2029]", hint)):
        raise SplitError("hint must be a short plain-text line (1–160 characters)")
    topic = f"{slug}.md"
    if memory is not None:
        _absent(memory, topic)
    body = "".join(lines[i+1:end])
    if not body.strip():
        raise SplitError("cannot split an empty section")
    if any(re.match(r"#{3,6} ", line) for line in live[i+1:end]) and re.search(
        r"\]\(\s*#", "\n".join(live[:i] + live[end:])
    ):
        raise SplitError("a local anchor could refer to a moved subheading")
    at_root = args.source == "AGENTS.md"
    _check_links(live[i+1:end], None if at_root else memory)
    if re.search(r"[\[\]<>\\`]", title):
        raise SplitError("section title must be plain text")
    destination = "memory/" + topic if at_root else str(Path(args.source).with_name(topic))
    if not at_root and memory is not None:
        _check_backlink(root, args.source, text, destination, required=args.scheduled or args.reviewed)
    newline = "\r\n" if lines[i].endswith("\r\n") else "\n"
    link = f"[{hint}]({'memory/' if at_root else ''}{topic})"
    backlink = "../AGENTS.md" if at_root else Path(args.source).name
    new_source = ("".join(lines[:i+1]) + newline + link + newline
                  + (newline if end < len(lines) else "") + "".join(lines[end:])).encode("utf-8")
    new_topic = (f"↑ {backlink}{newline}{newline}# {title}{newline}{newline}" + body).encode("utf-8")
    return Plan({"version": 1, "project": str(project), "source": args.source, "topic": destination,
                 "heading": title, "lines": end-i-1, "link": link, "scheduled": args.scheduled,
                 "before_sha256": _digest(original.data), "source_sha256": _digest(new_source),
                 "topic_sha256": _digest(new_topic)}, new_source, new_topic)


def _write(fd: int, name: str, data: bytes, mode: int = 0o600) -> None:
    raw = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
    try:
        with os.fdopen(raw, "wb") as f:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
    except BaseException:
        os.unlink(name, dir_fd=fd)
        raise


@contextmanager
def _stage(fd: int, data: bytes, mode: int):
    name = f".cimble-split-{uuid.uuid4().hex}"
    _write(fd, name, data, mode)
    try:
        yield name
    finally:
        try:
            os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            pass


@contextmanager
def _private_backup(project: Path, value: str):
    path = _absolute(value)
    if path.is_relative_to(project):
        raise SplitError("backup directory must be outside the project")
    with _path_dir(path) as fd:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise SplitError("backup directory must be private and owned by the caller")
        yield fd


def _backup(fd: int, plan: Plan, original: File) -> str:
    record = uuid.uuid4().hex
    os.mkdir(record, 0o700, dir_fd=fd)
    with _dir(record, fd) as folder:
        _write(folder, "original.md", original.data)
        _write(folder, "manifest.json", json.dumps({**plan.fields, "mode": original.mode}).encode("utf-8"))
        os.fsync(folder)
    os.fsync(fd)
    return record


def _check_locations(project: Path, root: int, memory: int, source: str) -> None:
    with _path_dir(project) as current, ExitStack() as stack:
        _same_dir(root, current)
        notes = _notes(stack, current, source)
        if notes is None:
            raise SplitError("memory directory disappeared")
        _same_dir(memory, notes)


def _apply(project: Path, root: int, memory: int, parent: int, name: str, topic: str,
           original: File, plan: Plan) -> None:
    with _stage(parent, plan.source, original.mode) as staged_source:
        _check_locations(project, root, memory, plan.fields["source"])
        _same(parent, name, original)
        with _stage(memory, plan.topic, original.mode) as staged_topic:
            staged_info = os.stat(staged_topic, dir_fd=memory, follow_symlinks=False)
            os.link(staged_topic, topic, src_dir_fd=memory, dst_dir_fd=memory, follow_symlinks=False)
        published = _read(memory, topic)
        if not os.path.samestat(published.info, staged_info) or published.data != plan.topic:
            raise SplitError("topic changed during publication")
        os.fsync(memory)
        _check_locations(project, root, memory, plan.fields["source"])
        _same(memory, topic, published)
        _same(parent, name, original)
        os.replace(staged_source, name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)


def _rollback(project: Path, root: int, stack: ExitStack, backup: int, record: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{32}", record):
        raise SplitError("invalid rollback ID or missing memory directory")
    with _dir(record, backup) as folder:
        fields = json.loads(_read(folder, "manifest.json").data)
        original = _read(folder, "original.md").data
    if (not isinstance(fields, dict) or fields.get("version") != 1 or fields.get("project") != str(project)
            or _digest(original) != fields.get("before_sha256") or not isinstance(fields.get("mode"), int)
            or not 0 <= fields["mode"] <= 0o777):
        raise SplitError("backup does not match project or is damaged")
    source_path, topic_path = fields.get("source"), fields.get("topic")
    if (not isinstance(source_path, str) or not isinstance(topic_path, str)
            or not re.fullmatch(SOURCE, topic_path) or not re.fullmatch(NOTE, Path(topic_path).name)
            or source_path == topic_path
            or Path(topic_path).parent != (Path("memory") if source_path == "AGENTS.md" else Path(source_path).parent)):
        raise SplitError("unsafe paths in backup")
    memory = _notes(stack, root, source_path)
    if memory is None:
        raise SplitError("missing memory directory")
    parent, name = _source_location(root, memory, source_path)
    topic = Path(topic_path).name
    current_source, current_topic = _read(parent, name), _read(memory, topic)
    if (_digest(current_source.data) != fields.get("source_sha256")
            or _digest(current_topic.data) != fields.get("topic_sha256")):
        raise SplitError("rollback refused: final hashes do not match")
    with _stage(parent, original, fields["mode"]) as staged:
        _check_locations(project, root, memory, source_path)
        _same(parent, name, current_source)
        _same(memory, topic, current_topic)
        os.replace(staged, name, src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)
        _check_locations(project, root, memory, source_path)
        _same(memory, topic, current_topic)
        if _read(parent, name).data != original:
            raise SplitError("restored source changed; topic was not removed")
        os.unlink(topic, dir_fd=memory)
        os.fsync(memory)


def add_parser(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("split", help="Preview, apply or roll back one explicit memory split")
    parser.add_argument("project_dir", nargs="?", default=".")
    parser.add_argument("--source", help="AGENTS.md or memory/**/<slug>.md (relative to project)")
    parser.add_argument("--heading", help="Exact title without the heading prefix")
    parser.add_argument("--level", type=int, choices=range(2, 7), default=2)
    parser.add_argument("--reviewed", action="store_true", help="Require a complete backlink chain for explicit selections")
    parser.add_argument("--slug", help="New topic slug")
    parser.add_argument("--hint", help="Short plain-text label for the link")
    parser.add_argument("--scheduled", action="store_true", help="Only consider marked history in the explicit note")
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--apply", action="store_true", help="Write the previewed plan")
    operation.add_argument("--rollback", metavar="ID", help="Restore a completed split using its backup ID")
    parser.add_argument("--expect-sha256", help="Plan SHA-256 from preview (required for --apply)")
    parser.add_argument("--backup-dir", help="Existing private directory outside the project (required for writes)")
    parser.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    record = None
    try:
        try:
            import fcntl
        except ImportError as error:
            raise SplitError("split requires POSIX file operations") from error
        if args.apply != (args.expect_sha256 is not None) or (
            args.apply and not DIGEST.fullmatch(args.expect_sha256)
        ):
            raise SplitError("--apply requires --expect-sha256 from preview")
        if (args.apply or args.rollback) and not args.backup_dir:
            raise SplitError("writes require --backup-dir")
        if args.rollback is not None and (not args.rollback or args.scheduled or args.reviewed or args.level != 2 or any(
            x is not None for x in (args.source, args.heading, args.slug, args.hint)
        )):
            raise SplitError("--rollback takes only a backup ID and directory")
        if not args.rollback and not args.source:
            raise SplitError("--source is required")
        project = _absolute(args.project_dir)
        with ExitStack() as stack:
            root = stack.enter_context(_path_dir(project))
            fcntl.flock(root, fcntl.LOCK_EX if args.apply or args.rollback else fcntl.LOCK_SH)
            if args.rollback:
                backup = stack.enter_context(_private_backup(project, args.backup_dir))
                _rollback(project, root, stack, backup, args.rollback)
                print(json.dumps({"status": "rolled-back", "backup_id": args.rollback}))
                return 0
            memory = _notes(stack, root, args.source)
            parent, name = _source_location(root, memory, args.source)
            original = _read(parent, name)
            plan = _plan(args, project, root, memory, original)
            if plan is None:
                print(json.dumps({"status": "noop", "source": args.source}))
                return 0
            output = {"status": "preview", **plan.fields, "sha256": plan.token}
            if args.apply:
                if args.expect_sha256 != plan.token:
                    raise SplitError("plan SHA-256 changed; preview again")
                backup = stack.enter_context(_private_backup(project, args.backup_dir))
                record = _backup(backup, plan, original)
                if memory is None:
                    os.mkdir("memory", dir_fd=root)
                    os.fsync(root)
                    memory = stack.enter_context(_dir("memory", root))
                _apply(project, root, memory, parent, name, Path(plan.fields["topic"]).name, original, plan)
                output.update(status="applied", backup_id=record)
            print(json.dumps(output, ensure_ascii=False))
        return 0
    except (OSError, ValueError, TypeError) as error:
        suffix = f" (backup ID: {record}; inspect it before retrying)" if record else ""
        print(f"split refused: {error}{suffix}", file=sys.stderr)
        return 2
