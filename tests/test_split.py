import hashlib
import json
import os
import subprocess
import sys

import pytest

from rif import split
from rif.check import check_backlinks, check_orphans
from rif.cli import main


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "sample"
    root.mkdir()
    backup = tmp_path / "backups"
    backup.mkdir(mode=0o700)
    return root, backup


def invoke(root, *args):
    return subprocess.run(
        [sys.executable, "-m", "rif.cli", "split", str(root), *args],
        capture_output=True, text=True, check=False,
    )


def success(result):
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def refusal(result, message):
    assert result.returncode == 2, result
    assert message in result.stderr
    assert not result.stdout


MANUAL = ("--source", "AGENTS.md", "--heading", "Background", "--slug", "origins", "--hint", "Early design")
SCHEDULED = ("--source", "memory/decisions.md", "--scheduled")


def apply_args(preview, backup):
    return ("--apply", "--expect-sha256", preview["sha256"], "--backup-dir", str(backup))


def test_nested_review_and_recovery(project):
    root, backup = project
    (root / "AGENTS.md").write_text("[Notes](memory/site/README.md)\n")
    folder = root / "memory/site"
    folder.mkdir(parents=True)
    source = folder / "README.md"
    original = "↑ ../../AGENTS.md\n\n## Background\nIntro\n### Dates\n2001\n### Next\n2002\n"
    source.write_text(original)
    args = (*MANUAL, "--source", "memory/site/README.md", "--reviewed")
    first = success(invoke(root, *args, *apply_args(success(invoke(root, *args)), backup)))
    assert first["topic"] == "memory/site/origins.md"
    args = ("--source", first["topic"], "--level", "3", "--heading", "Dates",
            "--slug", "dates", "--hint", "Check dates", "--reviewed")
    second = success(invoke(root, *args, *apply_args(success(invoke(root, *args)), backup)))
    assert (folder / "dates.md").read_text() == "↑ origins.md\n\n# Dates\n\n2001\n"
    assert "### Next\n2002" in (folder / "origins.md").read_text()
    assert all(link.status == "ok" for link in check_backlinks(root))
    for plan in (second, first):
        success(invoke(root, "--rollback", plan["backup_id"], "--backup-dir", str(backup)))
    assert source.read_text() == original
    (folder.parent / "alias").symlink_to(folder)
    assert invoke(root, *MANUAL, "--source", "memory/alias/README.md").returncode == 2


def test_review_signals_and_exemptions():
    from rif.config import Config
    text = "## A\n" + "line\n" * 40 + "## B\n### C\n" + "more\n" * 41
    assert [s[3] for s in split.review_sections(text, Config(), instructions=False)] == ["B", "C"]
    config = Config(file_threshold=75, exempt_sections=("B",))
    assert [s[3] for s in split.review_sections(text, config, instructions=False)] == ["A"]


def test_manual_cli_cycle_exact_bytes_and_links(project):
    root, backup = project
    first = b"# Notes\r\n\r\n## Background\r\n"
    body = b"\r\nLine with trailing spaces.  \r\n```md\r\n## Background\r\n```\r\n\r\n"
    last = b"# Other chapter\r\nUse `<id>` and ``<folder>``. Do not move this."
    source = root / "AGENTS.md"
    source.write_bytes(first + body + last)
    source.chmod(0o640)

    preview = success(invoke(root, *MANUAL))
    assert preview["status"] == "preview"
    assert len(preview["sha256"]) == 64
    assert preview["before_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert not (root / "memory").exists() and list(backup.iterdir()) == []
    refusal(invoke(root, *MANUAL, "--apply", "--backup-dir", str(backup)), "--expect-sha256")
    refusal(invoke(root, *MANUAL, *apply_args(preview, backup)[:-2]), "--backup-dir")

    args = apply_args(preview, backup)
    applied = success(invoke(root, *MANUAL, *args))
    assert applied["status"] == "applied"
    topic = root / "memory" / "origins.md"
    assert source.read_bytes() == first + b"\r\n[Early design](memory/origins.md)\r\n\r\n" + last
    assert topic.read_bytes() == "↑ ../AGENTS.md\r\n\r\n# Background\r\n\r\n".encode() + body
    assert source.stat().st_mode & 0o777 == 0o640
    assert [link.status for link in check_backlinks(root)] == ["ok"]
    assert check_orphans(root) == []
    record = backup / applied["backup_id"]
    assert (record / "original.md").read_bytes() == first + body + last
    assert (record / "original.md").stat().st_mode & 0o777 == 0o600
    refusal(invoke(root, *MANUAL, *args), "already exists")
    assert list(backup.iterdir()) == [record]

    rollback = ("--rollback", applied["backup_id"], "--backup-dir", str(backup))
    assert success(invoke(root, *rollback))["status"] == "rolled-back"
    assert source.read_bytes() == first + body + last and not topic.exists()
    refusal(invoke(root, *rollback), "origins.md")


def test_scheduled_repeat_error_and_rollback(project, monkeypatch):
    root, backup = project
    monkeypatch.delenv("RIF_SECTION_THRESHOLD", raising=False)
    (root / "cimble.toml").write_text("[cimble]\nsection_threshold = 3\n")
    (root / "AGENTS.md").write_text("# Notes\n")
    memory = root / "memory"
    memory.mkdir()
    source = memory / "decisions.md"
    header = "---\nname: decisions\n---\n↑ ../AGENTS.md\n\n## History: first-pass — Early changes\n"
    body = "first\nsecond\nthird\nfourth  "
    source.write_text(header + body)
    other = memory / "other.md"
    other.write_text(header.replace("first-pass", "another") + body)
    topic = memory / "first-pass.md"
    preview = success(invoke(root, *SCHEDULED))
    assert preview["status"] == "preview"
    new_config = root / "rif.toml"
    new_config.write_text("[rif]\nsection_threshold = 4\n")
    assert success(invoke(root, *SCHEDULED))["status"] == "noop"
    new_config.unlink()
    source.write_text(header + body + "\nnew line")
    refusal(invoke(root, *SCHEDULED, *apply_args(preview, backup)), "SHA-256 changed")
    assert not topic.exists() and list(backup.iterdir()) == []
    source.write_text(header + body)
    applied = success(invoke(root, *SCHEDULED, *apply_args(preview, backup)))
    assert topic.read_text() == "↑ decisions.md\n\n# History: first-pass — Early changes\n\n" + body
    assert source.read_text() == header + "\n[Early changes](first-pass.md)\n"
    assert all(link.status == "ok" for link in check_backlinks(root))
    monkeypatch.setenv("RIF_SECTION_THRESHOLD", "1")
    assert success(invoke(root, *SCHEDULED))["status"] == "noop"
    assert success(invoke(root, *SCHEDULED, *apply_args(preview, backup)))["status"] == "noop"
    assert len(list(backup.iterdir())) == 1
    assert other.read_text() == header.replace("first-pass", "another") + body

    rollback = ("--rollback", applied["backup_id"], "--backup-dir", str(backup))
    for path in (source, topic):
        after = path.read_bytes()
        path.write_bytes(after + b"\nForeign edit\n")
        refusal(invoke(root, *rollback), "final hashes do not match")
        assert path.read_bytes() == after + b"\nForeign edit\n"
        assert topic.exists()
        path.write_bytes(after)
    assert success(invoke(root, *rollback))["status"] == "rolled-back"
    assert source.read_text() == header + body and not topic.exists()


def test_scheduled_picks_one_marked_section_at_a_time_and_requires_backlink(project, monkeypatch):
    root, backup = project
    monkeypatch.setenv("RIF_SECTION_THRESHOLD", "2")
    (root / "memory").mkdir()
    (root / "AGENTS.md").write_text("# Notes\n")
    source = root / "memory" / "decisions.md"
    backlink = "↑ ../AGENTS.md\n\n"
    unmarked = "## Rules\nfirst\nsecond\nthird\n"
    marked = "## History: first-pass — Early changes\nfirst\nsecond\n"
    source.write_text(backlink + unmarked + marked)
    assert success(invoke(root, *SCHEDULED))["status"] == "noop"
    source.write_text(unmarked + marked + "third\n")
    refusal(invoke(root, *SCHEDULED), "requires a valid backlink")
    assert list(backup.iterdir()) == []
    source.write_text(backlink + marked + marked.replace("Early changes", "Other changes"))
    refusal(invoke(root, *SCHEDULED), "duplicate history topic slug")
    source.write_text(backlink + unmarked + marked + "third\n" + marked.replace("first-pass", "other") + "third\n")
    first = success(invoke(root, *SCHEDULED))
    assert first["topic"] == "memory/first-pass.md"
    success(invoke(root, *SCHEDULED, *apply_args(first, backup)))
    refusal(invoke(root, *SCHEDULED, *apply_args(first, backup)), "SHA-256 changed")
    second = success(invoke(root, *SCHEDULED))
    assert second["topic"] == "memory/other.md"
    success(invoke(root, *SCHEDULED, *apply_args(second, backup)))
    assert success(invoke(root, *SCHEDULED))["status"] == "noop"
    assert unmarked in source.read_text()
    refusal(invoke(root, "--source", "AGENTS.md", "--scheduled"), "only an explicit memory")


@pytest.mark.parametrize("body, error", [
    ("A\n## Background\nB\n", "duplicate"),
    ("A\n```\n## B\n", "unclosed"),
    ("A\n<!--\n## B\n-->\n", "HTML"),
    ("A\nOther heading\n---\n", "Setext"),
    ("A\n  ## Other\nB\n", "unindented"),
    ("[documentation](./docs.md)\n", "context-dependent"),
    ("[documentation](../docs.md)\n", "context-dependent"),
    ("[documentation](javascript:alert())\n", "unsafe"),
    ("[documentation](`prefix`https://example.com)\n", "unsafe"),
    ("\\`[documentation](javascript:alert())\\`\n", "unsafe"),
    ("[label][context]\n", "reference links"),
])
def test_ambiguous_or_unsafe_markdown_refused(project, body, error):
    root, _ = project
    source = root / "AGENTS.md"
    source.write_text("## Background\n" + body)
    refusal(invoke(root, *MANUAL), error)
    assert not (root / "memory").exists()


def test_same_directory_links_preserved_but_symlink_links_refused(project):
    root, backup = project
    memory = root / "memory"
    memory.mkdir()
    body = "See [design notes](design.md) and [documentation](https://example.com/docs).\n"
    (memory / "decisions.md").write_text("## Background\n" + body)
    design = memory / "design.md"
    design.symlink_to(root.parent / "outside.md")
    args = (*MANUAL, "--source", "memory/decisions.md")
    refusal(invoke(root, *args), "design.md")
    design.unlink()
    design.write_text("Design notes.\n")
    preview = success(invoke(root, *args))
    success(invoke(root, *args, *apply_args(preview, backup)))
    assert (memory / "origins.md").read_text().endswith(body)


def test_refuses_symlinks_hardlinks_collision_traversal_and_public_backup(project):
    root, backup = project
    outside = root.parent / "outside.md"
    outside.write_text("## Background\nOriginal.\n")
    source = root / "AGENTS.md"
    source.symlink_to(outside)
    refusal(invoke(root, *MANUAL), "refused")
    source.unlink()
    os.link(outside, source)
    refusal(invoke(root, *MANUAL), "singly linked regular file")
    source.unlink()
    source.write_bytes(outside.read_bytes())
    (root / "memory").symlink_to(root.parent, target_is_directory=True)
    refusal(invoke(root, *MANUAL), "memory")
    (root / "memory").unlink()
    (root / "memory").mkdir()
    preview = success(invoke(root, *MANUAL))
    topic = root / "memory" / "origins.md"
    topic.symlink_to(root.parent / "missing.md")
    refusal(invoke(root, *MANUAL, *apply_args(preview, backup)), "already exists")
    assert topic.is_symlink()
    topic.unlink()
    alias = root.parent / "alias"
    alias.symlink_to(backup, target_is_directory=True)
    refusal(invoke(root, *MANUAL, *apply_args(preview, alias)), "alias")
    backup.chmod(0o755)
    refusal(invoke(root, *MANUAL, *apply_args(preview, backup)), "must be private")
    refusal(invoke(root, *MANUAL, *apply_args(preview, root / "memory")), "outside the project")
    refusal(invoke(root, *MANUAL, "--source", "memory/../AGENTS.md"), "source must be")
    refusal(invoke(root, *MANUAL, "--slug", "../outside"), "valid --slug")
    assert source.read_bytes() == outside.read_bytes()
    assert not topic.exists() and list(backup.iterdir()) == []


def test_late_foreign_edit_does_not_publish_source_link(project, monkeypatch, capsys):
    root, backup = project
    source = root / "AGENTS.md"
    original = b"## Background\nThe original text.\n"
    source.write_bytes(original)
    preview = success(invoke(root, *MANUAL))
    publish = split.os.link

    def edit_after_publishing_topic(*args, **kwargs):
        assert [p.read_bytes() for p in backup.glob("*/original.md")] == [original]
        publish(*args, **kwargs)
        source.write_bytes(b"## Background\nConcurrent change.\n")

    monkeypatch.setattr(split.os, "link", edit_after_publishing_topic)
    assert main(["split", str(root), *MANUAL, *apply_args(preview, backup)]) == 2
    assert "file changed during split" in capsys.readouterr().err
    assert source.read_bytes() == b"## Background\nConcurrent change.\n"
    assert (root / "memory" / "origins.md").read_bytes().endswith(b"The original text.\n")
    assert not list(root.rglob(".rif-split-*"))
