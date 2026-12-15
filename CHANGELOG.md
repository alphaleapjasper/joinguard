# Changelog

## 0.1.0

First release.

- `jg map`: draft a data map from SQLite, DuckDB or PostgreSQL, with foreign keys, joins inferred from column names, and sampled label values. `--refresh` keeps your edits.
- `jg lookup` and `jg path`: find the tables, joins and definitions behind a question.
- `jg check`: flags join fan-out (double counting), missing or different required filters, unknown values, unknown joins, unknown tables and columns, and write statements.
- `jg run`: checks, then runs read-only with a row limit.
- `jg define`: save what a business word means, validated against the map.
- Agent skill for Codex, Claude Code and other agents that read `SKILL.md`.
- Example store database with 20 test cases of right and wrong queries.
