"""The data map: tables, joins and business definitions, kept in joinguard.yaml."""

from __future__ import annotations

import os
import re
from collections import deque
from dataclasses import dataclass, field

import yaml

from .introspect import Table

MAP_NAME = "joinguard.yaml"

class _Flow(dict):
    """A small mapping written on one line, like {type: TEXT, values: [a, b]}."""


class _Dumper(yaml.SafeDumper):
    pass


class _FlowList(list):
    pass


_Dumper.add_representer(_FlowList, lambda d, data: d.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=True))
_Dumper.add_representer(_Flow, lambda d, data: d.represent_mapping("tag:yaml.org,2002:map", data, flow_style=True))


def _flowify(tables: dict) -> dict:
    out = {}
    for tname, t in tables.items():
        t = dict(t or {})
        cols = {}
        for cname, c in (t.get("columns") or {}).items():
            c = dict(c or {})
            cols[cname] = _Flow(c) if len(str(c)) <= 90 else c
        t["columns"] = cols
        if isinstance(t.get("primary_key"), list):
            t["primary_key"] = _FlowList(t["primary_key"])
        out[tname] = t
    return out


HEADER = """\
# joinguard data map
#
# Your coding agent reads this before it writes SQL, and `jg check` holds every
# query to it. Edit it like code: review it, commit it, keep it true.
#
#   tables         what each table holds. `always_filter` is a condition every
#                  query on the table must keep, like "orders.deleted_at IS NULL".
#   relationships  how tables join. `many` is the side with many rows per key.
#                  Joins marked `source: inferred` were guessed from column names:
#                  confirm or delete them.
#   glossary       what your business words mean. For a metric, `measure` is the
#                  column it adds up and `requires` lists the filters it needs.
#
# Docs: https://github.com/alphaleapjasper/joinguard/blob/main/skills/joinguard/references/map-format.md
"""


@dataclass
class Relationship:
    many: str  # table.column on the side with many rows per key
    one: str  # table.column on the side with one row per key
    source: str = "foreign_key"
    kind: str = "many_to_one"  # or one_to_one

    @property
    def many_table(self) -> str:
        return self.many.split(".", 1)[0].lower()

    @property
    def one_table(self) -> str:
        return self.one.split(".", 1)[0].lower()

    @property
    def many_col(self) -> str:
        return self.many.split(".", 1)[1].lower()

    @property
    def one_col(self) -> str:
        return self.one.split(".", 1)[1].lower()


@dataclass
class DataMap:
    path: str | None
    database: str | None
    tables: dict = field(default_factory=dict)
    relationships: list[Relationship] = field(default_factory=list)
    glossary: dict = field(default_factory=dict)
    dialect: str | None = None

    # ---- lookups -------------------------------------------------------
    def table(self, name: str) -> dict | None:
        name = name.lower()
        for k, v in self.tables.items():
            if k.lower() == name:
                return v
        return None

    def columns(self, table: str) -> dict:
        t = self.table(table)
        return (t or {}).get("columns", {}) or {}

    def schema_for_sqlglot(self) -> dict:
        return {
            tname: {cname: str((c or {}).get("type") or "TEXT") for cname, c in (t.get("columns") or {}).items()}
            for tname, t in self.tables.items()
        }

    def relationship_between(self, a: str, a_col: str, b: str, b_col: str) -> Relationship | None:
        a, a_col, b, b_col = a.lower(), a_col.lower(), b.lower(), b_col.lower()
        for r in self.relationships:
            if (r.many_table, r.many_col, r.one_table, r.one_col) in ((a, a_col, b, b_col), (b, b_col, a, a_col)):
                return r
        return None

    def join_path(self, start: str, goal: str) -> list[Relationship] | None:
        start, goal = start.lower(), goal.lower()
        if start == goal:
            return []
        seen = {start}
        q: deque[tuple[str, list[Relationship]]] = deque([(start, [])])
        while q:
            node, path = q.popleft()
            for r in self.relationships:
                for here, there in ((r.many_table, r.one_table), (r.one_table, r.many_table)):
                    if here == node and there not in seen:
                        if there == goal:
                            return path + [r]
                        seen.add(there)
                        q.append((there, path + [r]))
        return None

    # ---- persistence ---------------------------------------------------
    def to_yaml(self) -> str:
        doc = {"version": 1, "database": self.database}
        if self.dialect:
            doc["dialect"] = self.dialect
        doc["tables"] = _flowify(self.tables)
        doc["relationships"] = [
            {k: v for k, v in (("many", r.many), ("one", r.one), ("kind", r.kind), ("source", r.source))
             if not (k == "kind" and v == "many_to_one")}
            for r in self.relationships
        ]
        doc["glossary"] = self.glossary or {}
        body = yaml.dump(doc, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100)
        return HEADER + "\n" + body

    def save(self, path: str | None = None) -> str:
        path = path or self.path or MAP_NAME
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.to_yaml())
        self.path = path
        return path


def find_map(explicit: str | None = None) -> str | None:
    if explicit:
        return explicit
    env = os.environ.get("JOINGUARD_MAP")
    if env:
        return env
    d = os.getcwd()
    while True:
        p = os.path.join(d, MAP_NAME)
        if os.path.exists(p):
            return p
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def load(path: str) -> DataMap:
    with open(path, encoding="utf-8") as f:
        doc = yaml.safe_load(f) or {}
    rels = []
    for r in doc.get("relationships") or []:
        if not r or "many" not in r or "one" not in r:
            continue
        rels.append(Relationship(r["many"], r["one"], r.get("source", "human"), r.get("kind", "many_to_one")))
    glossary = {}
    for term, entry in (doc.get("glossary") or {}).items():
        if isinstance(entry, str):
            entry = {"definition": entry}
        glossary[str(term)] = entry or {}
    return DataMap(
        path=path,
        database=doc.get("database"),
        tables=doc.get("tables") or {},
        relationships=rels,
        glossary=glossary,
        dialect=doc.get("dialect"),
    )


# ---- drafting a map from a live database ----------------------------------

def _singular_forms(word: str) -> list[str]:
    w = word.lower()
    forms = [w, w + "s", w + "es"]
    if w.endswith("y"):
        forms.append(w[:-1] + "ies")
    return forms


def draft(schema: dict[str, Table], database: str | None, values: dict | None = None) -> DataMap:
    tables: dict = {}
    rels: list[Relationship] = []
    lower_names = {t.lower(): t for t in schema}
    for name, t in schema.items():
        cols = {}
        for c in t.columns:
            entry = {"type": c.type or "TEXT"}
            vals = (values or {}).get((name, c.name))
            if vals:
                entry["values"] = vals
            cols[c.name] = entry
        pks = [c.name for c in t.columns if c.pk]
        tables[name] = {"description": "", **({"primary_key": pks} if pks else {}), "columns": cols}
        for col, ref_t, ref_c in t.fks:
            rels.append(Relationship(f"{name}.{col}", f"{ref_t}.{ref_c}", "foreign_key"))

    known = {(r.many_table, r.many_col) for r in rels}
    for name, t in schema.items():
        for c in t.columns:
            m = re.fullmatch(r"(.+)_id", c.name.lower())
            if not m or (name.lower(), c.name.lower()) in known or c.pk:
                continue
            for cand in _singular_forms(m.group(1)):
                if cand in lower_names and cand != name.lower():
                    target = schema[lower_names[cand]]
                    if any(tc.name.lower() == "id" for tc in target.columns):
                        rels.append(Relationship(f"{name}.{c.name}", f"{target.name}.id", "inferred"))
                    break
    return DataMap(path=None, database=database, tables=tables, relationships=rels, glossary={})


def merge(old: DataMap, new: DataMap) -> tuple[DataMap, list[str]]:
    """Add tables, columns and joins that appeared in the database; keep every human edit."""
    notes: list[str] = []
    for tname, t in new.tables.items():
        if tname not in old.tables:
            old.tables[tname] = t
            notes.append(f"added table {tname}")
            continue
        ocols = old.tables[tname].setdefault("columns", {})
        for cname, c in t.get("columns", {}).items():
            if cname not in ocols:
                ocols[cname] = c
                notes.append(f"added column {tname}.{cname}")
            elif "values" in c and "values" not in (ocols[cname] or {}):
                ocols[cname]["values"] = c["values"]
    for tname in list(old.tables):
        if tname not in new.tables:
            notes.append(f"table {tname} is no longer in the database (kept in the map; delete it if it is gone)")
        else:
            for cname in list((old.tables[tname].get("columns") or {})):
                if cname not in new.tables[tname].get("columns", {}):
                    notes.append(f"column {tname}.{cname} is no longer in the database")
    have = {(r.many.lower(), r.one.lower()) for r in old.relationships}
    for r in new.relationships:
        if (r.many.lower(), r.one.lower()) not in have:
            old.relationships.append(r)
            notes.append(f"added join {r.many} -> {r.one} ({r.source})")
    return old, notes
