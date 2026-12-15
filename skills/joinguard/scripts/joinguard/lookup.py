"""Find the tables, columns, joins and definitions that match a question's words."""

from __future__ import annotations

import re

from .mapfile import DataMap

STOP = set(
    "a an and are as at be by for from how in is it last many me much of on or per show the this to was were what "
    "when which who with by our my we did does do each between than top most least give list".split()
)


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9_]+", text.lower()) if w not in STOP and len(w) > 1]


def _stem(w: str) -> str:
    for suf in ("ies", "es", "s"):
        if w.endswith(suf) and len(w) > len(suf) + 2:
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def lookup(dmap: DataMap, text: str) -> str:
    words = {_stem(w) for w in _words(text)}
    out: list[str] = []

    terms = []
    for term, e in dmap.glossary.items():
        names = [term] + list(e.get("synonyms") or [])
        hay = {_stem(w) for n in names for w in _words(str(n))}
        if words & hay:
            terms.append((term, e))
    if terms:
        out.append("DEFINITIONS (use these exactly; they are the business's own)")
        for term, e in terms:
            out.append(f"- {term}: {str(e.get('definition', '')).strip()}")
            if e.get("sql"):
                out.append(f"    sql: {e['sql']}")
            if e.get("measure"):
                out.append(f"    measure: {e['measure']}")
            for r in e.get("requires") or []:
                out.append(f"    requires: {r}")
            if e.get("notes"):
                out.append(f"    notes: {e['notes']}")
    else:
        out.append("DEFINITIONS: none of the question's words is in the glossary.")
        out.append("  If the question uses a business word (revenue, active user, churn...), ask the user what it")
        out.append("  means before you answer, then save it with `jg define`.")

    hits: dict[str, list[str]] = {}
    for tname, t in dmap.tables.items():
        tw = {_stem(w) for w in _words(tname)}
        desc = {_stem(w) for w in _words(str(t.get("description") or ""))}
        score_t = bool(words & tw) or bool(words & desc)
        cols = []
        for cname, c in (t.get("columns") or {}).items():
            cw = {_stem(w) for w in _words(cname)} | {_stem(w) for w in _words(str((c or {}).get("description") or ""))}
            if words & cw:
                cols.append(cname)
        if score_t or cols:
            hits[tname] = cols
    for term, e in terms:
        for ref in [e.get("measure")] + list(e.get("requires") or []):
            for m in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)", str(ref or "")):
                if dmap.table(m[0]) is not None:
                    hits.setdefault(next(k for k in dmap.tables if k.lower() == m[0].lower()), []).append(m[1])

    if hits:
        out.append("")
        out.append("TABLES")
        for tname, cols in hits.items():
            t = dmap.tables[tname]
            desc = str(t.get("description") or "").strip()
            out.append(f"- {tname}" + (f": {desc}" if desc else ""))
            if t.get("always_filter"):
                out.append(f"    always filter: {t['always_filter']}")
            for cname, c in (t.get("columns") or {}).items():
                c = c or {}
                mark = "*" if cname in cols else " "
                extra = []
                if c.get("description"):
                    extra.append(str(c["description"]).strip())
                if c.get("values"):
                    extra.append("values: " + ", ".join(map(str, c["values"])))
                out.append(f"   {mark} {cname} {c.get('type', '')}" + (f"  -- {'; '.join(extra)}" if extra else ""))
        names = list(hits)
        joins = []
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                p = dmap.join_path(a, b)
                if p:
                    for r in p:
                        line = f"{r.many} = {r.one}   (many {r.many_table} rows per {r.one_table} row)"
                        if r.kind == "one_to_one":
                            line = f"{r.many} = {r.one}   (one to one)"
                        if r.source == "inferred":
                            line += "  [inferred, unconfirmed]"
                        if line not in joins:
                            joins.append(line)
        if joins:
            out.append("")
            out.append("JOINS")
            out.extend("- " + j for j in joins)
    else:
        out.append("")
        out.append("TABLES: no table or column matched. Try other words, or `jg lookup --all` to list every table.")
    return "\n".join(out)


def list_all(dmap: DataMap) -> str:
    out = []
    for tname, t in dmap.tables.items():
        cols = ", ".join((t.get("columns") or {}).keys())
        desc = str(t.get("description") or "").strip()
        out.append(f"- {tname}" + (f": {desc}" if desc else "") + f"\n    {cols}")
    if dmap.glossary:
        out.append("\nGLOSSARY: " + ", ".join(dmap.glossary))
    return "\n".join(out)
