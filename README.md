<p align="center">
  <img src="assets/banner.svg" alt="cimble — self-splitting project memory for Claude Code" width="100%">
</p>

<p align="center">
  <a href="https://github.com/34823/cimble/stargazers"><img src="https://img.shields.io/github/stars/34823/cimble?style=flat&color=4cc38a" alt="Stars"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/34823/cimble?color=4cc38a" alt="MIT"></a>
  <a href="https://github.com/34823/cimble/commits/main"><img src="https://img.shields.io/github/last-commit/34823/cimble?color=4cc38a" alt="Last commit"></a>
  <img src="https://img.shields.io/badge/Claude%20Code-plugin-d97757" alt="Claude Code plugin">
  <img src="https://img.shields.io/badge/Python-3.10%2B-555" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/server%20%2F%20vector%20DB-none-4cc38a" alt="No server, no vector DB">
</p>

# cimble — self-splitting project memory for Claude Code

> A `CLAUDE.md` that grows by branching, not by piling on. A section outgrows its slot — it moves into its own file, with a backlink.
> Plain markdown, no server, no vector DB.

**Quick start:**

```
pip install cimble
cimble init my-project
cimble audit my-project
```

Or as a Claude Code plugin (adds the `cimble` skill and the growth-threshold hook):

```
/plugin install cimble --marketplace 34823/cimble
```

Works with any agent that reads a `CLAUDE.md`-shaped file.

### Codex and shared instructions

Checks also support `AGENTS.md`. When both instruction filenames exist in one directory,
`AGENTS.md` is checked once and `CLAUDE.md` remains a compatibility entry point. This works
with Claude wrappers containing `@AGENTS.md`; AGENTS-only projects are included in audits.
The existing `claude_md_threshold` setting applies to either instruction filename.
`cimble init` continues to create legacy `CLAUDE.md` scaffolds.

For Codex, configure a command `PostToolUse` hook running `python3 -m cimble.codex_hook`
with cimble installed in that Python environment. Approve the new hook through Codex's
normal hook review. The adapter understands `apply_patch`'s `tool_input.command`; for
shell edits it compares instruction/memory mtimes in the current directory, ancestors,
immediate projects, shared Claude auto-memory and the main checkout of a git worktree.
It does not interpret shell commands, follow memory-directory symlinks or walk archives.
The first scan establishes a baseline for old files; explicit patch paths and recent edits
are checked immediately. Later changes are checked once per session fingerprint.
Warnings are advice only: the adapter never rewrites memory or blocks a successful tool.

Progressive, self-splitting project memory for Claude Code (and any agent that reads a
`CLAUDE.md`-shaped file).

Named after **cambium** — the living layer in a tree trunk where old growth turns into new
growth — kept simple. *Cambium, but simple.*

## The cycle

> Work gets logged to a diary. `CLAUDE.md` holds everything about a project — operational
> info and an index of topics — as one file, as long as every section in it stays small. The
> moment one section (including the topic index itself) outgrows its slot, that section — and
> only that section — gets carved out into its own file under `memory/`, with a line pointing
> back to where it came from. Carved-out files grow and split the same way, one layer at a time.

That's the whole idea. Everything below is detail.

## Why

`CLAUDE.md` files rot in one of two directions: they stay too small to be useful, or they grow
into a 400-line wall nobody reads before editing. cimble gives growth a shape instead of a
ceiling — a project's memory is allowed to get big, but only by branching, never by piling on.

## Why not an MCP memory server

Most "memory for Claude Code" projects solve retrieval by adding infrastructure: an MCP
server process, a vector database, embeddings, a background indexer — sometimes several of
these stacked together. That buys semantic search, at the cost of a service to run, a schema
to maintain, and results that even the person who set it up can't fully predict or audit.

cimble bets the other way. Memory is plain markdown files, read the exact same way the agent
already reads `CLAUDE.md` — no server, no embeddings, no ranking step to get wrong. Retrieval
is a fixed rule, not a similarity score: **lazy descent** from `CLAUDE.md`, one hop into
`memory/` only if a hook matches the task. What gets read is exactly what a human can predict
by reading the same file the agent just read. Growth is bounded by construction — the
40/120-line thresholds — not by summarization after the fact, so there's no slow drift toward
context bloat that then needs its own compression layer to fix. And because it's just files in
git, every memory is diffable, reviewable in a normal PR, and portable to any agent that reads
a `CLAUDE.md`-shaped file — not locked to one vendor's plugin format.

The trade-off is real: no fuzzy search across everything ever written. cimble's bet is that for
how an agent actually works session to session, a handful of well-named hooks beats a large
index it has to query — simpler to reason about, and in practice more precise, than a fleet of
MCP memory servers doing semantic retrieval underneath.

## How it grows

There's one rule, applied fractally — no separate "stage 2 file":

- The unit of splitting is a `##` section, not a file. A section that outgrows ~40 lines is a
  candidate to carve into `memory/<topic>.md`. A whole file that outgrows ~120 lines even with
  every section under that — that's the backstop, and it's a sign to go carve something anyway.
- The threshold is a trigger to review, not an automatic order: content you reach for often
  (how to run it, what not to do) can stay past the line count; rationale and history you rarely
  need should move out even under it. Frequency of use decides, not just size.
- The topic index — the list of one-line hooks pointing at carved-out topics — is a section like
  any other. Small project: it lives inline in `CLAUDE.md`, under a `## Topics` heading. Once
  that list itself outgrows ~40 lines, it carves out too, into `memory/index.md` — not because
  it's a different kind of thing, but because the same rule applied to it.

There's no `constitution.md`, and no "stage 2" as a separate shape to scaffold — a project that
hasn't split yet just looks like a single `CLAUDE.md`; a project that has looks like `CLAUDE.md`
plus a `memory/` tree. Both are the same rule at different points.

`cimble init` scaffolds a starting `CLAUDE.md`. `cimble init --index` and `cimble init --topic
<slug>` scaffold the *shape* of a split — file, path, and a correctly formatted backlink — once
you've decided to make one. [cimble split](docs/split.md) previews and moves an explicitly
selected section with a backup and guarded rollback. A reviewer can select a nested section
with `--level` and require verified backlinks with `--reviewed`. The legacy `--scheduled` mode
is specifically for marked history; neither hooks nor audit decide what to move.

## Backlinks

Every file under `memory/` starts with one fixed-format line pointing at whatever produced it:

```
↑ ../CLAUDE.md
```

or, for a file carved out of an index: `↑ index.md`. This is what lets a cold read of a deep
topic file trace back to the top — and what `cimble audit` parses to catch a broken or renamed
path, or a copy-paste cycle, before it rots silently.

## Reading it back: lazy descent

The point of splitting is wasted if reading it back means loading the whole tree anyway. The
rule for an agent (or a human) reading this structure: stop at the first level that answers the
question. Read `CLAUDE.md`. If that's enough, stop — don't open `memory/`. Only descend one level
if `CLAUDE.md` doesn't have the answer *and* its topic index has a hook that specifically matches
what you're looking for. Never scan `memory/` wholesale "just in case." This only works if hooks
are specific enough to make that call without opening the file — "about the backend" is a bad
hook; "why retries are capped at 3, and what breaks if you raise it" is a good one.

## The one exception: a root/dispatcher `CLAUDE.md`

This growth rule is for **one project's** `CLAUDE.md`. A root `CLAUDE.md` sitting over several
*independent* projects — routing ("what's where") rather than holding content — doesn't follow
it. It has its own pressure valve: an overgrown section moves into a dated diary
(`diary/YYYY-MM.md`) or a sibling role file (how the agent behaves, how the environment is set
up) — never into `memory/`, because a dispatcher root isn't "a project" in the sense this
methodology means.

If a project sits under a dispatcher root, exactly one line in that root `CLAUDE.md` says where
the diary lives (e.g. `Diary: diary/YYYY-MM.md`). No file below it repeats that line — a deep
`memory/<topic>.md` finds the diary transitively, by following its own backlink chain up through
its project's `CLAUDE.md` to the root that already states it. A standalone project (no dispatcher
above it) has no such requirement. See `docs/methodology.md` for the full split.

## The `[[wikilink]]` convention

Inside `memory/`, files reference each other *sideways* by slug, not by path: `[[debug-conventions]]`,
not `[debug](../debug/conventions.md)`. The slug comes from a `name:` field in the file's
frontmatter (falls back to the filename stem). This survives files moving around during a later
split — paths break, slugs don't. `cimble audit` flags references that don't
resolve. (Backlinks, above, are the one mandatory *upward* pointer; wikilinks are optional
lateral references between topics.)

## Install

```bash
pip install cimble
```

Or as a Claude Code plugin (adds the `cimble` skill and the growth-threshold hook automatically):

```
/plugin install cimble --marketplace 34823/cimble
```

## Usage

```bash
# Start a new project
cimble init my-project

# Once a section is worth carving out
cimble init my-project --topic backend

# Once the topic index itself needs its own file
cimble init my-project --index

# One read-only report: thresholds, backlinks, wikilinks, orphans, stale files, duplicated lines
cimble audit my-project

# Same, but exit non-zero if anything's over (for CI)
cimble audit my-project --strict

# Every project under a folder
cimble audit ~/work --each --exclude archive
```

Useful flags: `--stale-days N` (flag files untouched for N days, default 60), `--format json` (for scripts),
`--brief` (the old short report: thresholds and backlinks only). A scheduled `cimble audit <folder> --each` is a
cheap way to watch memory across many projects.

`create-memory` works as an alias for `init`; `check` and `check-memory` for `audit`, if that's the name
you reach for.

Thresholds are configurable — CLI flag, then `CIMBLE_FILE_THRESHOLD` / `CIMBLE_SECTION_THRESHOLD`
/ `CIMBLE_STRICT` env vars, then a `cimble.toml` at the project root, then the 120/40 defaults.
Two toml-only keys: `claude_md_threshold` (a separate line limit for `AGENTS.md` or `CLAUDE.md`) and
`exempt_sections` (a list of `## ` headings, e.g. a long topic index, that are never flagged).

Set `CIMBLE_INSTRUCTION_CHARS=12000` to also warn when the full `AGENTS.md` (or legacy
`CLAUDE.md`) exceeds 12,000 decoded Unicode characters, including line endings, not bytes or
model tokens. The setting is off when unset and must be a positive integer when set. It applies
in full and brief audits (including `--strict`) and in the Claude and Codex hooks (including
Pi integrations using `cimble.codex_hook`); export it in the environment of the process that
runs the hook. It does not change line limits, section checks, or the limits for topic files.
If both whole-file limits are exceeded, the finding is reported once, with the line breach.

## As a hook

Installing this as a Claude Code plugin wires `cimble audit` into `PostToolUse` on `Edit`/`Write`
— the moment an edit pushes a section, or a whole file, over threshold, you get a `systemMessage`
nudge (or, in `--strict`/`CIMBLE_STRICT` mode, an error Claude has to act on before continuing).
See `docs/methodology.md` for the full hook design and why `PostToolUse` beats a session-end
check for this specific job.

The JSON adapter `python -m cimble.codex_hook` also supports agent-independent storage:
`CIMBLE_LEGACY_CLAUDE_MEMORY=0` disables legacy Claude project-memory discovery;
`CIMBLE_IGNORE_PATHS` is an OS-path-separator-delimited list of excluded subtrees (including
explicit paths and symlink aliases). A caller that knows the exact edited file may send
`"explicit_only": true` with `tool_input.file_path` to avoid unrelated scope discovery.
Do not set this for opaque shell commands: their changed paths are not known.
`CIMBLE_CODEX_CACHE` selects an isolated cache directory, including for tests.

## Examples

`examples/` has generalized, structure-only illustrations of a project before and after it's
split — fictitious projects, no real data, just the shape.

## Docs

Building or hacking on cimble itself: [`docs/DEVELOPING.md`](docs/DEVELOPING.md) (running, layout, rules).

Full write-up — the diary, the promotion rule (diary → CLAUDE.md/memory, dated vs. undated
facts), `feedback_*` entries, backlinks, the diary anchor, lazy descent, the dispatcher-root
exception, and the hook design — lives in [`docs/methodology.md`](docs/methodology.md).

## Feedback

If it is useful, a ⭐ on the repo helps others find it ([contributing](CONTRIBUTING.md), [security](SECURITY.md)). Ideas and questions — [Discussions](https://github.com/34823/cimble/discussions); bugs — [Issues](https://github.com/34823/cimble/issues).

MIT license.

## Star history

[![Star History](https://api.star-history.com/svg?repos=34823/cimble&type=Date)](https://star-history.com/#34823/cimble&Date)
