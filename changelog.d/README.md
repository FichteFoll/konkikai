# Changelog fragments

The files in this directory are the entries of the next release.
`mise run release:prepare` moves them into [`CHANGELOG.md`](../CHANGELOG.md).

## Format

Each change gets its own file, named `+<slug>.<type>.md`,
for example `+volume-after-reconnect.fixed.md`.
The `+` marks a fragment without an issue number.

The type is one of:

- `highlights`: only for the summary of a notable release
- `added`: a new feature
- `changed`: a change to existing behaviour
- `fixed`: a bug fix
- `removed`: a feature that no longer exists

The content is one entry without a leading `-`,
written for users in the imperative like the commit subjects,
with semantic line breaks.
Only `highlights` may be free text instead of the imperative.

Links are absolute URLs,
because the text also becomes the body of the GitHub release.

`mise run lint:changelog` checks the names
and prints the resulting section.
