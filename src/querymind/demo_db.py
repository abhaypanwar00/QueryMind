"""Generate the demo database: a fictional online retailer with two years of history.

The data is synthetic and reproducible (seeded), and deliberately realistic enough to be hard:
seasonality and growth, ambiguous business terms (gross vs net revenue, sign-ups vs buyers),
split payments that double-count under naive joins, missing values and in-flight orders.
"""

from __future__ import annotations

import hashlib
import math
import random
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

DATA_START = date(2024, 10, 1)
DATA_END = date(2026, 9, 30)
HISTORY_START = date(2023, 1, 1)  # earliest customer sign-up

SCHEMA = """
CREATE TABLE customers (
    customer_id         INTEGER PRIMARY KEY,
    first_name          TEXT NOT NULL,
    last_name           TEXT NOT NULL,
    email               TEXT,
    city                TEXT NOT NULL,
    state               TEXT NOT NULL,
    country             TEXT NOT NULL,
    segment             TEXT NOT NULL
                        CHECK (segment IN ('Consumer', 'Small Business', 'Enterprise')),
    signup_date         TEXT NOT NULL,
    acquisition_channel TEXT NOT NULL
);

CREATE TABLE products (
    product_id      INTEGER PRIMARY KEY,
    sku             TEXT NOT NULL UNIQUE,
    product_name    TEXT NOT NULL,
    category        TEXT NOT NULL,
    subcategory     TEXT NOT NULL,
    brand           TEXT NOT NULL,
    list_price      REAL NOT NULL,
    unit_cost       REAL NOT NULL,
    launch_date     TEXT NOT NULL,
    is_discontinued INTEGER NOT NULL DEFAULT 0 CHECK (is_discontinued IN (0, 1))
);

CREATE TABLE campaigns (
    campaign_id   INTEGER PRIMARY KEY,
    campaign_name TEXT NOT NULL,
    channel       TEXT NOT NULL,
    start_date    TEXT NOT NULL,
    end_date      TEXT NOT NULL,
    budget        REAL NOT NULL,
    discount_pct  REAL NOT NULL
);

CREATE TABLE orders (
    order_id       INTEGER PRIMARY KEY,
    customer_id    INTEGER NOT NULL REFERENCES customers (customer_id),
    order_date     TEXT NOT NULL,
    status         TEXT NOT NULL
                   CHECK (status IN ('pending', 'shipped', 'delivered', 'cancelled', 'returned')),
    sales_channel  TEXT NOT NULL CHECK (sales_channel IN ('web', 'mobile_app', 'marketplace')),
    campaign_id    INTEGER REFERENCES campaigns (campaign_id),
    shipping_fee   REAL NOT NULL,
    shipped_date   TEXT,
    delivered_date TEXT
);

CREATE TABLE order_items (
    order_item_id   INTEGER PRIMARY KEY,
    order_id        INTEGER NOT NULL REFERENCES orders (order_id),
    product_id      INTEGER NOT NULL REFERENCES products (product_id),
    quantity        INTEGER NOT NULL CHECK (quantity > 0),
    unit_price      REAL NOT NULL,
    discount_amount REAL NOT NULL DEFAULT 0
);

CREATE TABLE payments (
    payment_id     INTEGER PRIMARY KEY,
    order_id       INTEGER NOT NULL REFERENCES orders (order_id),
    payment_method TEXT NOT NULL,
    amount         REAL NOT NULL,
    payment_date   TEXT NOT NULL,
    payment_status TEXT NOT NULL CHECK (payment_status IN ('captured', 'voided'))
);

CREATE TABLE returns (
    return_id     INTEGER PRIMARY KEY,
    order_item_id INTEGER NOT NULL REFERENCES order_items (order_item_id),
    return_date   TEXT NOT NULL,
    quantity      INTEGER NOT NULL CHECK (quantity > 0),
    reason        TEXT NOT NULL,
    refund_amount REAL NOT NULL
);

CREATE INDEX idx_orders_customer ON orders (customer_id);
CREATE INDEX idx_orders_date ON orders (order_date);
CREATE INDEX idx_items_order ON order_items (order_id);
CREATE INDEX idx_items_product ON order_items (product_id);
CREATE INDEX idx_payments_order ON payments (order_id);
CREATE INDEX idx_returns_item ON returns (order_item_id);
"""

FIRST_NAMES = (
    "Aarav Aditi Alex Amara Ana Arjun Ben Chen Chloe Daniel Diya Elena Emma Ethan Fatima Grace "
    "Hana Ishaan Jack James Kabir Kenji Layla Leo Liam Lucas Maya Mei Mia Noah Nora Olivia Omar "
    "Priya Rahul Riya Rohan Sara Sofia Tara Tom Vikram Wei Yuki Zara Zoe"
).split()
LAST_NAMES = (
    "Agarwal Brown Chen Costa Das Davies Fischer Garcia Gupta Hughes Iyer Jones Kapoor Khan Kim "
    "Kumar Lee Lopez Martin Mehta Meyer Miller Nair Nguyen Patel Reddy Rossi Sato Schmidt Shah "
    "Sharma Singh Smith Suzuki Taylor Thomas Verma Wang Wilson Wright Young"
).split()

# (city, state/region, country, weight)
LOCATIONS = (
    ("New York", "NY", "United States", 9),
    ("Los Angeles", "CA", "United States", 7),
    ("Chicago", "IL", "United States", 5),
    ("Austin", "TX", "United States", 4),
    ("Seattle", "WA", "United States", 4),
    ("Miami", "FL", "United States", 3),
    ("Boston", "MA", "United States", 3),
    ("Denver", "CO", "United States", 2),
    ("Toronto", "ON", "Canada", 4),
    ("Vancouver", "BC", "Canada", 2),
    ("London", "England", "United Kingdom", 6),
    ("Manchester", "England", "United Kingdom", 2),
    ("Edinburgh", "Scotland", "United Kingdom", 1),
    ("Berlin", "Berlin", "Germany", 3),
    ("Munich", "Bavaria", "Germany", 2),
    ("Mumbai", "Maharashtra", "India", 5),
    ("Bengaluru", "Karnataka", "India", 4),
    ("New Delhi", "Delhi", "India", 4),
    ("Sydney", "NSW", "Australia", 3),
    ("Melbourne", "VIC", "Australia", 2),
)

# category -> subcategory -> (nouns, price range)
CATALOG: dict[str, dict[str, tuple[tuple[str, ...], tuple[float, float]]]] = {
    "Electronics": {
        "Audio": (("Wireless Earbuds", "Over-Ear Headphones", "Bluetooth Speaker"), (29, 249)),
        "Computers": (("Laptop", "Mechanical Keyboard", "Wireless Mouse", "Monitor"), (19, 1499)),
        "Smart Home": (("Smart Plug", "Video Doorbell", "Smart Bulb Pack"), (15, 199)),
    },
    "Home & Kitchen": {
        "Cookware": (("Nonstick Skillet", "Cast Iron Pan", "Knife Set"), (19, 179)),
        "Appliances": (("Air Fryer", "Espresso Machine", "Blender"), (49, 599)),
        "Furniture": (("Desk Chair", "Bookshelf", "Standing Desk"), (79, 699)),
    },
    "Apparel": {
        "Men": (("Oxford Shirt", "Chino Pants", "Rain Jacket"), (19, 149)),
        "Women": (("Linen Dress", "Knit Sweater", "Denim Jacket"), (24, 159)),
        "Shoes": (("Running Shoes", "Leather Boots", "Canvas Sneakers"), (39, 189)),
    },
    "Sports & Outdoors": {
        "Fitness": (("Yoga Mat", "Adjustable Dumbbells", "Resistance Bands"), (12, 299)),
        "Camping": (("2-Person Tent", "Sleeping Bag", "Camping Stove"), (25, 349)),
        "Cycling": (("Bike Helmet", "Bike Lights", "Commuter Bike"), (15, 899)),
    },
    "Beauty": {
        "Skincare": (("Vitamin C Serum", "Daily Moisturizer", "Sunscreen SPF 50"), (9, 69)),
        "Haircare": (("Repair Shampoo", "Hair Dryer", "Styling Cream"), (8, 129)),
    },
}
BRANDS = (
    "Northwind Labs",
    "Lumora",
    "Brightwell",
    "Kestrel",
    "Oakhaven",
    "Zephyr",
    "Corvid",
    "Tidewater",
    "Halcyon",
    "Summit & Co",
)
STYLES = ("Pro", "Lite", "Classic", "Max", "Mini", "Plus", "Essential", "Air")

# Share of delivered items returned, by category; apparel is returned most.
RETURN_RATE = {
    "Electronics": 0.06,
    "Home & Kitchen": 0.05,
    "Apparel": 0.14,
    "Sports & Outdoors": 0.05,
    "Beauty": 0.03,
}
RETURN_REASONS = (
    "Wrong size",
    "Damaged in transit",
    "Not as described",
    "Changed mind",
    "Defective",
)
RETURN_REASON_WEIGHTS = (4, 2, 2, 3, 2)
SEASONALITY = {1: 0.8, 2: 0.85, 3: 0.95, 4: 1.0, 5: 1.0, 6: 1.0, 7: 1.15, 8: 1.05, 9: 0.95, 10: 1.0}
SEASONALITY |= {11: 1.5, 12: 1.75}


@dataclass(frozen=True)
class Campaign:
    campaign_id: int
    name: str
    channel: str
    start: date
    end: date
    budget: float
    discount_pct: float


def _campaigns() -> list[Campaign]:
    templates = (  # name, channel, (month, day) start, length in days, budget, discount
        ("Black Friday", "Email", (11, 24), 8, 60000, 0.25),
        ("Holiday Gift Guide", "Social", (12, 5), 18, 45000, 0.15),
        ("New Year Clearance", "Email", (1, 2), 14, 15000, 0.20),
        ("Spring Refresh", "Paid Search", (4, 1), 21, 20000, 0.10),
        ("Summer Sale", "Social", (7, 8), 14, 35000, 0.20),
        ("Back to School", "Paid Search", (8, 10), 21, 25000, 0.10),
        ("Affiliate Week", "Affiliate", (10, 6), 7, 10000, 0.05),
    )
    campaigns: list[Campaign] = []
    for year in (2024, 2025, 2026):
        for name, channel, (month, day), length, budget, discount in templates:
            start = date(year, month, day)
            if start < DATA_START or start > DATA_END:
                continue
            campaigns.append(
                Campaign(
                    len(campaigns) + 1,
                    f"{name} {year}",
                    channel,
                    start,
                    start + timedelta(days=length - 1),
                    float(budget),
                    discount,
                )
            )
    return campaigns


def _poisson(rng: random.Random, lam: float) -> int:
    """Knuth's Poisson sampler; fine for the small rates used here."""
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def _demand_weight(day: date) -> float:
    """Relative order demand on `day`: seasonality, a Black Friday spike and steady growth."""
    weight = SEASONALITY[day.month]
    if day.month == 11 and day.day >= 24:
        weight *= 2.0
    months_in = (day.year - DATA_START.year) * 12 + day.month - DATA_START.month
    return weight * (1.02**months_in)


def _random_date(rng: random.Random, start: date, end: date) -> date:
    return start + timedelta(days=rng.randrange((end - start).days + 1))


def build_demo_db(path: Path, seed: int = 42, scale: float = 1.0) -> dict[str, int]:
    """Create the demo database at `path` (replacing it) and return row counts per table.

    `scale` multiplies the number of customers and products; 1.0 gives roughly 4,000
    customers and 15,000 orders.
    """
    rng = random.Random(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.unlink(missing_ok=True)

    conn = sqlite3.connect(tmp_path)
    try:
        conn.executescript(SCHEMA)
        _populate(conn, rng, scale)
        conn.commit()
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "customers",
                "products",
                "campaigns",
                "orders",
                "order_items",
                "payments",
                "returns",
            )
        }
    finally:
        conn.close()
    tmp_path.replace(path)
    return counts


def _populate(conn: sqlite3.Connection, rng: random.Random, scale: float) -> None:
    # --- products --------------------------------------------------------------------------
    products: list[tuple] = []
    popularity: list[float] = []
    n_products = max(20, round(150 * scale))
    subcats = [(cat, sub, spec) for cat, subs in CATALOG.items() for sub, spec in subs.items()]
    for product_id in range(1, n_products + 1):
        category, subcategory, (nouns, (low, high)) = subcats[(product_id - 1) % len(subcats)]
        brand, noun, style = rng.choice(BRANDS), rng.choice(nouns), rng.choice(STYLES)
        price = round(math.exp(rng.uniform(math.log(low), math.log(high))), 0) - 0.01
        cost = round(price * rng.uniform(0.35, 0.65), 2)
        launch = (
            _random_date(rng, date(2022, 1, 1), DATA_START)
            if rng.random() < 0.8
            else _random_date(rng, DATA_START, DATA_END - timedelta(days=60))
        )
        sku = f"{category[:3].upper()}-{subcategory[:3].upper()}-{product_id:04d}"
        discontinued = int(rng.random() < 0.08)
        products.append(
            (
                product_id,
                sku,
                f"{brand} {noun} {style}",
                category,
                subcategory,
                brand,
                price,
                cost,
                launch.isoformat(),
                discontinued,
            )
        )
        popularity.append(min(rng.paretovariate(1.3), 25.0))
    conn.executemany("INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?,?)", products)

    # --- campaigns -------------------------------------------------------------------------
    campaigns = _campaigns()
    conn.executemany(
        "INSERT INTO campaigns VALUES (?,?,?,?,?,?,?)",
        [
            (
                c.campaign_id,
                c.name,
                c.channel,
                c.start.isoformat(),
                c.end.isoformat(),
                c.budget,
                c.discount_pct,
            )
            for c in campaigns
        ],
    )

    # --- customers -------------------------------------------------------------------------
    n_customers = max(50, round(4000 * scale))
    location_weights = [loc[3] for loc in LOCATIONS]
    span = (DATA_END - HISTORY_START).days
    customers: list[tuple] = []
    for customer_id in range(1, n_customers + 1):
        first, last = rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)
        city, state, country, _ = rng.choices(LOCATIONS, location_weights)[0]
        signup = HISTORY_START + timedelta(days=int(span * rng.random() ** 0.75))
        email = None if rng.random() < 0.03 else f"{first}.{last}{customer_id}@example.com".lower()
        customers.append(
            (
                customer_id,
                first,
                last,
                email,
                city,
                state,
                country,
                rng.choices(("Consumer", "Small Business", "Enterprise"), (80, 15, 5))[0],
                signup.isoformat(),
                rng.choices(
                    ("Organic Search", "Paid Search", "Social", "Referral", "Email"),
                    (30, 25, 20, 15, 10),
                )[0],
            )
        )
    conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?,?)", customers)

    # --- orders, items, payments, returns ---------------------------------------------------
    max_weight = max(_demand_weight(d) for d in (DATA_END, date(2025, 11, 30)))
    order_rows: list[tuple] = []
    for customer in customers:
        signup = date.fromisoformat(customer[8])
        active_from = max(signup, DATA_START)
        months_active = ((DATA_END - active_from).days + 1) / 30.4
        rate = rng.lognormvariate(-1.5, 0.9)  # orders per month; heavy-tailed loyalty
        for _ in range(_poisson(rng, rate * months_active)):
            while True:
                day = _random_date(rng, active_from, DATA_END)
                if rng.random() < _demand_weight(day) / max_weight:
                    break
            order_rows.append((day, customer[0]))
    order_rows.sort()

    orders, items, payments, returns = [], [], [], []
    item_id = payment_id = return_id = 0
    for order_id, (day, customer_id) in enumerate(order_rows, start=1):
        active = [c for c in campaigns if c.start <= day <= c.end]
        campaign = active[0] if active and rng.random() < 0.45 else None

        subtotal = discount_total = 0.0
        order_items: list[tuple[int, str, int, float]] = []  # (id, category, qty, net)
        for _ in range(rng.choices((1, 2, 3, 4), (55, 28, 12, 5))[0]):
            while True:
                product = rng.choices(products, popularity)[0]
                if date.fromisoformat(product[8]) <= day:
                    break
            quantity = rng.choices((1, 2, 3), (80, 15, 5))[0]
            gross = product[6] * quantity
            discount = round(gross * campaign.discount_pct, 2) if campaign else 0.0
            item_id += 1
            items.append((item_id, order_id, product[0], quantity, product[6], discount))
            order_items.append((item_id, product[3], quantity, round(gross - discount, 2)))
            subtotal += gross
            discount_total += discount

        shipping_fee = 0.0 if subtotal >= 50 else rng.choice((4.99, 7.99))
        shipped = day + timedelta(days=rng.randint(0, 3))
        delivered = shipped + timedelta(days=rng.randint(2, 7))
        if rng.random() < 0.04:
            status, shipped_s, delivered_s = "cancelled", None, None
        elif shipped > DATA_END:
            status, shipped_s, delivered_s = "pending", None, None
        elif delivered > DATA_END:
            status, shipped_s, delivered_s = "shipped", shipped.isoformat(), None
        else:
            status, shipped_s, delivered_s = "delivered", shipped.isoformat(), delivered.isoformat()

        total = round(subtotal - discount_total + shipping_fee, 2)
        payment_status = "voided" if status == "cancelled" else "captured"
        method = rng.choices(
            ("credit_card", "debit_card", "paypal", "bank_transfer"), (50, 25, 20, 5)
        )[0]
        if total > 40 and rng.random() < 0.05:  # split tender: gift card + another method
            gift = round(min(total - 5, rng.choice((25.0, 50.0, 100.0))), 2)
            payment_id += 1
            payments.append(
                (payment_id, order_id, "gift_card", gift, day.isoformat(), payment_status)
            )
            total = round(total - gift, 2)
        payment_id += 1
        payments.append((payment_id, order_id, method, total, day.isoformat(), payment_status))

        returned_items = 0
        if status == "delivered":
            for line_id, category, quantity, net in order_items:
                if rng.random() < RETURN_RATE[category]:
                    return_day = delivered + timedelta(days=rng.randint(3, 30))
                    if return_day > DATA_END:
                        continue
                    qty = quantity if quantity == 1 or rng.random() < 0.7 else 1
                    return_id += 1
                    returns.append(
                        (
                            return_id,
                            line_id,
                            return_day.isoformat(),
                            qty,
                            rng.choices(RETURN_REASONS, RETURN_REASON_WEIGHTS)[0],
                            round(net * qty / quantity, 2),
                        )
                    )
                    returned_items += qty == quantity
            if returned_items == len(order_items):
                status = "returned"

        orders.append(
            (
                order_id,
                customer_id,
                day.isoformat(),
                status,
                rng.choices(("web", "mobile_app", "marketplace"), (50, 35, 15))[0],
                campaign.campaign_id if campaign else None,
                shipping_fee,
                shipped_s,
                delivered_s,
            )
        )

    conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?)", orders)
    conn.executemany("INSERT INTO order_items VALUES (?,?,?,?,?,?)", items)
    conn.executemany("INSERT INTO payments VALUES (?,?,?,?,?,?)", payments)
    conn.executemany("INSERT INTO returns VALUES (?,?,?,?,?,?)", returns)


# Fingerprints (SHA-256) of every earlier version of the packaged retail.docs.toml. A copy that
# still matches one was never edited, so it can be replaced by the current version. When the
# packaged notes change, add the fingerprint of the version being replaced here.
PREVIOUS_DOCS_SHA256 = frozenset(
    {
        "c7806227f966b1f434ee426364b1e46fe7527ea9b6346df04e457e34f5af4731",
        "0bc65b46988d40421bec01e5f844e95ee2a63b7f0ee59664247ad07c48a47965",
        "3e494d9ad3cab99aec5ef46930473cc7553533045f85ce845eef4a58b8f7e351",
        "72b1a68ea9b5f2e78344d8c20a9333606171a93d7b00386b412d37a5115489c5",
    }
)


def _packaged_docs() -> str:
    from importlib import resources

    return resources.files("querymind.data").joinpath("retail.docs.toml").read_text()


def refresh_demo_docs(db_path: Path, known: frozenset[str] = PREVIOUS_DOCS_SHA256) -> bool:
    """Bring the demo database's notes up to date, unless someone edited them.

    Notes written by an earlier version of QueryMind (their fingerprint is in `known`) are replaced
    by the current ones, and missing notes are written. Notes that match no shipped version were
    edited by hand and are left alone. Returns True when the notes were written.
    """
    from querymind.docs import docs_path_for

    target = docs_path_for(db_path)
    current = _packaged_docs()
    if target.is_file():
        text = target.read_text()
        if text == current or hashlib.sha256(text.encode()).hexdigest() not in known:
            return False
    target.write_text(current)
    return True


def write_demo_docs(db_path: Path) -> Path:
    """Write the demo database's schema docs and glossary next to it (`retail.docs.toml`)."""
    from querymind.docs import docs_path_for

    target = docs_path_for(db_path)
    target.write_text(_packaged_docs())
    return target
