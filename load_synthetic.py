"""
load_synthetic.py (Stage 4): load data/synthetic/*.jsonl into MongoDB and validate.

Run load_real.py first, then generate_synthetic.py, then this script.
Idempotent: it deletes only data_source="synthetic" documents of each collection and
re-inserts them, so the real documents are never touched and re-running changes nothing.
"""
import json
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from bson import json_util
from pymongo import MongoClient
from pymongo.errors import BulkWriteError

import config
import schemas as S
from load_real import ensure_collection

SYN = config.BASE / "data" / "synthetic"
VALIDATORS = {
    "categories": S.CATEGORIES, "suppliers": S.SUPPLIERS, "products": S.PRODUCTS,
    "price_events": S.PRICE_EVENTS, "stock_batches": S.STOCK_BATCHES, "sales": S.SALES,
    "weekly_closings": S.WEEKLY_CLOSINGS, "worker_ledgers": S.WORKER_LEDGERS,
    "credit_accounts": S.CREDIT_ACCOUNTS}
LOAD_ORDER = ["categories", "products", "price_events", "stock_batches", "sales",
              "weekly_closings", "worker_ledgers", "credit_accounts"]
REAL_DOCS = {"weekly_closings": 1, "worker_ledgers": 2, "suppliers": 3}   # from load_real.py
BATCH = 2000


def read_jsonl(name):
    with open(SYN / f"{name}.jsonl", encoding="utf-8") as f:
        for line in f:
            yield json_util.loads(line)


def insert(coll, docs):
    try:
        coll.insert_many(docs, ordered=False)
    except BulkWriteError as e:
        err = e.details["writeErrors"][0]
        print(f"\nVALIDATION/INSERT ERROR in {coll.name}: {err['errmsg']}")
        print("document id:", err["op"].get("_id"))
        print(json.dumps(err.get("errInfo"), indent=2, default=str)[:1500])
        sys.exit(1)


def load(db, name):
    coll = db[name]
    removed = coll.delete_many({"data_source": "synthetic"}).deleted_count
    batch, n = [], 0
    for doc in read_jsonl(name):
        batch.append(doc)
        if len(batch) == BATCH:
            insert(coll, batch)
            n, batch = n + len(batch), []
    if batch:
        insert(coll, batch)
        n += len(batch)
    return removed, n


def clean(values):
    return {v for v in values if v is not None}


def orphans(db):
    """Referential checks MongoDB does not enforce. Every set must be empty."""
    product_ids = set(db.products.distinct("_id"))
    category_ids = set(db.categories.distinct("_id"))
    supplier_ids = set(db.suppliers.distinct("_id"))
    credit_ids = set(db.credit_accounts.distinct("_id"))
    return [
        ("sales.lines.product_id -> products", clean(db.sales.distinct("lines.product_id")) - product_ids),
        ("stock_batches.product_id -> products", clean(db.stock_batches.distinct("product_id")) - product_ids),
        ("price_events.product_id -> products", clean(db.price_events.distinct("product_id")) - product_ids),
        ("products.category_code -> categories", clean(db.products.distinct("category_code")) - category_ids),
        ("closings payments.category_code -> categories",
         clean(db.weekly_closings.distinct("payments.category_code")) - category_ids),
        ("closings payments.payee_code -> suppliers",
         clean(db.weekly_closings.distinct("payments.payee_code")) - supplier_ids),
        ("stock_batches.supplier_code -> suppliers",
         clean(db.stock_batches.distinct("supplier_code")) - supplier_ids),
        ("sales.customer_code -> credit_accounts", clean(db.sales.distinct("customer_code")) - credit_ids)]


def validate(db, manifest):
    ok = True
    print(f"\n{'collection':18}{'real':>7}{'synthetic':>11}{'total':>8}   expected (real+synthetic)")
    for name in VALIDATORS:
        by = {r["_id"]: r["n"] for r in db[name].aggregate(
            [{"$group": {"_id": "$data_source", "n": {"$sum": 1}}}])}
        real, syn = by.get("real", 0), by.get("synthetic", 0)
        exp_real, exp_syn = REAL_DOCS.get(name, 0), manifest["counts"].get(name, 0)
        good = real == exp_real and syn == exp_syn
        ok &= good
        print(f"{name:18}{real:>7}{syn:>11}{real + syn:>8}   {exp_real}+{exp_syn}  {'OK' if good else 'MISMATCH'}")

    tz = ZoneInfo("Africa/Cairo")   # anchor week = Tue 2026-12-01 00:00 to Tue 12-08 00:00, Cairo time
    agg = list(db.sales.aggregate([
        {"$match": {"ts": {"$gte": datetime(2026, 12, 1, tzinfo=tz), "$lt": datetime(2026, 12, 8, tzinfo=tz)}}},
        {"$group": {"_id": None, "total": {"$sum": "$total"}, "n": {"$sum": 1}}}]))
    total = round(agg[0]["total"], 2) if agg else 0
    good = total == 47770
    ok &= good
    print(f"\nanchor week receipts: {agg[0]['n'] if agg else 0}, sum = {total}  (calibrated to 47770, "
          f"{'OK' if good else 'MISMATCH'}; see A13: this match is by construction, not a finding)")

    real = db.weekly_closings.find_one({"_id": f"closing:{config.WEEK_START}"})["computed"]
    good = real["balance_diff"] == 0 and real["purchases_gap"] == 29800
    ok &= good
    print(f"real closing: balance_diff={real['balance_diff']}, purchases_gap={real['purchases_gap']}  "
          f"{'OK' if good else 'MISMATCH'}")

    print("\nreferential checks (all must be empty):")
    for label, missing in orphans(db):
        ok &= not missing
        print(f"  {label}: {sorted(missing)[:5] if missing else 'OK'}")
    return ok


def main():
    manifest = json.load(open(SYN / "_manifest.json", encoding="utf-8"))
    db = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=3000)[config.DB_NAME]
    for name, validator in VALIDATORS.items():
        ensure_collection(db, name, validator)
    for name in LOAD_ORDER:
        removed, n = load(db, name)
        print(f"{name:18} removed {removed:>6} old synthetic, inserted {n:>6}")
    if not validate(db, manifest):
        sys.exit("\nSOME CHECKS FAILED - paste this output to your mentor")
    print("\nALL CHECKS PASSED")


if __name__ == "__main__":
    main()
