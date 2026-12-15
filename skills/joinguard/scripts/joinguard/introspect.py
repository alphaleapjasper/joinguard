"""Read a database's tables, columns, keys and foreign keys."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Column:
    name: str
    type: str
    pk: bool = False


@dataclass
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    fks: list[tuple[str, str, str]] = field(default_factory=list)  # (column, ref_table, ref_column)


def introspect(conn, kind: str, schema: str | None = None) -> dict[str, Table]:
    if kind == "sqlite":
        return _sqlite(conn)
    if kind == "duckdb":
        return _duckdb(conn, schema or "main")
    if kind == "postgres":
        return _postgres(conn, schema or "public")
    raise ValueError(kind)


def _sqlite(conn) -> dict[str, Table]:
    out: dict[str, Table] = {}
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    for (name,) in rows:
        t = Table(name)
        for _cid, cname, ctype, _nn, _dflt, pk in conn.execute(f'PRAGMA table_info("{name}")'):
            t.columns.append(Column(cname, (ctype or "").upper(), bool(pk)))
        for fk in conn.execute(f'PRAGMA foreign_key_list("{name}")'):
            # id, seq, table, from, to, on_update, on_delete, match
            ref_col = fk[4]
            if ref_col is None:
                ref_col = "id"
            t.fks.append((fk[3], fk[2], ref_col))
        out[name] = t
    return out


def _duckdb(conn, schema: str) -> dict[str, Table]:
    out: dict[str, Table] = {}
    cols = conn.execute(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = ? ORDER BY table_name, ordinal_position",
        [schema],
    ).fetchall()
    for tname, cname, ctype in cols:
        out.setdefault(tname, Table(tname)).columns.append(Column(cname, str(ctype).upper()))
    cons = conn.execute(
        "SELECT table_name, constraint_type, constraint_column_names, referenced_table, referenced_column_names "
        "FROM duckdb_constraints() WHERE schema_name = ?",
        [schema],
    ).fetchall()
    for tname, ctype, ccols, rtable, rcols in cons:
        if tname not in out:
            continue
        if ctype == "PRIMARY KEY":
            for c in out[tname].columns:
                if c.name in ccols:
                    c.pk = True
        elif ctype == "FOREIGN KEY" and rtable:
            for a, b in zip(ccols, rcols or []):
                out[tname].fks.append((a, rtable, b))
    return out


def _postgres(conn, schema: str) -> dict[str, Table]:
    out: dict[str, Table] = {}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT table_name, column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = %s ORDER BY table_name, ordinal_position",
            (schema,),
        )
        for tname, cname, ctype in cur.fetchall():
            out.setdefault(tname, Table(tname)).columns.append(Column(cname, str(ctype).upper()))
        cur.execute(
            """
            SELECT tc.table_name, tc.constraint_type, kcu.column_name,
                   ccu.table_name AS ref_table, ccu.column_name AS ref_column
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
            LEFT JOIN information_schema.constraint_column_usage ccu
              ON tc.constraint_name = ccu.constraint_name AND tc.constraint_type = 'FOREIGN KEY'
            WHERE tc.table_schema = %s AND tc.constraint_type IN ('PRIMARY KEY', 'FOREIGN KEY')
            """,
            (schema,),
        )
        for tname, ctype, col, rtable, rcol in cur.fetchall():
            if tname not in out:
                continue
            if ctype == "PRIMARY KEY":
                for c in out[tname].columns:
                    if c.name == col:
                        c.pk = True
            elif rtable:
                out[tname].fks.append((col, rtable, rcol))
        conn.rollback()
    return out
