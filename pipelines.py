"""
pipelines.py (Stage 5): one named aggregation pipeline per Business Question, each with the
index it needs. The dashboard (Stage 6) calls these same functions, so every dashboard
component is computed by a pipeline defined here.

get(name, **params) -> {"bq", "name", "collection", "pipeline", "indexes", "question"}
run(db, name, **params) -> list of result documents

Reference dates: the data ends on Monday 2026-12-07 (end of the assumed anchor week).
Receipt times are compared as instants; weekday and hour are computed in Africa/Cairo.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TZ_NAME = "Africa/Cairo"
CAIRO = ZoneInfo(TZ_NAME)
AS_OF = datetime(2026, 12, 7, tzinfo=timezone.utc)         # last day of data (date-level fields)
END_EXCL = datetime(2026, 12, 8, tzinfo=CAIRO)              # end of the last day, Cairo time
FIRST_WEEK = datetime(2026, 12, 1, tzinfo=timezone.utc)     # week_start of the anchor week (ASSUMED, A01)


def days_before(n):
    return END_EXCL - timedelta(days=n)


def week_since(weeks):
    return FIRST_WEEK - timedelta(days=7 * (weeks - 1))


def _source(match, data_source):
    if data_source:
        match["data_source"] = data_source
    return match


def _pack(bq, name, question, collection, pipeline, indexes):
    return {"bq": bq, "name": name, "question": question, "collection": collection,
            "pipeline": pipeline, "indexes": indexes}


# ---------------------------------------------------------------------------- BQ1
def bq1_cost_increases(since_days=365):
    return _pack("BQ1", "bq1_cost_increases",
                 "Which items had a supplier cost increase, by how much, and are we still selling at the old price?",
                 "price_events", [
        {"$match": {"effective_date": {"$gte": AS_OF - timedelta(days=since_days)}}},
        {"$sort": {"effective_date": -1, "product_id": 1}},
        {"$lookup": {"from": "products", "localField": "product_id", "foreignField": "_id", "as": "p"}},
        {"$unwind": "$p"},
        {"$project": {
            "_id": 0, "product_id": 1, "product_name": 1, "supplier_code": 1,
            "effective_date": 1, "old_cost": 1, "new_cost": 1, "pct_change": 1, "status": 1,
            "sell_price_at_event": 1, "new_sell_price": 1,
            "still_selling_at_old_price": {"$eq": ["$status", "open"]},
            "margin_if_price_unchanged": {"$subtract": ["$sell_price_at_event", "$new_cost"]},
            "days_open": {"$cond": [{"$eq": ["$status", "open"]},
                                    {"$dateDiff": {"startDate": "$effective_date", "endDate": AS_OF, "unit": "day"}},
                                    None]},
            "days_to_reprice": {"$cond": [{"$eq": ["$status", "updated"]},
                                          {"$dateDiff": {"startDate": "$effective_date",
                                                         "endDate": "$sell_price_updated_at", "unit": "day"}},
                                          None]},
            "current_price": "$p.current_price", "current_cost": "$p.current_cost"}}],
        [("price_events", [("effective_date", -1), ("product_id", 1)], "pe_effective_date",
          "range filter on effective_date; the sort (effective_date desc, product_id) is read from the index")])


# ---------------------------------------------------------------------------- BQ2
def bq2_speed_vs_margin(window_days=91):
    return _pack("BQ2", "bq2_speed_vs_margin",
                 "Which items sell fast with a small margin, which sit long with a bigger one, and which category gives the most gross margin?",
                 "sales", [
        {"$match": {"ts": {"$gte": days_before(window_days), "$lt": END_EXCL}}},
        {"$unwind": "$lines"},
        {"$group": {
            "_id": "$lines.product_id", "name": {"$first": "$lines.name_snapshot"},
            "category": {"$first": "$lines.category_code"},
            "units": {"$sum": "$lines.qty"},
            "revenue": {"$sum": {"$multiply": ["$lines.qty", "$lines.unit_price"]}},
            "gross_margin": {"$sum": {"$multiply": ["$lines.qty",
                                                    {"$subtract": ["$lines.unit_price", "$lines.unit_cost"]}]}}}},
        {"$set": {"margin_per_unit": {"$divide": ["$gross_margin", "$units"]}}},
        {"$sort": {"units": -1, "_id": 1}},                       # deterministic ranking by units sold
        {"$group": {"_id": None, "items": {"$push": "$$ROOT"}, "n_products": {"$sum": 1}}},
        {"$unwind": {"path": "$items", "includeArrayIndex": "rank0"}},
        {"$replaceRoot": {"newRoot": {"$mergeObjects": ["$items", {"rank": {"$add": ["$rank0", 1]},
                                                                     "n_products": "$n_products"}]}}},
        {"$set": {"speed": {"$switch": {"branches": [
            {"case": {"$lte": ["$rank", {"$divide": ["$n_products", 3]}]}, "then": "fast"},
            {"case": {"$gt": ["$rank", {"$multiply": ["$n_products", {"$divide": [2, 3]}]}]}, "then": "slow"}],
            "default": "medium"}}}},
        {"$facet": {
            "products": [{"$project": {"n_products": 0}}, {"$sort": {"gross_margin": -1, "_id": 1}}],
            "categories": [
                {"$group": {"_id": "$category", "units": {"$sum": "$units"}, "revenue": {"$sum": "$revenue"},
                            "gross_margin": {"$sum": "$gross_margin"}}},
                {"$set": {"margin_pct": {"$multiply": [{"$divide": ["$gross_margin", "$revenue"]}, 100]}}},
                {"$sort": {"gross_margin": -1, "_id": 1}}]}}],
        [("sales", [("ts", 1)], "sales_ts", "range filter on receipt time")])


# ---------------------------------------------------------------------------- BQ3
def bq3_running_out(window_days=14, cover_days=3, min_daily_rate=0.3):
    return _pack("BQ3", "bq3_running_out",
                 "Which items are about to run out so I can reorder before the customer asks?",
                 "sales", [
        {"$match": {"ts": {"$gte": days_before(window_days), "$lt": END_EXCL}}},
        {"$unwind": "$lines"},
        {"$group": {"_id": "$lines.product_id", "name": {"$first": "$lines.name_snapshot"},
                    "units_sold": {"$sum": "$lines.qty"}}},
        {"$set": {"daily_rate": {"$divide": ["$units_sold", window_days]}}},
        {"$match": {"daily_rate": {"$gte": min_daily_rate}}},
        {"$lookup": {"from": "stock_batches", "localField": "_id", "foreignField": "product_id",
                     "pipeline": [{"$match": {"status": "active"}},
                                  {"$group": {"_id": None, "on_hand": {"$sum": "$qty_on_hand"}}}],
                     "as": "stock"}},
        {"$set": {"on_hand": {"$ifNull": [{"$first": "$stock.on_hand"}, 0]}}},
        {"$set": {"days_of_cover": {"$divide": ["$on_hand", "$daily_rate"]}}},
        {"$match": {"days_of_cover": {"$lte": cover_days}}},
        {"$sort": {"days_of_cover": 1, "_id": 1}},
        {"$project": {"stock": 0}}],
        [("sales", [("ts", 1)], "sales_ts", "range filter on receipt time (14-day window)"),
         ("stock_batches", [("product_id", 1), ("status", 1)], "sb_product_status",
          "the $lookup joins on product_id (equality) and filters status (equality)")])


# ---------------------------------------------------------------------------- BQ4
def bq4_exchange_candidates(expiry_days=30, idle_days=30):
    return _pack("BQ4", "bq4_exchange_candidates",
                 "Which goods are not moving or near expiry and should be exchanged with the company?",
                 "stock_batches", [
        {"$match": {"status": "active", "qty_on_hand": {"$gt": 0}}},
        {"$group": {"_id": "$product_id", "on_hand": {"$sum": "$qty_on_hand"},
                    "stock_value_at_cost": {"$sum": {"$multiply": ["$qty_on_hand", "$unit_cost"]}},
                    "nearest_expiry": {"$min": "$expiry_date"}, "supplier_code": {"$first": "$supplier_code"}}},
        {"$lookup": {"from": "sales", "let": {"pid": "$_id"}, "pipeline": [
            {"$match": {"ts": {"$gte": days_before(idle_days), "$lt": END_EXCL}}},
            {"$match": {"$expr": {"$in": ["$$pid", "$lines.product_id"]}}},
            {"$unwind": "$lines"},
            {"$match": {"$expr": {"$eq": ["$lines.product_id", "$$pid"]}}},
            {"$group": {"_id": None, "units": {"$sum": "$lines.qty"}}}], "as": "recent"}},
        {"$set": {
            "units_sold_recent": {"$ifNull": [{"$first": "$recent.units"}, 0]},
            "days_to_expiry": {"$cond": [{"$ne": [{"$type": "$nearest_expiry"}, "date"]}, None,
                                         {"$dateDiff": {"startDate": AS_OF, "endDate": "$nearest_expiry",
                                                        "unit": "day"}}]}}},
        {"$set": {"reason": {"$switch": {"branches": [
            {"case": {"$and": [{"$ne": ["$days_to_expiry", None]}, {"$lte": ["$days_to_expiry", expiry_days]},
                               {"$eq": ["$units_sold_recent", 0]}]}, "then": "expiring_and_not_moving"},
            {"case": {"$and": [{"$ne": ["$days_to_expiry", None]}, {"$lte": ["$days_to_expiry", expiry_days]}]},
             "then": "near_expiry"},
            {"case": {"$eq": ["$units_sold_recent", 0]}, "then": "not_moving"}], "default": None}}}},
        {"$match": {"reason": {"$ne": None}}},
        {"$lookup": {"from": "products", "localField": "_id", "foreignField": "_id", "as": "p"}},
        {"$set": {"name": {"$first": "$p.name.en"}, "category": {"$first": "$p.category_code"}}},
        {"$sort": {"stock_value_at_cost": -1, "_id": 1}},
        {"$project": {"recent": 0, "p": 0}}],
        [("stock_batches", [("status", 1), ("qty_on_hand", 1)], "sb_status_qty",
          "equality on status, then range on qty_on_hand"),
         ("sales", [("ts", 1)], "sales_ts", "the $lookup runs once per product and filters the last 30 days by ts; this index is what makes BQ4 about 6x faster")])


# ---------------------------------------------------------------------------- BQ5
def bq5_credit_owed():
    return _pack("BQ5", "bq5_credit_owed", "Who owes money on credit and for how long?",
                 "credit_accounts", [
        {"$match": {"balance": {"$gt": 0}}},
        {"$set": {
            "days_open": {"$dateDiff": {"startDate": "$oldest_open_charge_date", "endDate": AS_OF, "unit": "day"}},
            "charges_total": {"$sum": {"$map": {"input": {"$filter": {
                "input": "$entries", "cond": {"$eq": ["$$this.type", "charge"]}}}, "in": "$$this.amount"}}},
            "payments_total": {"$sum": {"$map": {"input": {"$filter": {
                "input": "$entries", "cond": {"$eq": ["$$this.type", "payment"]}}}, "in": "$$this.amount"}}},
            "last_payment_date": {"$max": {"$map": {"input": {"$filter": {
                "input": "$entries", "cond": {"$eq": ["$$this.type", "payment"]}}}, "in": "$$this.date"}}}}},
        {"$set": {"age_bucket": {"$switch": {"branches": [
            {"case": {"$lte": ["$days_open", 30]}, "then": "0-30 days"},
            {"case": {"$lte": ["$days_open", 60]}, "then": "31-60 days"}], "default": "over 60 days"}}}},
        {"$sort": {"days_open": -1, "_id": 1}},
        {"$project": {"customer": "$_id", "_id": 0, "balance": 1, "oldest_open_charge_date": 1,
                      "days_open": 1, "age_bucket": 1, "charges_total": 1, "payments_total": 1,
                      "last_payment_date": 1, "data_source": 1}}],
        [("credit_accounts", [("balance", 1)], "ca_balance", "range filter on balance > 0")])


# ---------------------------------------------------------------------------- BQ6
def bq6_weekly_reconciliation(weeks=26, data_source=None):
    return _pack("BQ6", "bq6_weekly_reconciliation",
                 "Does the weekly closing add up (sales vs cash, wallets and payments), and where is the difference?",
                 "weekly_closings", [
        {"$match": _source({"week_start": {"$gte": week_since(weeks)}}, data_source)},
        {"$sort": {"week_start": -1}},
        {"$set": {"channels_sum": {"$sum": {"$map": {"input": {"$objectToArray": "$channels"}, "in": "$$this.v"}}},
                  "payments_sum": {"$sum": "$payments.amount"}}},
        {"$set": {
            "channels_diff": {"$subtract": ["$channels_sum", "$written.current_balance"]},
            "balance_diff": {"$subtract": [{"$add": ["$written.remaining_balance", "$written.current_balance"]},
                                           "$written.sales"]},
            "deducted_diff": {"$subtract": [{"$subtract": ["$written.sales", "$written.deducted"]},
                                            "$written.remaining_sales"]},
            "purchases_gap": {"$subtract": ["$payments_sum", "$written.purchases"]}}},
        {"$set": {"gap_pct": {"$multiply": [{"$divide": ["$purchases_gap", "$payments_sum"]}, 100]}}},
        {"$set": {
            "needs_attention": {"$or": [{"$ne": ["$channels_diff", 0]}, {"$ne": ["$balance_diff", 0]},
                                        {"$ne": ["$deducted_diff", 0]}, {"$gt": [{"$abs": "$gap_pct"}, 2]}]},
            "stored_matches_recomputed": {"$and": [
                {"$eq": ["$computed.balance_diff", "$balance_diff"]},
                {"$eq": ["$computed.purchases_gap", "$purchases_gap"]},
                {"$eq": ["$computed.channels_sum", "$channels_sum"]}]}}},
        {"$project": {"_id": 0, "week_start": 1, "data_source": 1, "period_status": 1,
                      "sales": "$written.sales", "purchases_written": "$written.purchases",
                      "payments_sum": 1, "channels_sum": 1, "channels_diff": 1, "balance_diff": 1,
                      "deducted_diff": 1, "purchases_gap": 1, "gap_pct": 1, "needs_attention": 1,
                      "stored_matches_recomputed": 1}}],
        [("weekly_closings", [("week_start", -1)], "wc_week_start", "range filter and sort on the same key")])


# ---------------------------------------------------------------------------- BQ7
def bq7_worker_spending(weeks=26, data_source=None):
    cats = ["cash_loan", "cigarettes", "phone_credit", "cleaning_supplies", "unclear"]
    share = {"$cond": [{"$gt": ["$total", 0]}, {"$multiply": [{"$divide": ["$unclear", "$total"]}, 100]}, 0]}
    return _pack("BQ7", "bq7_worker_spending",
                 "How much did each worker take per week (cash loans, cigarettes, phone credit, unclear items)?",
                 "worker_ledgers", [
        {"$match": _source({"week_start": {"$gte": week_since(weeks)}}, data_source)},
        {"$facet": {
            "weekly": [
                {"$sort": {"week_start": -1, "worker.code": 1}},
                {"$project": {"_id": 0, "week_start": 1, "worker": "$worker.code", "data_source": 1,
                              "total": "$totals.total", **{c: f"$totals.{c}" for c in cats}}},
                {"$set": {"unclear_share_pct": share}}],
            "by_worker": [
                {"$group": {"_id": "$worker.code", "weeks": {"$sum": 1}, "total": {"$sum": "$totals.total"},
                            **{c: {"$sum": f"$totals.{c}"} for c in cats}}},
                {"$set": {"avg_per_week": {"$divide": ["$total", "$weeks"]}, "unclear_share_pct": share}},
                {"$sort": {"_id": 1}}]}}],
        [("worker_ledgers", [("week_start", -1)], "wl_week_start", "range filter on week_start")])


# ---------------------------------------------------------------------------- BQ8
def bq8_payments_by_payee(weeks=13, data_source=None):
    window = {"documents": ["unbounded", "unbounded"]}
    share = {"$multiply": [{"$divide": ["$amount", "$total"]}, 100]}
    return _pack("BQ8", "bq8_payments_by_payee",
                 "How much is paid to each rep or supplier, and what share goes to each category?",
                 "weekly_closings", [
        {"$match": _source({"week_start": {"$gte": week_since(weeks)}}, data_source)},
        {"$unwind": "$payments"},
        {"$facet": {
            "by_payee": [
                {"$group": {"_id": {"label": "$payments.payee_label", "type": "$payments.payee_type"},
                            "amount": {"$sum": "$payments.amount"},
                            "category": {"$first": "$payments.category_code"}}},
                {"$setWindowFields": {"sortBy": {"amount": -1, "_id": 1},
                                      "output": {"total": {"$sum": "$amount", "window": window}}}},
                {"$set": {"share_pct": share}}, {"$project": {"total": 0}}, {"$sort": {"amount": -1, "_id": 1}}],
            "by_category": [
                {"$group": {"_id": {"$ifNull": ["$payments.category_code", "unassigned"]},
                            "amount": {"$sum": "$payments.amount"}}},
                {"$setWindowFields": {"sortBy": {"amount": -1, "_id": 1},
                                      "output": {"total": {"$sum": "$amount", "window": window}}}},
                {"$set": {"share_pct": share}}, {"$project": {"total": 0}}, {"$sort": {"amount": -1, "_id": 1}}]}}],
        [("weekly_closings", [("week_start", -1)], "wc_week_start", "range filter on week_start")])


# ---------------------------------------------------------------------------- BQ9
def bq9_busy_times(weeks=26):
    return _pack("BQ9", "bq9_busy_times", "Which weekdays and hours are the busiest?", "sales", [
        {"$match": {"ts": {"$gte": END_EXCL - timedelta(days=7 * weeks), "$lt": END_EXCL}}},
        {"$group": {"_id": {"weekday": {"$isoDayOfWeek": {"date": "$ts", "timezone": TZ_NAME}},
                            "hour": {"$hour": {"date": "$ts", "timezone": TZ_NAME}}},
                    "receipts": {"$sum": 1}, "revenue": {"$sum": "$total"}}},
        {"$project": {"_id": 0, "weekday": "$_id.weekday", "hour": "$_id.hour", "receipts": 1, "revenue": 1,
                      "avg_receipts_per_week": {"$divide": ["$receipts", weeks]}}},
        {"$sort": {"weekday": 1, "hour": 1}}],
        [("sales", [("ts", 1), ("total", 1)], "sales_ts_total",
          "range on ts; total included so the index covers the whole query")])


PIPELINES = {f.__name__: f for f in (
    bq1_cost_increases, bq2_speed_vs_margin, bq3_running_out, bq4_exchange_candidates, bq5_credit_owed,
    bq6_weekly_reconciliation, bq7_worker_spending, bq8_payments_by_payee, bq9_busy_times)}


def get(name, **params):
    return PIPELINES[name](**params)


def run(db, name, **params):
    p = get(name, **params)
    return list(db[p["collection"]].aggregate(p["pipeline"]))


def ensure_indexes(db, name=None):
    """Create the indexes of one pipeline (or of all). Safe to call repeatedly."""
    from pymongo.errors import OperationFailure
    for n in ([name] if name else PIPELINES):
        for coll, keys, idx_name, _why in get(n)["indexes"]:
            try:
                db[coll].create_index(keys, name=idx_name)
            except OperationFailure as e:
                if e.code not in (85, 86):      # same keys already indexed under another name: fine
                    raise
