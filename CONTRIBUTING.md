# Contributing to joinguard

Thanks for helping. joinguard is small on purpose: one skill, one checker, no server.

## Good first contributions

- **A wrong query joinguard misses.** Add it to `examples/shop/cases.yaml` with the finding you expect, even without a fix. A failing case is a great issue.
- **A correct query joinguard flags.** False alarms erode trust faster than misses. Same file, `expect: []`.
- **Your database.** Run `jg map` on a real schema and tell us what the draft got wrong (no data, just the shape).
- **Dialects.** PostgreSQL support is new; BigQuery, Snowflake and MySQL are open.

## Develop

```bash
git clone https://github.com/alphaleapjasper/joinguard
cd joinguard
python3 -m pip install -e ".[dev]"
python3 examples/shop/build_shop.py
python3 -m pytest
```

## Pull requests

- One change per PR, with a test.
- Keep messages a user reads plain and short: say what is wrong and how to fix it.
- Never add a check that needs the query's data to run; checks are static so they are safe on production databases.

## Reporting a problem

Open an issue with the query, the finding you got, the finding you expected, and the relevant slice of `joinguard.yaml`. Remove anything private first.
