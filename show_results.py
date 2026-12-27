"""show_results.py (Stage 5): print the headline answer of each pipeline as a sanity check."""
from pymongo import MongoClient

import config
import pipelines as P


def fmt(d, keys):
    return "  ".join(f"{k}={round(d[k], 2) if isinstance(d.get(k), float) else d.get(k)}" for k in keys)


def main():
    db = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=3000)[config.DB_NAME]
    P.ensure_indexes(db)

    r = P.run(db, "bq1_cost_increases")
    old = [x for x in r if x["still_selling_at_old_price"]]
    print(f"BQ1  {len(r)} cost increases in the last 12 months, {len(old)} still sold at the old price")
    for x in old[:4]:
        print("    ", fmt(x, ["product_name", "pct_change", "margin_if_price_unchanged", "days_open"]))

    r = P.run(db, "bq2_speed_vs_margin")[0]
    print("\nBQ2  gross margin by category (last 91 days):")
    for c in r["categories"][:4]:
        print("    ", fmt(c, ["_id", "gross_margin", "margin_pct"]))
    print("     fastest items:")
    for x in sorted(r["products"], key=lambda p: -p["units"])[:3]:
        print("    ", fmt(x, ["name", "units", "margin_per_unit", "speed"]))

    r = P.run(db, "bq3_running_out")
    print(f"\nBQ3  {len(r)} items with 3 days of stock or less")
    for x in r[:4]:
        print("    ", fmt(x, ["name", "daily_rate", "on_hand", "days_of_cover"]))

    r = P.run(db, "bq4_exchange_candidates")
    print(f"\nBQ4  {len(r)} products to exchange or check")
    for x in r[:4]:
        print("    ", fmt(x, ["name", "reason", "on_hand", "stock_value_at_cost", "days_to_expiry"]))

    r = P.run(db, "bq5_credit_owed")
    print(f"\nBQ5  {len(r)} customers owe money")
    for x in r[:3]:
        print("    ", fmt(x, ["customer", "balance", "days_open", "age_bucket"]))

    r = P.run(db, "bq6_weekly_reconciliation")
    print(f"\nBQ6  {sum(x['needs_attention'] for x in r)} of {len(r)} weeks need attention; the real week:")
    print("    ", fmt(r[0], ["week_start", "data_source", "sales", "balance_diff", "purchases_gap", "gap_pct"]))

    r = P.run(db, "bq7_worker_spending")[0]
    print("\nBQ7  worker spending, last 26 weeks:")
    for x in r["by_worker"]:
        print("    ", fmt(x, ["_id", "weeks", "total", "avg_per_week", "unclear_share_pct"]))

    r = P.run(db, "bq8_payments_by_payee", data_source="real")[0]
    print("\nBQ8  the real week, payments by category:")
    for x in r["by_category"]:
        print("    ", fmt(x, ["_id", "amount", "share_pct"]))

    r = P.run(db, "bq9_busy_times")
    days = {1: "Mon", 2: "Tue", 3: "Wed", 4: "Thu", 5: "Fri", 6: "Sat", 7: "Sun"}
    by_day, by_hour = {}, {}
    for x in r:
        by_day[x["weekday"]] = by_day.get(x["weekday"], 0) + x["receipts"]
        by_hour[x["hour"]] = by_hour.get(x["hour"], 0) + x["receipts"]
    print("\nBQ9  busiest weekdays:", [(days[d], n) for d, n in sorted(by_day.items(), key=lambda kv: -kv[1])[:3]],
          " busiest hours:", sorted(by_hour.items(), key=lambda kv: -kv[1])[:2])


if __name__ == "__main__":
    main()
