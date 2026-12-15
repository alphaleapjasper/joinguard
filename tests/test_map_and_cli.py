import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "joinguard", "scripts")
sys.path.insert(0, SCRIPTS)

from joinguard.cli import main  # noqa: E402
from joinguard.mapfile import load  # noqa: E402

SHOP_BUILDER = os.path.join(ROOT, "examples", "shop", "build_shop.py")


def jg(*args, cwd):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, "jg"), *args], cwd=cwd,
                          capture_output=True, text=True)


@pytest.fixture()
def shop(tmp_path):
    sys.path.insert(0, os.path.dirname(SHOP_BUILDER))
    import build_shop

    build_shop.build(str(tmp_path / "shop.db"))
    return tmp_path


def test_map_reads_foreign_keys_and_values(shop):
    r = jg("map", "--db", "sqlite:///shop.db", cwd=shop)
    assert r.returncode == 0, r.stderr
    m = load(str(shop / "joinguard.yaml"))
    assert set(m.tables) == {"customers", "orders", "order_items", "products", "refunds"}
    pairs = {(x.many, x.one) for x in m.relationships}
    assert ("order_items.order_id", "orders.id") in pairs
    assert m.tables["orders"]["columns"]["status"]["values"] == ["cancelled", "paid", "pending", "refunded"]
    # personal data is never sampled into the map
    assert "values" not in m.tables["customers"]["columns"]["email"]
    assert "values" not in m.tables["customers"]["columns"]["name"]


def test_map_infers_joins_without_foreign_keys(tmp_path):
    db = sqlite3.connect(tmp_path / "x.db")
    db.executescript(
        "CREATE TABLE users (id INTEGER PRIMARY KEY, plan TEXT);"
        "CREATE TABLE companies (id INTEGER PRIMARY KEY);"
        "CREATE TABLE events (id INTEGER PRIMARY KEY, user_id INTEGER, company_id INTEGER, kind TEXT);"
    )
    db.close()
    assert jg("map", "--db", "sqlite:///x.db", cwd=tmp_path).returncode == 0
    m = load(str(tmp_path / "joinguard.yaml"))
    got = {(x.many, x.one, x.source) for x in m.relationships}
    assert ("events.user_id", "users.id", "inferred") in got
    assert ("events.company_id", "companies.id", "inferred") in got


def test_refresh_keeps_human_edits(shop):
    jg("map", "--db", "sqlite:///shop.db", cwd=shop)
    m = load(str(shop / "joinguard.yaml"))
    m.tables["orders"]["description"] = "one row per checkout"
    m.glossary["revenue"] = {"definition": "paid sales", "requires": ["orders.status = 'paid'"]}
    m.save()
    db = sqlite3.connect(shop / "shop.db")
    db.execute("ALTER TABLE orders ADD COLUMN channel TEXT")
    db.execute("CREATE TABLE coupons (id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES orders(id))")
    db.commit()
    db.close()
    r = jg("map", "--refresh", cwd=shop)
    assert r.returncode == 0, r.stderr
    assert "added column orders.channel" in r.stdout and "added table coupons" in r.stdout
    m2 = load(str(shop / "joinguard.yaml"))
    assert m2.tables["orders"]["description"] == "one row per checkout"
    assert m2.glossary["revenue"]["definition"] == "paid sales"


def test_map_refuses_to_overwrite(shop):
    jg("map", "--db", "sqlite:///shop.db", cwd=shop)
    r = jg("map", "--db", "sqlite:///shop.db", cwd=shop)
    assert r.returncode != 0 and "exists" in r.stderr


def test_run_is_read_only_and_needs_clean_check(shop):
    jg("map", "--db", "sqlite:///shop.db", cwd=shop)
    r = jg("run", "--sql", "SELECT status, COUNT(*) AS n FROM orders GROUP BY status ORDER BY status", cwd=shop)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "paid" in r.stdout and "rows" in r.stdout
    r = jg("run", "--sql", "DELETE FROM orders", cwd=shop)
    assert r.returncode == 1 and "read-only" in r.stdout
    assert sqlite3.connect(shop / "shop.db").execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 3000


def test_run_stops_on_warnings_unless_accepted(shop):
    jg("map", "--db", "sqlite:///shop.db", cwd=shop)
    jg("define", "revenue", "--definition", "paid sales", "--measure", "orders.total_cents",
       "--requires", "orders.status = 'paid'", cwd=shop)
    sql = "SELECT SUM(total_cents) FROM orders"
    r = jg("run", "--sql", sql, cwd=shop)
    assert r.returncode == 2 and "not run" in r.stdout
    r = jg("run", "--sql", sql, "--accept", "the user asked for all orders, any status", cwd=shop)
    assert r.returncode == 0


def test_define_rejects_unknown_columns(shop):
    jg("map", "--db", "sqlite:///shop.db", cwd=shop)
    r = jg("define", "revenue", "--definition", "x", "--measure", "orders.amount", cwd=shop)
    assert r.returncode != 0 and "not a column" in r.stderr
    r = jg("define", "revenue", "--definition", "x", "--requires", "orders.state = 'paid'", cwd=shop)
    assert r.returncode != 0


def test_lookup_and_path(shop):
    jg("map", "--db", "sqlite:///shop.db", cwd=shop)
    r = jg("lookup", "units", "sold", "by", "category", cwd=shop)
    assert r.returncode == 0 and "products" in r.stdout
    r = jg("path", "customers", "products", cwd=shop)
    assert r.returncode == 0
    assert "orders.customer_id = customers.id" in r.stdout and "order_items.product_id = products.id" in r.stdout


def test_duckdb(tmp_path):
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect(str(tmp_path / "w.duckdb"))
    con.execute("CREATE TABLE teams (id INTEGER PRIMARY KEY, name VARCHAR)")
    con.execute("CREATE TABLE members (id INTEGER PRIMARY KEY, team_id INTEGER REFERENCES teams(id), "
                "role VARCHAR, salary INTEGER)")
    con.execute("INSERT INTO teams VALUES (1, 'a'), (2, 'b')")
    con.execute("INSERT INTO members SELECT i, 1 + i % 2, CASE WHEN i % 3 = 0 THEN 'lead' ELSE 'ic' END, 100 "
                "FROM range(1, 40) t(i)")
    con.close()
    r = jg("map", "--db", "duckdb:///w.duckdb", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    m = load(str(tmp_path / "joinguard.yaml"))
    assert ("members.team_id", "teams.id") in {(x.many, x.one) for x in m.relationships}
    assert m.tables["members"]["columns"]["role"]["values"] == ["ic", "lead"]
    r = jg("run", "--sql", "SELECT t.name, COUNT(*) AS n FROM members m JOIN teams t ON t.id = m.team_id GROUP BY t.name ORDER BY 1",
           cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "20" in r.stdout and "19" in r.stdout


def test_env_vars_in_url(shop, monkeypatch):
    monkeypatch.setenv("SHOP_DB", "shop.db")
    r = jg("map", "--db", "sqlite:///${SHOP_DB}", cwd=shop)
    assert r.returncode == 0, r.stderr
    assert "${SHOP_DB}" in open(shop / "joinguard.yaml").read()
