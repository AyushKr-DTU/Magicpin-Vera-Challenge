"""Build the required 30-line submission.jsonl from the canonical expanded dataset."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from bot import JsonObject, compose

ROOT = Path(__file__).parent
DATASET = ROOT / "dataset" / "expanded"


def load_by_id(folder: str, key: str) -> dict[str, JsonObject]:
    records: dict[str, JsonObject] = {}
    for path in (DATASET / folder).glob("*.json"):
        data: JsonObject = json.loads(path.read_text(encoding="utf-8"))
        record_id = data.get(key)
        if not isinstance(record_id, str):
            raise ValueError(f"{path} has no string {key!r} identifier")
        records[record_id] = data
    return records


def main() -> None:
    if not (DATASET / "test_pairs.json").exists():
        print("Expanded dataset missing. Run: python dataset/generate_dataset.py --seed-dir dataset --out dataset/expanded", file=sys.stderr)
        raise SystemExit(1)
    categories = load_by_id("categories", "slug")
    merchants = load_by_id("merchants", "merchant_id")
    customers = load_by_id("customers", "customer_id")
    triggers = load_by_id("triggers", "id")
    pairs = json.loads((DATASET / "test_pairs.json").read_text(encoding="utf-8"))["pairs"]
    output = ROOT / "submission.jsonl"
    with output.open("w", encoding="utf-8") as stream:
        for pair in pairs:
            merchant, trigger = merchants[pair["merchant_id"]], triggers[pair["trigger_id"]]
            customer = customers.get(pair.get("customer_id"))
            result = compose(categories[merchant["category_slug"]], merchant, trigger, customer)
            stream.write(json.dumps({"test_id": pair["test_id"], **result}, ensure_ascii=False) + "\n")
    print(f"Wrote {len(pairs)} lines to {output}")


if __name__ == "__main__":
    main()
