"""Static checks that hold a SQL query to the data map before it runs."""

from __future__ import annotations

import difflib
import re
from collections import deque
from dataclasses import dataclass, field, asdict

import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError, ParseError, SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope

from .mapfile import DataMap

WRITE_NODES = tuple(
    getattr(exp, n)
    for n in ("Insert", "Update", "Delete", "Drop", "Create", "Alter", "Merge", "Command", "TruncateTable", "Copy")
    if hasattr(exp, n)
)
RISKY_AGGS = (exp.Sum, exp.Avg, exp.Count)


@dataclass
class Finding:
    severity: str  # error | warn
    code: str
    message: str
    hint: str = ""


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    metrics: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "warn"]

    def add(self, severity: str, code: str, message: str, hint: str = "") -> None:
        if not any(f.code == code and f.message == message for f in self.findings):
            self.findings.append(Finding(severity, code, message, hint))

    def exit_code(self) -> int:
        return 1 if self.errors else (2 if self.warnings else 0)

    def as_dict(self) -> dict:
        return {
            "ok": not self.findings,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "tables": self.tables,
            "metrics": self.metrics,
            "findings": [asdict(f) for f in self.findings],
        }

    def render(self) -> str:
        lines = []
        if not self.findings:
            lines.append("joinguard check: passed")
        else:
            lines.append(f"joinguard check: {len(self.errors)} error(s), {len(self.warnings)} warning(s)")
            for f in self.errors + self.warnings:
                lines.append(f"{f.severity.upper():5} {f.code}: {f.message}")
                if f.hint:
                    lines.append(f"      fix: {f.hint}")
        if self.tables:
            lines.append("tables: " + ", ".join(self.tables))
        if self.metrics:
            lines.append("definitions applied: " + ", ".join(self.metrics))
        return "\n".join(lines)


def _close(word: str, options) -> str:
    m = difflib.get_close_matches(word.lower(), [o.lower() for o in options], n=1, cutoff=0.6)
    if not m:
        return ""
    for o in options:
        if o.lower() == m[0]:
            return o
    return ""


def _conjuncts(e: exp.Expression):
    if isinstance(e, exp.And):
        yield from _conjuncts(e.left)
        yield from _conjuncts(e.right)
    elif isinstance(e, exp.Paren):
        yield from _conjuncts(e.this)
    else:
        yield e


def _canonical(pred: exp.Expression, dialect: str, alias_to_table: dict[str, str] | None = None) -> str:
    p = pred.copy()
    for col in p.find_all(exp.Column):
        t = col.table.lower()
        if alias_to_table is not None and t in alias_to_table:
            t = alias_to_table[t]
        col.set("table", exp.to_identifier(t.lower()))
        col.set("this", exp.to_identifier(col.name.lower()))
    if isinstance(p, (exp.EQ, exp.NEQ)) and isinstance(p.left, exp.Literal) and isinstance(p.right, exp.Column):
        p = p.__class__(this=p.right, expression=p.left)
    # keyword case does not matter; the case of string values does
    return re.sub(r"\s+", " ", p.sql(dialect=dialect, identify=False, normalize=False).strip())


def _cols_of(pred: exp.Expression, alias_to_table: dict[str, str] | None = None) -> set[str]:
    out = set()
    for col in pred.find_all(exp.Column):
        t = col.table.lower()
        if alias_to_table is not None:
            t = alias_to_table.get(t, t)
        out.add(f"{t}.{col.name.lower()}")
    return out


def _own(node: exp.Expression, select: exp.Select) -> bool:
    """True when node belongs to this SELECT and not to a subquery inside it."""
    return node.find_ancestor(exp.Select) is select


def check(sql: str, dmap: DataMap, dialect: str = "sqlite", metrics: tuple[str, ...] = ()) -> Report:
    rep = Report()
    try:
        stmts = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except (ParseError, SqlglotError) as e:
        rep.add("error", "parse", f"the query does not parse as {dialect} SQL: {str(e).splitlines()[0]}")
        return rep
    if len(stmts) != 1:
        rep.add("error", "one-statement", f"send exactly one SELECT statement (got {len(stmts)})")
        return rep
    tree = stmts[0]
    if WRITE_NODES and (isinstance(tree, WRITE_NODES) or any(tree.find(t) for t in WRITE_NODES)):
        rep.add("error", "read-only", "joinguard only checks and runs read-only SELECT queries")
        return rep
    if not isinstance(tree, (exp.Select, exp.SetOperation, exp.Subquery)):
        rep.add("error", "read-only", f"expected a SELECT query, got {tree.key.upper()}")
        return rep

    # ---- unknown tables and columns ----------------------------------------
    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    table_names = list(dmap.tables)
    for t in tree.find_all(exp.Table):
        name = t.name
        if not name or name.lower() in cte_names:
            continue
        if dmap.table(name) is None:
            near = _close(name, table_names)
            rep.add("error", "unknown-table", f"table {name} is not in the data map",
                    f"did you mean {near}?" if near else "run `jg lookup` to find the right table")
    if rep.errors:
        return rep

    for scope in traverse_scope(tree):
        alias_map = {a.lower(): s.name for a, s in scope.sources.items() if isinstance(s, exp.Table)}
        for col in scope.columns:
            if not col.table:
                continue
            real = alias_map.get(col.table.lower())
            if real is None:
                continue
            cols = dmap.columns(real)
            if cols and col.name.lower() not in {c.lower() for c in cols}:
                near = _close(col.name, list(cols))
                rep.add("error", "unknown-column", f"{real}.{col.name} does not exist",
                        f"did you mean {real}.{near}?" if near else f"columns of {real}: {', '.join(list(cols)[:15])}")
    if rep.errors:
        return rep

    try:
        q = qualify(tree.copy(), schema=dmap.schema_for_sqlglot(), dialect=dialect,
                    validate_qualify_columns=True, quote_identifiers=False, identify=False)
    except OptimizeError as e:
        msg = str(e).splitlines()[0]
        rep.add("error", "unknown-column", f"a column could not be matched to any table: {msg}",
                "qualify every column with its table alias and check names with `jg lookup`")
        return rep

    # ---- walk each SELECT --------------------------------------------------
    predicates: set[str] = set()
    pred_cols: set[str] = set()
    aggregated_cols: set[str] = set()
    used_tables: set[str] = set()

    for scope in traverse_scope(q):
        sel = scope.expression
        if not isinstance(sel, exp.Select):
            continue
        alias_map = {a.lower(): s.name.lower() for a, s in scope.sources.items() if isinstance(s, exp.Table)}
        used_tables.update(alias_map.values())

        conditions: list[exp.Expression] = []
        if sel.args.get("where"):
            conditions.append(sel.args["where"].this)
        if sel.args.get("having"):
            conditions.append(sel.args["having"].this)
        for j in sel.args.get("joins") or []:
            if j.args.get("on"):
                conditions.append(j.args["on"])

        edges = []  # (alias_a, col_a, alias_b, col_b)
        for cond in conditions:
            for c in _conjuncts(cond):
                if any(not _own(n, sel) for n in c.find_all(exp.Column)):
                    continue
                predicates.add(_canonical(c, dialect, alias_map))
                pred_cols.update(_cols_of(c, alias_map))
                if isinstance(c, exp.EQ) and isinstance(c.left, exp.Column) and isinstance(c.right, exp.Column):
                    la, ra = c.left.table.lower(), c.right.table.lower()
                    if la != ra and la in alias_map and ra in alias_map:
                        edges.append((la, c.left.name.lower(), ra, c.right.name.lower()))
                _check_values(c, alias_map, dmap, rep)

        # joins: are they known relationships?
        graph: dict[str, list[tuple[str, bool]]] = {a: [] for a in alias_map}
        for la, lc, ra, rc in edges:
            lt, rt = alias_map[la], alias_map[ra]
            rel = dmap.relationship_between(lt, lc, rt, rc)
            if rel is None:
                both_ids = lc == rc == "id"
                path = dmap.join_path(lt, rt)
                hint = ""
                if path:
                    hint = "known join path: " + " -> ".join(f"{r.many} = {r.one}" for r in path)
                rep.add("warn", "unknown-join",
                        f"{lt}.{lc} = {rt}.{rc} is not a relationship in the data map"
                        + (" (it matches two primary keys, which is rarely right)" if both_ids else ""),
                        hint or "if this join is right, add it under relationships in joinguard.yaml")
                continue
            if rel.kind == "one_to_one":
                graph[la].append((ra, False))
                graph[ra].append((la, False))
                continue
            l_is_many = rel.many_table == lt and rel.many_col == lc
            # moving from the one side to the many side multiplies rows
            if l_is_many:
                graph[ra].append((la, True))
                graph[la].append((ra, False))
            else:
                graph[la].append((ra, True))
                graph[ra].append((la, False))

        # fan-out: an aggregate over a table whose rows were multiplied by a join
        for agg in sel.find_all(exp.AggFunc):
            if not _own(agg, sel):
                continue
            for col in agg.find_all(exp.Column):
                t = alias_map.get(col.table.lower())
                if t:
                    aggregated_cols.add(f"{t}.{col.name.lower()}")
            if not isinstance(agg, RISKY_AGGS):
                continue
            if isinstance(agg, exp.Count) and (isinstance(agg.this, (exp.Distinct, exp.Star)) or agg.this is None):
                continue
            if agg.find(exp.Distinct):
                continue
            aliases = {c.table.lower() for c in agg.find_all(exp.Column) if c.table.lower() in alias_map}
            for a in aliases:
                multipliers = _fanned(graph, a)
                if multipliers:
                    many = ", ".join(sorted({alias_map[m] for m in multipliers}))
                    rep.add(
                        "warn",
                        "fan-out",
                        f"{agg.sql(dialect=dialect)} adds up {alias_map[a]} rows after joining {many}, "
                        f"which has many rows per {alias_map[a]} row, so each {alias_map[a]} value is counted more than once",
                        f"aggregate {many} in a subquery grouped by its key first, then join the result",
                    )

    rep.tables = sorted(used_tables)

    # ---- business definitions --------------------------------------------
    wanted = {m.lower() for m in metrics}
    for term, entry in dmap.glossary.items():
        measure = str(entry.get("measure") or "").lower()
        if term.lower() in wanted or (measure and measure in aggregated_cols):
            rep.metrics.append(term)
            for req in entry.get("requires") or []:
                _require(req, f'"{term}" ({entry.get("definition", "").strip()})', predicates, pred_cols,
                         used_tables, dialect, rep)
    for m in wanted - {t.lower() for t in dmap.glossary}:
        rep.add("warn", "unknown-term", f'"{m}" has no definition in the glossary',
                "ask the user what it means and add it with `jg define`")

    for tname in sorted(used_tables):
        t = dmap.table(tname) or {}
        for req in _as_list(t.get("always_filter")):
            _require(req, f"table {tname}", predicates, pred_cols, used_tables, dialect, rep)
    return rep


def _as_list(v) -> list:
    if not v:
        return []
    return v if isinstance(v, list) else [v]


def _require(req: str, owner: str, predicates, pred_cols, used_tables, dialect, rep: Report) -> None:
    try:
        p = sqlglot.parse_one(req, read=dialect)
    except SqlglotError:
        rep.add("warn", "bad-map", f"could not parse the filter {req!r} in the data map")
        return
    want = _canonical(p, dialect)
    if want in predicates:
        return
    cols = _cols_of(p)
    tables = {c.split(".")[0] for c in cols}
    missing_tables = tables - used_tables
    if missing_tables:
        rep.add("warn", "missing-filter",
                f"{owner} requires {req}, but the query does not join {', '.join(sorted(missing_tables))}",
                f"join {', '.join(sorted(missing_tables))} and add WHERE {req}")
    elif cols and cols <= pred_cols:
        rep.add("warn", "different-filter",
                f"{owner} requires {req}; the query filters these columns differently",
                "make sure the condition matches the definition, or update the definition")
    else:
        rep.add("warn", "missing-filter", f"{owner} requires {req}", f"add WHERE {req}")


def _fanned(graph: dict[str, list[tuple[str, bool]]], start: str) -> set[str]:
    """Aliases reached from start through at least one one-to-many step."""
    out: set[str] = set()
    seen = {start}
    q = deque([start])
    while q:
        node = q.popleft()
        for nxt, step_fans in graph.get(node, []):
            if nxt in seen:
                continue
            seen.add(nxt)
            if step_fans:
                out.add(nxt)
            q.append(nxt)
    return out


def _check_values(c: exp.Expression, alias_map: dict[str, str], dmap: DataMap, rep: Report) -> None:
    col, lits = None, []
    if isinstance(c, (exp.EQ, exp.NEQ)):
        a, b = c.left, c.right
        if isinstance(b, exp.Column):
            a, b = b, a
        if isinstance(a, exp.Column) and isinstance(b, exp.Literal) and b.is_string:
            col, lits = a, [b.this]
    elif isinstance(c, exp.In) and isinstance(c.this, exp.Column):
        col = c.this
        lits = [e.this for e in c.expressions if isinstance(e, exp.Literal) and e.is_string]
    if col is None or not lits:
        return
    t = alias_map.get(col.table.lower())
    if not t:
        return
    entry = dmap.columns(t).get(col.name) or {}
    values = entry.get("values") if isinstance(entry, dict) else None
    if not values:
        return
    known = [str(v) for v in values]
    for lit in lits:
        if lit not in known:
            near = _close(lit, known)
            rep.add("warn", "unknown-value", f"{t}.{col.name} has no value {lit!r} (known values: {', '.join(known)})",
                    f"did you mean {near!r}?" if near else "check the value, or add it to the map")
