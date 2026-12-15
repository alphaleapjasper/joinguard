---
name: joinguard
description: Answer questions about data in a SQL database (SQLite, DuckDB, PostgreSQL) with numbers you can defend. Use when the user asks how much, how many, top, trend or "what was X" about their data, or asks you to write or check an analytics SQL query. It maps the database's joins and business definitions, checks each query for double counting, missing filters, made-up columns and wrong values, then runs it read-only. Skip it for schema changes, migrations, or writing application code that touches the database.
---

# joinguard: data answers you can defend

A wrong number delivered with confidence is worse than no number. Most wrong SQL answers come from four mistakes: joins that count rows twice, business words that mean something narrower than they sound ("revenue" excludes test accounts), columns or values that do not exist, and joins on the wrong keys. joinguard catches all four before a query runs.

Run the CLI from this skill's folder: `python3 <this-skill>/scripts/jg ...` (written `jg` below). It needs `sqlglot` and `pyyaml`; if they are missing, ask the user before running `python3 -m pip install sqlglot pyyaml` (plus `duckdb` or `psycopg[binary]` for those databases).

## 1. Find the data map

Look for `joinguard.yaml` in the project (the CLI finds the nearest one walking up from the current folder; `--map PATH` overrides). It holds the tables, how they join, and what business words mean.

If there is none:
1. Ask the user which database to use if it is not obvious. Never print or commit a password: put credentials in an environment variable and write the URL as `postgresql://user:${PGPASSWORD}@host/db`.
2. Run `jg map --db <url>`. It reads the schema, foreign keys and label values (like order statuses) and writes a draft.
3. Read the draft. Fill in table descriptions you can infer, and tell the user which joins were `inferred` from column names so they can confirm them.

If the schema changed, run `jg map --refresh`; it adds what is new and keeps every edit.

## 2. Pin down the words in the question

Run `jg lookup <the user's question>`. It prints matching definitions, tables, columns with their known values, and the join path between them.

- If the question uses a business word (revenue, active user, churn, conversion, customer) that has **no definition**, ask the user what it means before you answer. Offer the likely options in one question, for example: "Should revenue include refunded orders and internal test accounts?" Then save the answer:
  `jg define revenue --definition "..." --measure orders.total_cents --requires "orders.status = 'paid'" --requires "customers.is_test = 0"`
- If a definition exists, use it exactly. Do not invent a looser one.
- Use the values listed in the map (`paid`, not `Paid`).

## 3. Write the query

- Use the joins `jg lookup` or `jg path A B` shows. Qualify every column with its table alias.
- When you add up a table's numbers and also need a table that has many rows per row of it (orders and their line items), aggregate the many side in a subquery first, then join.
- Apply every `requires` filter of each definition you use, and every table's `always_filter`.

## 4. Check, fix, repeat

`jg check --sql "<query>"` (add `--metric "<term>"` for each glossary term the query computes, if its measure column is not obvious). Exit code 0 means clean, 1 errors, 2 warnings.

Fix every finding and check again. A warning can be accepted only when you can say why it does not apply to this question, and you must tell the user that reason in your answer.

| finding | what it means |
|---|---|
| `fan-out` | a SUM/AVG/COUNT is inflated because a join repeats rows |
| `missing-filter` | a definition or table requires a filter the query lacks |
| `different-filter` | the query filters the right column with a different condition |
| `unknown-value` | a string compared to a column is not one of its known values |
| `unknown-join` | the join is not a known relationship (wrong keys?) |
| `unknown-column`, `unknown-table` | it does not exist; use the suggestion |
| `read-only` | only SELECT queries are allowed |

## 5. Run it

`jg run --sql "<query>"` checks again, then runs read-only and prints up to 200 rows (`--limit`). It refuses to run with errors, and with warnings unless you pass `--accept "<reason>"`.

## 6. Answer

Lead with the answer in plain words, then show:
- the SQL you ran,
- the definitions you applied, quoted from the map,
- any assumption, accepted warning or caveat (time zone, partial month, rows truncated).

If you could not make the check pass, say so and say what is uncertain. Never present an unchecked number as fact.

See `references/map-format.md` for every field of the map.
