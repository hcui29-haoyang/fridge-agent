"""Write data/foodkeeper_products.csv: every USDA FoodKeeper food with its ID, default
place and storage times, so a teammate can label receipts in a spreadsheet (search the
food's name, copy its usda_id). Free and offline.

    .venv\\Scripts\\python.exe scripts\\export_products.py
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from food import expiry, foodkeeper  # noqa: E402

TIMES = ("pantry", "fridge", "freezer", "pantry_opened", "fridge_opened")


def main() -> int:
    out = ROOT / "data" / "foodkeeper_products.csv"
    products = sorted(foodkeeper.load_products(), key=lambda product: product["label"].lower())
    with out.open("w", newline="", encoding="utf-8-sig") as file:    # -sig: Excel reads accents
        writer = csv.writer(file)
        writer.writerow(["usda_id", "food", "category", "default_place", "pantry", "fridge",
                         "freezer", "pantry_after_opening", "fridge_after_opening"])
        for product in products:
            category = " / ".join(part for part in (product["category"], product["subcategory"])
                                  if part)
            writer.writerow([product["id"], product["label"], category,
                             expiry.default_place(product) or "",
                             *(expiry.range_text(product[key]) if product.get(key) else ""
                               for key in TIMES)])
    print(f"Wrote {len(products)} foods to {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
