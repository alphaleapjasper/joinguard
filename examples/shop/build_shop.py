"""Build shop.db, a small fake store with the traps that trip up SQL agents.

Traps on purpose:
- orders has one row per checkout, order_items many rows per order (join fan-out)
- some customers are internal test accounts (customers.is_test = 1)
- orders.status is lowercase: paid, pending, cancelled, refunded
- money is stored in cents

Run: python3 build_shop.py   (writes shop.db next to this file; same data every time)
"""

import os
import random
import sqlite3
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "shop.db")

CATEGORIES = {
    "Coffee": ["Single origin beans", "House blend", "Decaf blend", "Cold brew pack", "Espresso roast", "Sampler box"],
    "Brewing": ["Pour-over kit", "French press", "Burr grinder", "Gooseneck kettle", "Scale", "Paper filters"],
    "Mugs": ["Stoneware mug", "Travel tumbler", "Glass cup set", "Espresso cups", "Enamel mug", "Latte bowl"],
    "Tea": ["Green tea tin", "Earl grey tin", "Chai blend", "Herbal sampler", "Matcha set", "Oolong tin"],
    "Gifts": ["Gift card", "Tasting class", "Subscription box", "Tote bag", "Recipe book", "Barista apron"],
}
COUNTRIES = ["SG", "MY", "US", "GB", "AU", "JP", "DE", "ID"]


def build(path: str = PATH, seed: int = 7) -> str:
    rnd = random.Random(seed)
    if os.path.exists(path):
        os.remove(path)
    db = sqlite3.connect(path)
    db.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            country TEXT NOT NULL,
            is_test INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE products (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            price_cents INTEGER NOT NULL
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            created_at TEXT NOT NULL,
            status TEXT NOT NULL,
            total_cents INTEGER NOT NULL
        );
        CREATE TABLE order_items (
            id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES orders(id),
            product_id INTEGER NOT NULL REFERENCES products(id),
            quantity INTEGER NOT NULL,
            unit_price_cents INTEGER NOT NULL
        );
        CREATE TABLE refunds (
            id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES orders(id),
            amount_cents INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    start = datetime(2026, 1, 1)
    customers = []
    for cid in range(1, 401):
        is_test = 1 if cid % 20 == 0 else 0
        country = "SG" if is_test else rnd.choice(COUNTRIES)
        created = start + timedelta(days=rnd.randint(0, 300))
        name = f"Test account {cid}" if is_test else f"Customer {cid}"
        email = f"qa+{cid}@example.com" if is_test else f"customer{cid}@example.com"
        customers.append((cid, name, email, country, is_test, created.strftime("%Y-%m-%d %H:%M:%S")))
    db.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?)", customers)

    products, pid = [], 0
    for cat, names in CATEGORIES.items():
        for n in names:
            pid += 1
            products.append((pid, n, cat, rnd.choice([900, 1200, 1500, 1800, 2400, 3200, 4500, 6900, 12900])))
    db.executemany("INSERT INTO products VALUES (?,?,?,?)", products)

    oid = iid = rid = 0
    o_start = datetime(2026, 9, 1)
    for _ in range(3000):
        oid += 1
        c = rnd.choice(customers)
        # test accounts place many large orders, like a QA script would
        if c[4] == 0 and rnd.random() < 0.04:
            c = rnd.choice([x for x in customers if x[4] == 1])
        created = o_start + timedelta(minutes=rnd.randint(0, 60 * 24 * 105))
        status = rnd.choices(["paid", "pending", "cancelled", "refunded"], [80, 6, 9, 5])[0]
        lines = []
        for _ in range(rnd.choice([1, 1, 2, 2, 3, 4, 5])):
            p = rnd.choice(products)
            qty = rnd.choice([1, 1, 1, 2, 3]) * (3 if c[4] else 1)
            lines.append((p[0], qty, p[3]))
        total = sum(q * u for _, q, u in lines)
        db.execute("INSERT INTO orders VALUES (?,?,?,?,?)",
                   (oid, c[0], created.strftime("%Y-%m-%d %H:%M:%S"), status, total))
        for p, q, u in lines:
            iid += 1
            db.execute("INSERT INTO order_items VALUES (?,?,?,?,?)", (iid, oid, p, q, u))
        if status == "refunded" or (status == "paid" and rnd.random() < 0.04):
            rid += 1
            amount = total if status == "refunded" else int(total * rnd.choice([0.2, 0.5]))
            db.execute("INSERT INTO refunds VALUES (?,?,?,?)",
                       (rid, oid, amount, (created + timedelta(days=rnd.randint(1, 20))).strftime("%Y-%m-%d %H:%M:%S")))
    db.commit()
    db.close()
    return path


if __name__ == "__main__":
    print("wrote", build())
