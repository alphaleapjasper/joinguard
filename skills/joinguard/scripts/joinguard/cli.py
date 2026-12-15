"""jg: the joinguard command line."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

from . import __version__
from .check import check
from .db import connect, parse_url, redact
from .introspect import introspect
from .lookup import list_all, lookup
from .mapfile import MAP_NAME, DataMap, draft, find_map, load, merge

SENSITIVE = re.compile(r"(email|e_mail|name|phone|mobile|address|street|token|password|secret|ssn|iban|card|ip)", re.I)
TEXTY = re.compile(r"(CHAR|TEXT|STRING|ENUM|VARCHAR|^$)", re.I)


def _load_map(path_arg: str | None, required: bool = True) -> DataMap | None:
    path = find_map(path_arg)
    if not path or not os.path.exists(path):
        if required:
            raise SystemExit(f"joinguard: no {MAP_NAME} found. Run `jg map --db <url>` first.")
        return None
    return load(path)


def _target(dmap: DataMap | None, db_arg: str | None):
    url = db_arg or os.environ.get("JOINGUARD_DB") or (dmap.database if dmap else None)
    if not url:
        raise SystemExit("joinguard: no database. Pass --db, set JOINGUARD_DB, or set `database:` in the map.")
    target = parse_url(url)
    base = os.path.dirname(os.path.abspath(dmap.path)) if (dmap and dmap.path and not db_arg) else os.getcwd()
    return target, base


def _dialect(dmap: DataMap | None, args) -> str:
    if getattr(args, "dialect", None):
        return args.dialect
    if dmap and dmap.dialect:
        return dmap.dialect
    url = (getattr(args, "db", None) or os.environ.get("JOINGUARD_DB") or (dmap.database if dmap else "") or "")
    try:
        return parse_url(url).dialect
    except SystemExit:
        return "sqlite"


def _read_sql(args) -> str:
    if getattr(args, "sql", None):
        return args.sql
    if getattr(args, "file", None):
        with open(args.file, encoding="utf-8") as f:
            return f.read()
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise SystemExit("joinguard: pass the query with --sql, --file, or on stdin")


def _sample_values(conn, kind: str, schema) -> dict:
    out = {}
    for tname, t in schema.items():
        for c in t.columns:
            if c.pk or not TEXTY.search(c.type or "") or SENSITIVE.search(c.name) or c.name.lower().endswith("_id"):
                continue
            q = (f'SELECT DISTINCT "{c.name}" FROM (SELECT "{c.name}" FROM "{tname}" LIMIT 5000) s '
                 f'WHERE "{c.name}" IS NOT NULL LIMIT 13')
            n_q = f'SELECT COUNT("{c.name}") FROM (SELECT "{c.name}" FROM "{tname}" LIMIT 5000) s'
            try:
                if kind == "postgres":
                    with conn.cursor() as cur:
                        cur.execute(q)
                        vals = [r[0] for r in cur.fetchall()]
                        cur.execute(n_q)
                        n = cur.fetchone()[0]
                else:
                    vals = [r[0] for r in conn.execute(q).fetchall()]
                    n = conn.execute(n_q).fetchone()[0]
            except Exception:
                if kind == "postgres":
                    conn.rollback()
                continue
            # keep only short, repeated, label-like values (statuses, types, countries)
            if 0 < len(vals) <= 12 and n >= 4 * len(vals) and all(isinstance(v, str) and len(v) <= 40 for v in vals):
                out[(tname, c.name)] = sorted(vals)
    return out


def cmd_map(args) -> int:
    old = _load_map(args.map, required=False) if args.refresh else None
    target, base = _target(old, args.db)
    conn = connect(target, base)
    schema = introspect(conn, target.kind, args.schema)
    if not schema:
        raise SystemExit("joinguard: the database has no tables I can read")
    values = {} if args.no_values else _sample_values(conn, target.kind, schema)
    db_for_file = args.db or (old.database if old else None)
    new = draft(schema, db_for_file, values)
    new.dialect = target.dialect
    out_path = args.out or (old.path if old else MAP_NAME)
    if old:
        merged, notes = merge(old, new)
        merged.save(out_path)
        print(f"updated {out_path}")
        for n in notes or ["no changes in the database"]:
            print(f"- {n}")
        return 0
    if os.path.exists(out_path) and not args.force:
        raise SystemExit(f"joinguard: {out_path} exists. Use --refresh to update it, or --force to overwrite.")
    new.save(out_path)
    inferred = [r for r in new.relationships if r.source == "inferred"]
    print(f"wrote {out_path}: {len(schema)} tables, {len(new.relationships)} joins "
          f"({len(inferred)} inferred from column names), database {redact(db_for_file or '')}")
    print("next: fill in table descriptions, confirm inferred joins, and add the business words")
    print("      this database's questions use (revenue, active customer...) with `jg define`.")
    return 0


def cmd_lookup(args) -> int:
    dmap = _load_map(args.map)
    print(list_all(dmap) if args.all else lookup(dmap, " ".join(args.words)))
    return 0


def cmd_path(args) -> int:
    dmap = _load_map(args.map)
    p = dmap.join_path(args.a, args.b)
    if p is None:
        print(f"no known join path between {args.a} and {args.b}")
        return 1
    for r in p:
        print(f"{r.many} = {r.one}   (many {r.many_table} rows per {r.one_table} row)")
    return 0


def cmd_check(args) -> int:
    dmap = _load_map(args.map)
    rep = check(_read_sql(args), dmap, _dialect(dmap, args), tuple(args.metric or ()))
    print(json.dumps(rep.as_dict(), indent=2) if args.json else rep.render())
    return rep.exit_code()


def cmd_run(args) -> int:
    dmap = _load_map(args.map)
    sql = _read_sql(args).strip().rstrip(";")
    dialect = _dialect(dmap, args)
    rep = check(sql, dmap, dialect, tuple(args.metric or ()))
    print(rep.render())
    if rep.errors:
        print("not run: fix the errors first")
        return 1
    if rep.warnings and not args.accept:
        print('not run: fix the warnings, or rerun with --accept "<why each warning is fine>" and tell the user why')
        return 2
    target, base = _target(dmap, args.db)
    conn = connect(target, base)
    wrapped = f"SELECT * FROM ({sql}) AS jg_result LIMIT {int(args.limit) + 1}"
    if target.kind == "postgres":
        with conn.cursor() as cur:
            cur.execute(wrapped)
            cols = [d.name for d in cur.description]
            rows = cur.fetchall()
        conn.rollback()
    else:
        cur = conn.execute(wrapped)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
    more = len(rows) > args.limit
    rows = rows[: args.limit]
    if args.json:
        print(json.dumps({"columns": cols, "rows": rows, "truncated": more}, default=str))
        return 0
    print("")
    _print_table(cols, rows)
    print(f"({len(rows)} row{'s' if len(rows) != 1 else ''}{', more not shown' if more else ''})")
    return 0


def _print_table(cols, rows) -> None:
    cells = [[str(c) for c in cols]] + [["NULL" if v is None else str(v) for v in r] for r in rows]
    widths = [min(40, max(len(r[i]) for r in cells)) for i in range(len(cols))]
    for n, r in enumerate(cells):
        print("  ".join(v[:40].ljust(widths[i]) for i, v in enumerate(r)).rstrip())
        if n == 0:
            print("  ".join("-" * w for w in widths))


def cmd_define(args) -> int:
    dmap = _load_map(args.map)
    entry = dict(dmap.glossary.get(args.term) or {})
    if args.definition:
        entry["definition"] = args.definition
    if args.measure:
        t, _, c = args.measure.partition(".")
        if not c or c not in dmap.columns(t):
            raise SystemExit(f"joinguard: {args.measure} is not a column in the map (use table.column)")
        entry["measure"] = args.measure
    if args.sql:
        entry["sql"] = args.sql
    if args.requires:
        entry["requires"] = list(dict.fromkeys((entry.get("requires") or []) + args.requires))
        dialect = _dialect(dmap, args)
        probe = check("SELECT 1 FROM " + " CROSS JOIN ".join(
            sorted({m.split(".")[0] for r in args.requires for m in re.findall(r"[A-Za-z_]\w*\.[A-Za-z_]\w*", r)})
            or ["(SELECT 1) x"]) + " WHERE " + " AND ".join(f"({r})" for r in args.requires), dmap, dialect)
        bad = [f for f in probe.errors]
        if bad:
            raise SystemExit("joinguard: the filter does not match the map: " + bad[0].message)
    if args.synonym:
        entry["synonyms"] = list(dict.fromkeys((entry.get("synonyms") or []) + args.synonym))
    if args.notes:
        entry["notes"] = args.notes
    if "definition" not in entry:
        raise SystemExit("joinguard: a new term needs --definition")
    dmap.glossary[args.term] = entry
    dmap.save()
    print(f"saved {args.term} in {dmap.path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jg", description="joinguard: help a coding agent answer data questions it can defend")
    p.add_argument("--version", action="version", version=f"joinguard {__version__}")
    p.add_argument("--map", help=f"path to the data map (default: nearest {MAP_NAME})")
    sub = p.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("map", help="draft or refresh the data map from a database")
    m.add_argument("--db", help="sqlite:///file.db, duckdb:///file.duckdb or postgresql://... (${VAR} is expanded)")
    m.add_argument("--schema", help="schema to read (default main / public)")
    m.add_argument("--out", help=f"where to write the map (default {MAP_NAME})")
    m.add_argument("--refresh", action="store_true", help="add new tables and columns, keep your edits")
    m.add_argument("--force", action="store_true", help="overwrite an existing map")
    m.add_argument("--no-values", action="store_true", help="do not sample label values such as statuses")
    m.set_defaults(fn=cmd_map)

    lk = sub.add_parser("lookup", help="find the tables, joins and definitions for a question")
    lk.add_argument("words", nargs="*")
    lk.add_argument("--all", action="store_true", help="list every table")
    lk.set_defaults(fn=cmd_lookup)

    pa = sub.add_parser("path", help="show how two tables join")
    pa.add_argument("a")
    pa.add_argument("b")
    pa.set_defaults(fn=cmd_path)

    for name, fn, helptext in (("check", cmd_check, "check a query against the map"),
                               ("run", cmd_run, "check, then run a query read-only")):
        c = sub.add_parser(name, help=helptext)
        c.add_argument("--sql")
        c.add_argument("--file")
        c.add_argument("--metric", action="append", help="a glossary term the query is meant to compute")
        c.add_argument("--dialect", choices=["sqlite", "duckdb", "postgres"])
        c.add_argument("--json", action="store_true")
        if name == "run":
            c.add_argument("--db")
            c.add_argument("--limit", type=int, default=200)
            c.add_argument("--accept", help="run despite warnings; say why each one is fine")
        c.set_defaults(fn=fn)

    d = sub.add_parser("define", help="save what a business word means")
    d.add_argument("term")
    d.add_argument("--definition")
    d.add_argument("--measure", help="table.column the metric adds up")
    d.add_argument("--sql", help="the expression, e.g. SUM(orders.total_cents) / 100.0")
    d.add_argument("--requires", action="append", help="a filter the metric always needs")
    d.add_argument("--synonym", action="append")
    d.add_argument("--notes")
    d.add_argument("--dialect", choices=["sqlite", "duckdb", "postgres"])
    d.set_defaults(fn=cmd_define)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
