import os
import sys

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "joinguard", "scripts"))

from joinguard.check import check  # noqa: E402
from joinguard.mapfile import load  # noqa: E402

SHOP = os.path.join(ROOT, "examples", "shop")
CASES = yaml.safe_load(open(os.path.join(SHOP, "cases.yaml"), encoding="utf-8"))
DMAP = load(os.path.join(SHOP, "joinguard.yaml"))


@pytest.mark.parametrize("case", CASES, ids=[f"{i:02d}-{c['question']}" for i, c in enumerate(CASES)])
def test_case(case):
    metrics = (case["metric"],) if case.get("metric") else ()
    rep = check(case["sql"], DMAP, "sqlite", metrics)
    got = sorted({f.code for f in rep.findings})
    assert got == sorted(set(case["expect"])), rep.render()
