"""Keep the README and demo honest: the example queries must behave as described."""
import os
import sqlite3

from joinguard import check as jgcheck
from joinguard import mapfile

SHOP = os.path.join(os.path.dirname(__file__), "..", "examples", "shop")


def _read(name):
    with open(os.path.join(SHOP, name)) as f:
        return f.read()


def test_naive_query_is_flagged():
    dmap = mapfile.load(os.path.join(SHOP, "joinguard.yaml"))
    report = jgcheck.check(_read("naive.sql"), dmap, "sqlite")
    codes = sorted(f.code for f in report.findings)
    assert codes == sorted(["unknown-value", "fan-out", "different-filter", "missing-filter",
                            "different-filter", "missing-filter"])


def test_fixed_query_passes_and_gives_the_readme_number():
    dmap = mapfile.load(os.path.join(SHOP, "joinguard.yaml"))
    sql = _read("fixed.sql")
    assert jgcheck.check(sql, dmap, "sqlite").findings == []
    con = sqlite3.connect(os.path.join(SHOP, "shop.db"))
    revenue, items = con.execute(sql).fetchone()
    assert (revenue, items) == (81712.0, 2542)
    naive_typo_fixed = _read("naive.sql").replace("'Paid'", "'paid'")
    assert con.execute(naive_typo_fixed).fetchone() == (343885.0, 3190)
