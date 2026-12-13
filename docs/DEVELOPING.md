# Developing Rif

Rif is an open-source Python toolkit: progressive, self-splitting project memory for
Claude Code. The methodology lives in `docs/methodology.md` and `README.md` — not duplicated here.

## Running

```bash
rif init <project>                        # starter CLAUDE.md
rif init <project> --topic <slug>          # scaffold memory/<slug>.md (does not move any text)
rif init <project> --index                # carve the topic index out into memory/index.md
rif audit <project>                       # everything: thresholds, backlinks, wikilinks, missing links,
                                             #   orphans, stale files, duplicated lines (markdown, read-only)
rif audit <project> --strict              # same, but exit non-zero (for CI)
rif audit <parent> --each --exclude <dir> # every subfolder that has a CLAUDE.md
rif audit <project> --brief               # old short output (+ --format json, --check-* flags)
# `check` / `check-memory` are aliases of `audit`.
```

See [Splitting a memory section](split.md) for the `rif split` CLI and safe recovery.

Tests: `python -m pytest` from the root (`tests/`, including the split CLI cycle).

## Layout

- `rif/` — the package itself (`cli.py`, `init.py`, `check.py`, `audit.py`, `config.py`, `templates/`).
- `hooks/` — `check_memory_hook.py` + `hooks.json`, a PostToolUse hook on Edit/Write.
- `skills/rif/` — the Claude Code skill (`/rif`).
- `examples/` — fictional illustrations of stages 1–3, no real data.
- `docs/methodology.md` — the full write-up for outside readers.

## Don't

- Don't put real data from other projects (`gnsh`, `gemgymbot`) into `examples/` —
  fictional structures only, this is a public repository.
- Don't hardcode the 120/40 thresholds in the code — they are configurable via a CLI flag /
  `RIF_*` env / `rif.toml` (legacy `cimble.toml` only if absent); the defaults are only a fallback.

## Publishing

The repository is github.com/34823/rif, public. Check diffs for secrets and personal data
more strictly than usual before pushing.
