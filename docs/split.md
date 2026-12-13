# Splitting a memory section

`rif split` moves one explicitly chosen section. It does not interpret project instructions or change how `rif audit` and hooks work: those remain read-only.

## Manual split

```sh
rif split ./sample --source AGENTS.md --heading 'Background' \
  --slug origins --hint 'Early design decisions'
```

Preview is the default and writes nothing. It prints one JSON object with `status: "preview"`, the source and destination, the link, the number of body lines and `sha256` (the hash of the whole plan, **not** `before_sha256`, the hash of the source file). Review the indicated section, then repeat the command with the preview's `sha256`:

```sh
# Create this caller-owned private directory once, outside ./sample.
mkdir -m 700 "$HOME/sample-split-backups"
rif split ./sample --source AGENTS.md --heading 'Background' \
  --slug origins --hint 'Early design decisions' --apply \
  --expect-sha256 "$PREVIEW_SHA256" --backup-dir "$HOME/sample-split-backups"
```

Notes can also be selected with `--source memory/<slug>.md` or a nested path such as `memory/ui/forms.md`. Directory components use the same slug syntax. An existing `README.md` under `memory/` can also be a source. The new note is a sibling of the source note. Slugs use lowercase ASCII letters or digits separated by optional single hyphens or underscores. The title is case-sensitive, without `## ` or trailing whitespace; the hint is a plain-text line of at most 160 characters. The source keeps the original `##` heading followed by the new link. The topic starts with a backlink and the title as an H1, followed by the original section body byte for byte, including blank lines and any final newline (or lack of one). The next H1 or H2 ends the body; fenced examples and YAML frontmatter do not define sections.

## Reviewed automation

Use explicit selection as above with `--reviewed` to require an intact backlink chain from a
note to the project instructions. Use `--level 3` for a `###` heading (2–6, default 2); the body
ends before the next heading of equal or shallower depth. Subheadings retain their original
depth, so the next review can select them without rewriting Markdown. A caller can use
`rif.split.review_sections(text, config, instructions=...)` for 1-based inclusive ranges,
depths and titles, including the whole-file backstop. This is discovery, not authorization.
Check incoming anchors, privileges, and source revision separately. Restore multiple moves
in reverse order.

## Explicit scheduling (legacy marked history)

The caller, not the repository, supplies the project and one allowed note path. Do not construct that allowlist from repository-controlled text. For example, a caller may use:

```sh
rif split ./sample --scheduled --source memory/decisions.md
```

Only `## History: first-pass — Early changes`-style markers in that note are eligible. The note must have a valid backlink chain back to project instructions. The slug and link hint come from the marker. A candidate must exceed the normal section line threshold (strictly greater; blank lines count), reading `RIF_SECTION_THRESHOLD`, then `section_threshold` in `[rif]` in `rif.toml` (or `[cimble]` in `cimble.toml` if `rif.toml` is absent), then the default. `exempt_sections` still applies.

If several sections qualify, Rif previews the first in document order; a fresh preview after apply can select the next one. Rif refuses duplicate headings, duplicate history slugs or an unsafe first candidate instead of skipping ahead. Once no candidates remain, preview returns `status: "noop"` and writes nothing. Scheduled mode rejects `AGENTS.md`, section overrides and directory scans. For any proposed split, run the same command with `--apply --expect-sha256 "$PREVIEW_SHA256" --backup-dir …`; preview never grants write authority by itself.

## Recovery and limits

On apply, the caller-owned backup directory (mode `0700` or similarly private, no group/other access) receives an `original.md` and `manifest.json` under a unique `backup_id` before project writes. Rif publishes the new topic without replacing any existing path, then atomically replaces the source to publish its link. A completed apply prints `status: "applied"` and the `backup_id`.

```sh
rif split ./sample --rollback "$BACKUP_ID" --backup-dir "$HOME/sample-split-backups"
```

Rollback restores the source and removes the topic only if both installed file hashes still match the backup record. It does not consume the backup or remove a now-empty `memory/` directory. Refusals exit 2 with an error on stderr. If a failure or interruption occurs between file publications, inspect the backup record and the two files before retrying. The two file changes are not a single filesystem transaction: an unreferenced topic can remain, and a partial operation does not qualify for automatic rollback. Compare the manifest's `before_sha256`, `source_sha256` and `topic_sha256` against the files before manually recovering.

Use a local POSIX filesystem and run writes while editors or other non-Rif writers are idle. Rif serializes its own split commands, refuses stale previews and rechecks files before publication, but cannot lock out arbitrary editors in the final check-to-replace window. Symlinked paths, hard-linked inputs, traversal and target collisions are refused. File contents and ordinary permission bits are backed up; ownership, ACLs and other extended metadata are not restored.

The supported Markdown subset is deliberately conservative: plain, unindented open ATX headings (`## Title`), not HTML or Setext headings. Moved links must be simple inline HTTP(S) links or, for a move within `memory/`, simple same-directory links to existing `<slug>.md` files. Relative links from `AGENTS.md`, fragment links in the moved body, reference links and wikilinks are refused rather than rewritten. Rif does not scan other notes for inbound links to moved subheadings; review those before applying.
