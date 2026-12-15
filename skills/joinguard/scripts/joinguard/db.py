"""Database connections. Every connection joinguard opens is read-only."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from urllib.parse import urlparse, unquote

_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def expand_env(url: str) -> str:
    """Replace ${VAR} with the environment variable, so secrets stay out of the map file."""

    def sub(m: re.Match) -> str:
        name = m.group(1)
        if name not in os.environ:
            raise SystemExit(f"joinguard: environment variable {name} is not set (used in the database URL)")
        return os.environ[name]

    return _ENV.sub(sub, url)


@dataclass
class Target:
    kind: str  # sqlite | duckdb | postgres
    url: str

    @property
    def dialect(self) -> str:
        return {"sqlite": "sqlite", "duckdb": "duckdb", "postgres": "postgres"}[self.kind]


def parse_url(url: str) -> Target:
    url = expand_env(url.strip())
    scheme = url.split(":", 1)[0].lower()
    if scheme == "sqlite":
        return Target("sqlite", url)
    if scheme == "duckdb":
        return Target("duckdb", url)
    if scheme in ("postgres", "postgresql"):
        return Target("postgres", url)
    if url.endswith((".db", ".sqlite", ".sqlite3")):
        return Target("sqlite", "sqlite:///" + url)
    if url.endswith(".duckdb"):
        return Target("duckdb", "duckdb:///" + url)
    raise SystemExit(
        "joinguard: unsupported database URL. Use sqlite:///path.db, duckdb:///path.duckdb "
        "or postgresql://user@host/db"
    )


def _file_path(url: str) -> str:
    # sqlite:///relative/path.db -> relative/path.db ; sqlite:////abs/path.db -> /abs/path.db
    rest = url.split(":", 1)[1]
    if rest.startswith("///"):
        return unquote(rest[3:])
    if rest.startswith("//"):
        return unquote(rest[2:])
    return unquote(rest)


def connect(target: Target, base_dir: str | None = None):
    """Open a read-only connection and return it."""
    if target.kind == "sqlite":
        import sqlite3

        path = _file_path(target.url)
        if base_dir and not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        if not os.path.exists(path):
            raise SystemExit(f"joinguard: database file not found: {path}")
        return sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    if target.kind == "duckdb":
        try:
            import duckdb
        except ImportError:  # pragma: no cover
            raise SystemExit("joinguard: DuckDB support needs `pip install duckdb`")
        path = _file_path(target.url)
        if base_dir and not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        return duckdb.connect(path, read_only=True)
    if target.kind == "postgres":
        try:
            import psycopg
        except ImportError:  # pragma: no cover
            raise SystemExit("joinguard: PostgreSQL support needs `pip install 'psycopg[binary]'`")
        conn = psycopg.connect(target.url, autocommit=False)
        with conn.cursor() as cur:
            cur.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            cur.execute("SET statement_timeout = '60s'")
        return conn
    raise SystemExit(f"joinguard: unsupported database kind {target.kind}")


def redact(url: str) -> str:
    """Hide a password if one is in the URL."""
    try:
        p = urlparse(url)
    except ValueError:
        return url
    if p.password:
        return url.replace(p.password, "****")
    return url
