"""Monday routine: open each Swappie / Back Market page in your browser and type in the lowest
price of a refurbished phone with warranty (lowest grade, cheapest colour).

This script makes no HTTP request itself (CLAUDE.md hard rule 2).
"""
import csv
import shutil
import webbrowser
from datetime import date
from pathlib import Path

from evaluate import load_config, max_buy

REF_PATH = Path(__file__).parent / "ref_prices.csv"


def ask_price():
    """Return the typed price, or None when Enter was pressed."""
    while True:
        raw = input("Lowest price now (Enter = unchanged): ").replace(" ", "").replace(",", ".")
        if not raw:
            return None
        try:
            price = float(raw)
        except ValueError:
            price = 0
        if price > 0:
            return price
        print("Type a number, for example 869 or 869,90")


def print_limits(rows, cfg):
    print("\nFacebook saved-search limits:")
    for row in rows:
        if not row["ref_eur"]:
            continue
        limit = max_buy(float(row["ref_eur"]), cfg) * (1 + cfg["negotiate_band"])
        print(f"{row['display_name'].removeprefix('Apple ')}: {round(limit)} €")


def update(path=REF_PATH):
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        columns = reader.fieldnames
        rows = list(reader)

    for row in rows:
        webbrowser.open(row["ref_url"])
        old = float(row["ref_eur"]) if row["ref_eur"] else None
        current = f"{row['ref_eur']} €" if old else "none yet (new model)"
        print(f"\n{row['display_name']} - current price: {current}")
        price = ask_price()
        if price is None and old is None:
            print("Left without a price: no alerts for this model until you type one.")
            continue
        if price is not None:
            row["ref_eur"] = f"{price:.2f}".removesuffix(".00")
        row["checked_on"] = date.today().isoformat()
        new = float(row["ref_eur"])
        if old:
            print(f"Old {old:.2f} € -> new {new:.2f} € ({(new - old) / old * 100:+.1f}%)")
        else:
            print(f"New price {new:.2f} €")

    shutil.copyfile(path, path.with_suffix(".bak.csv"))
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nSaved {path.name}")
    print_limits(rows, load_config())


if __name__ == "__main__":
    update()
