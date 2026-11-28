"""Generate realistic demo data for an Ethiopian retail company.

Outputs (in backend/sample_data/):
  - sales.csv      ~18 months of orders across 7 branches
  - products.xlsx  product catalog (tests the Excel upload path)

Built-in stories the AI should later be able to discover:
  - steady growth (~1.5% per month)
  - holiday spikes: Enkutatash (Sep 11), Meskel (Sep 27), Genna (Jan 7), Fasika (Apr)
  - October 2026 drop: Hawassa branch -45% and Electronics -30% everywhere

Run:  docker compose exec backend python scripts/generate_sample_data.py
"""

import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

SEED = 42
START = date(2025, 6, 1)
END = date(2026, 11, 27)
OUT_DIR = Path(__file__).resolve().parent.parent / "sample_data"

BRANCHES = [  # (branch, city, region, relative size)
    ("Bole", "Addis Ababa", "Addis Ababa", 1.6),
    ("Piassa", "Addis Ababa", "Addis Ababa", 1.2),
    ("Hawassa", "Hawassa", "Sidama", 1.0),
    ("Bahir Dar", "Bahir Dar", "Amhara", 0.9),
    ("Adama", "Adama", "Oromia", 1.0),
    ("Dire Dawa", "Dire Dawa", "Dire Dawa", 0.8),
    ("Mekelle", "Mekelle", "Tigray", 0.7),
]

PRODUCTS = [  # (product, category, unit price ETB, supplier)
    ("Teff Flour 25kg", "Groceries", 3200, "Ada'a Agro"),
    ("Cooking Oil 5L", "Groceries", 1450, "Phibela Industries"),
    ("Sugar 1kg", "Groceries", 120, "Wonji Sugar"),
    ("Pasta 500g", "Groceries", 85, "Kaliti Foods"),
    ("Rice 5kg", "Groceries", 520, "Kaliti Foods"),
    ("Coffee Beans 1kg", "Beverages", 850, "Yirgacheffe Co-op"),
    ("Black Tea 250g", "Beverages", 160, "Wush Wush Tea"),
    ("Bottled Water 2L (6 pack)", "Beverages", 180, "Highland Water"),
    ("Soft Drink 1L (12 pack)", "Beverages", 540, "East Africa Bottling"),
    ("Smartphone A15", "Electronics", 18500, "TechLink Imports"),
    ("Wireless Headphones", "Electronics", 2200, "TechLink Imports"),
    ("Power Bank 20000mAh", "Electronics", 1800, "Volt Ethiopia"),
    ("LED Bulb 4 pack", "Electronics", 450, "Volt Ethiopia"),
    ("Laundry Detergent 3kg", "Household", 380, "Abyssinia Chemicals"),
    ("Bar Soap (6 pack)", "Household", 210, "Abyssinia Chemicals"),
    ("Dish Soap 1L", "Household", 140, "Abyssinia Chemicals"),
    ("Toothpaste 150ml", "Personal Care", 95, "Smile Products"),
    ("Body Lotion 400ml", "Personal Care", 320, "Smile Products"),
    ("Shampoo 400ml", "Personal Care", 280, "Smile Products"),
    ("Baby Diapers (40)", "Personal Care", 1150, "Little Steps"),
]

PAYMENT_METHODS = [("Cash", 0.40), ("Telebirr", 0.30), ("CBE Birr", 0.15), ("Card", 0.15)]
SALES_REPS = ["Abebe", "Hana", "Kebede", "Selam", "Dawit", "Meron", "Yonas", "Liya", "Samuel", "Tigist"]
HOLIDAYS = {(9, 11): 2.2, (9, 27): 1.8, (1, 7): 2.0, (4, 20): 1.7}  # (month, day): multiplier


def demand_multiplier(day: date, branch: str, category: str) -> float:
    months_since_start = (day.year - START.year) * 12 + (day.month - START.month)
    m = 1.015 ** months_since_start  # growth
    for (hm, hd), boost in HOLIDAYS.items():
        delta = abs((day - date(day.year, hm, hd)).days)
        if delta <= 5:  # holiday shopping week
            m *= 1 + (boost - 1) * (1 - delta / 6)
    if day.weekday() == 5:  # Saturdays are busier
        m *= 1.25
    if day.year == 2026 and day.month == 10:  # the October 2026 drop
        if branch == "Hawassa":
            m *= 0.55
        if category == "Electronics":
            m *= 0.70
    return m


def main() -> None:
    rng = random.Random(SEED)
    pay_names, pay_weights = zip(*PAYMENT_METHODS)
    rows = []
    order_no = 100000
    day = START
    while day <= END:
        for branch, city, region, size in BRANCHES:
            for _ in range(int(6 * size) + rng.randint(-2, 2)):
                product, category, price, _ = rng.choice(PRODUCTS)
                if rng.random() > min(1.0, demand_multiplier(day, branch, category) / 2.5):
                    continue  # demand-weighted sampling
                order_no += 1
                qty = rng.choices([1, 2, 3, 4, 5, 10], weights=[45, 25, 12, 8, 6, 4])[0]
                if category == "Electronics":
                    qty = min(qty, 2)
                price_now = round(price * (1.02 ** ((day - START).days / 30)))  # inflation
                discount = rng.choices([0, 5, 10, 15], weights=[70, 15, 10, 5])[0]
                rows.append({
                    "Order ID": f"ORD-{order_no}",
                    "Order Date": day.isoformat(),
                    "Branch": branch,
                    "City": city,
                    "Region": region,
                    "Product": product,
                    "Category": category,
                    "Quantity": qty,
                    "Unit Price (ETB)": price_now,
                    "Discount (%)": discount,
                    "Total (ETB)": round(qty * price_now * (1 - discount / 100), 2),
                    "Payment Method": rng.choices(pay_names, weights=pay_weights)[0],
                    "Sales Rep": rng.choice(SALES_REPS),
                })
        day += timedelta(days=1)

    OUT_DIR.mkdir(exist_ok=True)
    sales = pd.DataFrame(rows)
    sales.to_csv(OUT_DIR / "sales.csv", index=False)

    catalog = pd.DataFrame(
        [
            {
                "Product": p,
                "Category": c,
                "List Price (ETB)": f"{price:,}",  # formatted text on purpose: tests parsing
                "Supplier": s,
                "Launched On": (START - timedelta(days=rng.randint(30, 900))).isoformat(),
            }
            for p, c, price, s in PRODUCTS
        ]
    )
    catalog.to_excel(OUT_DIR / "products.xlsx", index=False)

    print(f"sales.csv: {len(sales):,} rows, total revenue ETB {sales['Total (ETB)'].sum():,.0f}")
    print(f"products.xlsx: {len(catalog)} products")


if __name__ == "__main__":
    main()
