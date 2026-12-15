# Security

joinguard opens every database connection read-only (SQLite `mode=ro`, DuckDB `read_only`, PostgreSQL read-only transactions with a 60 second statement timeout) and refuses anything but a single SELECT.

Keep credentials out of `joinguard.yaml`: write `${VAR}` in the URL and set the variable in your environment.

`jg map` samples short label values (statuses, countries) into the map. It skips columns whose names suggest personal data, and you can turn sampling off with `--no-values`. Review the map before you commit it.

To report a vulnerability, open a GitHub security advisory on this repository rather than a public issue.
