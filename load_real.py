from datetime import datetime
from openpyxl import load_workbook
from pymongo import MongoClient
import config
from schemas import WEEKLY_CLOSINGS, WORKER_LEDGERS

TOTAL_KEYS = {"Purchases": "purchases", "Previous balance": "previous_balance",
              "Remaining balance": "remaining_balance", "Current balance": "current_balance",
              "Sales": "sales", "Deducted from sales": "deducted",
              "Remaining sales": "remaining_sales"}
CHANNEL_KEYS = {"Cash": "cash", "Cashy (e-wallet)": "cashy",
                "Fawry (e-wallet)": "fawry", "Momken (e-wallet)": "momken"}
PAYEE_TYPE = {"supplier_brand": "brand", "category_purchase": "category",
              "supplier_rep": "rep"}
# (category, how we know it). "written" = the page's own label names it;
# "assumed" = my decision; unlisted lines (the reps) are "unknown".
CATEGORY_MAP = {"Mogamadat (Frozens)": ("frozen_foods", "written"),
                "Ice cream": ("ice_cream", "written"),
                "Imported goods": ("imported_goods", "written"),
                "Cigarettes": ("cigarettes", "written"),
                "Domty Banih": ("dairy_cheese", "assumed")}
LEDGER_CATEGORIES = ["cash_loan", "cigarettes", "phone_credit", "cleaning_supplies", "unclear"]


def num(v):
    x = float(v)
    return int(x) if x.is_integer() else x


def read_rows(ws):
    rows = ws.iter_rows(values_only=True)
    header = [str(h).strip() for h in next(rows)]
    out = []
    for i, r in enumerate(rows, start=2):
        if all(v is None for v in r):
            continue
        d = dict(zip(header, r))
        d["_row"] = i
        out.append(d)
    return out


def day(s):
    return datetime.strptime(s, "%Y-%m-%d")


def build_closing(rows):
    written, channels, payments = {}, {}, []
    for r in rows:
        sec, item, amt = r["Section"], r["Item"], num(r["Amount_EGP"])
        if sec == "Totals":
            written[TOTAL_KEYS[item]] = amt
        elif sec == "Cash_Position":
            channels[CHANNEL_KEYS[item]] = amt
        elif sec == "Purchases_List":
            ptype = PAYEE_TYPE[r["Item_Type"]]
            cat, src = CATEGORY_MAP.get(item, (None, "unknown"))
            payments.append({
                "payee_label": item, "payee_type": ptype,
                "payee_code": item.split(" ")[0] if ptype == "rep" else None,
                "category_code": cat, "category_source": src, "amount": amt,
                "note": r.get("Note"), "source_row": r["_row"]})
    pay_sum = sum(p["amount"] for p in payments)
    cig = sum(p["amount"] for p in payments if p["category_code"] == "cigarettes")
    computed = {
        "channels_sum": sum(channels.values()),
        "channels_diff": sum(channels.values()) - written["current_balance"],
        "balance_diff": written["remaining_balance"] + written["current_balance"] - written["sales"],
        "deducted_diff": written["sales"] - written["deducted"] - written["remaining_sales"],
        "payments_sum": pay_sum,
        "purchases_gap": pay_sum - written["purchases"],
        "cigarettes_share_pct": round(100 * cig / pay_sum, 2)}
    return {"_id": f"closing:{config.WEEK_START}",
            "week_start": day(config.WEEK_START), "week_end": day(config.WEEK_END),
            "period_status": "assumed", "written": written, "channels": channels,
            "payments": payments, "computed": computed, "data_source": "real",
            "assumption_refs": ["A01", "A02", "A03"], "schema_version": 1}


def build_ledgers(rows):
    by_worker = {}
    for r in rows:
        raw = r["Category"]
        cat = "unclear" if raw.startswith("unclear_item") else raw
        if cat not in LEDGER_CATEGORIES:
            raise ValueError(f"Unknown worker category: {raw}")
        d = r["Start_Date"]
        if not isinstance(d, datetime):
            d = day(str(d)[:10])
        by_worker.setdefault(r["Worker_Code"], []).append({
            "date": d, "category": cat,
            "unclear_group": raw if cat == "unclear" else None,
            "amount": num(r["Amount_EGP"]),
            "item_clear": str(r["Item_Clear"]).strip().upper() == "TRUE",
            "original_text": r["Original_Text"], "source_row": r["_row"]})
    docs = []
    for code, entries in sorted(by_worker.items()):
        totals = {c: sum(e["amount"] for e in entries if e["category"] == c)
                  for c in LEDGER_CATEGORIES}
        totals["total"] = sum(e["amount"] for e in entries)
        docs.append({"_id": f"ledger:{code}:{config.WEEK_START}",
                     "week_start": day(config.WEEK_START),
                     "worker": {"code": code, "display_name": config.WORKERS[code]},
                     "entries": entries, "totals": totals, "data_source": "real",
                     "assumption_refs": ["A01", "A15"], "schema_version": 1})
    return docs


def build_suppliers():
    return [{"_id": c, "type": "rep", "display_name": n, "data_source": "real",
             "note": "code is on the real page; goods supplied unknown",
             "schema_version": 1} for c, n in config.REPS.items()]


def ensure_collection(db, name, validator):
    opts = dict(validator=validator, validationLevel="strict", validationAction="error")
    if name in db.list_collection_names():
        db.command("collMod", name, **opts)
    else:
        db.create_collection(name, **opts)


def upsert(coll, docs):
    for d in docs:
        coll.replace_one({"_id": d["_id"]}, d, upsert=True)


def main():
    wb = load_workbook(config.XLSX_PATH, data_only=True)
    closing_rows = read_rows(wb["Page1_Closing"])
    expense_rows = read_rows(wb["Worker_Expenses"])
    assert len(closing_rows) == 20 and len(expense_rows) == 17, \
        f"Unexpected row counts: {len(closing_rows)} / {len(expense_rows)}"

    db = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=3000)[config.DB_NAME]
    ensure_collection(db, "weekly_closings", WEEKLY_CLOSINGS)
    ensure_collection(db, "worker_ledgers", WORKER_LEDGERS)
    upsert(db.weekly_closings, [build_closing(closing_rows)])
    upsert(db.worker_ledgers, build_ledgers(expense_rows))
    upsert(db.suppliers, build_suppliers())

    for name in ["weekly_closings", "worker_ledgers", "suppliers"]:
        print(f"{name}: {db[name].count_documents({})} documents")
    print("closing computed:", db.weekly_closings.find_one()["computed"])
    for l in db.worker_ledgers.find().sort("_id", 1):
        print(l["worker"]["code"], "entries:", len(l["entries"]), "totals:", l["totals"])


if __name__ == "__main__":
    main()