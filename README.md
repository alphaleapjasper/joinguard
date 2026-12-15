# joinguard

**Your coding agent can write SQL. joinguard makes it check the answer before you trust it.**

Ask an agent "what was revenue last month?" and it will happily join `orders` to `order_items`, sum the order totals, forget the test accounts and hand you a confident number that is four times too high. The SQL runs. Nothing looks wrong.

joinguard is an agent skill for Codex, Claude Code and any agent that reads `SKILL.md`. It gives the agent three things:

1. **A data map** (`joinguard.yaml`): tables, joins, which side is "many", and what your business words mean. Drafted from the database in one command, then edited by you.
2. **A checker** (`jg check`): catches the mistakes that return a plausible wrong number, before the query runs.
3. **A read-only runner** (`jg run`): checks, then runs with a row limit on a read-only connection.

![joinguard catching a fan-out join, a wrong status value and missing test-account filters, then running the fixed query](docs/demo.gif)

The demo is real output on the example store in [`examples/shop`](examples/shop). The agent's first query returns nothing because no order has status `'Paid'`. Fixing only that typo gives 343,885.0. The right answer is 81,712.0.

## What it catches

| Finding | What went wrong | Example |
|---|---|---|
| `fan-out` | A sum or count over rows that a one-to-many join has duplicated | `SUM(orders.total)` after joining `order_items` |
| `missing-filter` | A business word whose definition needs a filter the query lacks | "revenue" must exclude test accounts |
| `different-filter` | The query filters a required column differently from the definition | `status = 'Paid'` when the definition says `'paid'` |
| `unknown-value` | A literal that never occurs in that column | `country = 'Singapore'` when the data says `'SG'` |
| `unknown-join` | Two tables joined on columns the map has no relationship for | `orders.id = customers.id` |
| `unknown-term` | A business word the agent used but nobody defined | the agent should ask you, then `jg define` it |
| `unknown-table` / `unknown-column` | Names that don't exist, with the closest match | `custmers` → `customers` |
| `read-only` | Anything but a single SELECT | `DELETE`, `UPDATE`, `CREATE`, multiple statements |

Checks are static: joinguard parses the SQL with [sqlglot](https://github.com/tobymao/sqlglot) and compares it to the map. It never reads your data to check a query, so it is safe to point at production.

## Install

### Any agent, with the skills CLI

```bash
npx skills add alphaleapjasper/joinguard
python3 -m pip install sqlglot pyyaml
```

This works for Codex, Claude Code, Cursor and the other agents the [skills CLI](https://github.com/vercel-labs/skills) supports.

### Codex

Copy the skill into your skills folder and install its two dependencies:

```bash
git clone https://github.com/alphaleapjasper/joinguard
mkdir -p ~/.agents/skills && cp -r joinguard/skills/joinguard ~/.agents/skills/
python3 -m pip install sqlglot pyyaml
```

Or ask Codex's built-in `$skill-installer` to install the skill from `https://github.com/alphaleapjasper/joinguard/tree/main/skills/joinguard`.

To share it with your team, put it in the repository instead: `.agents/skills/joinguard`.

Then ask with the skill named: `$joinguard what was revenue in November?`

### Claude Code

```bash
mkdir -p ~/.claude/skills && cp -r joinguard/skills/joinguard ~/.claude/skills/
python3 -m pip install sqlglot pyyaml
```

### As a command-line tool

```bash
python3 -m pip install "git+https://github.com/alphaleapjasper/joinguard"
jg --help
```

Add `[duckdb]` or `[postgres]` for those drivers.

## Try it in two minutes

```bash
cd joinguard/examples/shop
python3 build_shop.py                      # makes shop.db, a small store with realistic traps
alias jg="python3 ../../skills/joinguard/scripts/jg"

jg lookup revenue                          # what "revenue" means and which tables it needs
jg check --file naive.sql                  # 6 warnings
jg run --file fixed.sql                    # passes, runs read-only: 81712.0
```

## Use it on your database

```bash
jg map --db sqlite:///app.db               # or duckdb:///warehouse.duckdb
jg map --db 'postgresql://${PGUSER}:${PGPASSWORD}@localhost/app'
```

This writes `joinguard.yaml` with every table, column, foreign key, joins inferred from names like `customer_id` (marked `inferred` until you confirm them), and a few sampled values for short label columns such as statuses. It skips columns that look personal (emails, names, phones, addresses).

Then teach it your words, once:

```bash
jg define revenue \
  --definition "Paid orders from real customers, before refunds, in dollars" \
  --measure orders.total_cents --sql "SUM(orders.total_cents) / 100.0" \
  --requires "orders.status = 'paid'" --requires "customers.is_test = 0" \
  --synonym sales
```

Commit `joinguard.yaml` next to your code. When the schema changes, `jg map --refresh` adds what is new and keeps your edits. The format is in [map-format.md](skills/joinguard/references/map-format.md).

## How the agent uses it

[`SKILL.md`](skills/joinguard/SKILL.md) tells the agent to:

1. Find or draft the map.
2. Look up the business words in the question, and **ask you** when one isn't defined instead of guessing.
3. Write the query, run `jg check`, and fix every finding or explain why it is fine.
4. Run it with `jg run`, then answer with the number first, the SQL, the definitions it used and any caveats.

## Status

This is version 0.1.0.

- SQLite and DuckDB are tested end to end. PostgreSQL support is written but not yet tested against a live server; reports welcome.
- Fan-out detection follows declared and inferred relationships. If your map is missing a relationship, joinguard flags the join as unknown rather than guessing.
- `COUNT(DISTINCT ...)` and aggregating the many side in a subquery first are recognised as safe.

## Contributing

The most useful contribution is a query joinguard gets wrong: a mistake it misses, or a correct query it flags. Add it to [`examples/shop/cases.yaml`](examples/shop/cases.yaml) or open an issue. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT
