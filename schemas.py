"""
schemas.py: $jsonSchema validators for the nine collections (Stage 2 design, Stage 4 migration).
weekly_closings and worker_ledgers are unchanged from step 3.1.
Rules a plain schema cannot express (total = sum of lines, credit needs a customer, cost
increases go up) are added with $expr next to the $jsonSchema.
"""
NUM = {"bsonType": "number", "minimum": 0}
SRC = {"enum": ["real", "synthetic"]}
VERSION = {"bsonType": "number", "minimum": 1}
STR_NULL = {"bsonType": ["string", "null"]}
DATE_NULL = {"bsonType": ["date", "null"]}

# ------------------------------------------------------------------ step 3.1
WEEKLY_CLOSINGS = {"$jsonSchema": {
    "bsonType": "object",
    "required": ["_id", "week_start", "week_end", "period_status", "written",
                 "channels", "payments", "computed", "data_source", "schema_version"],
    "properties": {
        "_id": {"bsonType": "string"},
        "week_start": {"bsonType": "date"},
        "week_end": {"bsonType": "date"},
        "period_status": {"enum": ["assumed", "confirmed"]},
        "written": {"bsonType": "object",
                    "required": ["purchases", "previous_balance", "remaining_balance",
                                 "current_balance", "sales", "deducted", "remaining_sales"],
                    "additionalProperties": NUM},
        "channels": {"bsonType": "object",
                     "required": ["cash", "cashy", "fawry", "momken"],
                     "additionalProperties": NUM},
        "payments": {"bsonType": "array", "maxItems": 60, "items": {
            "bsonType": "object",
            "required": ["payee_label", "payee_type", "amount"],
            "properties": {
                "payee_label": {"bsonType": "string"},
                "payee_type": {"enum": ["rep", "brand", "category"]},
                "payee_code": STR_NULL,
                "category_code": STR_NULL,
                "category_source": {"enum": ["written", "assumed", "unknown"]},
                "amount": NUM}}},
        "computed": {"bsonType": "object"},
        "data_source": SRC,
        "assumption_refs": {"bsonType": "array", "items": {"bsonType": "string"}},
        "schema_version": VERSION}}}

WORKER_LEDGERS = {"$jsonSchema": {
    "bsonType": "object",
    "required": ["_id", "week_start", "worker", "entries", "totals",
                 "data_source", "schema_version"],
    "properties": {
        "_id": {"bsonType": "string"},
        "week_start": {"bsonType": "date"},
        "worker": {"bsonType": "object", "required": ["code", "display_name"]},
        "entries": {"bsonType": "array", "maxItems": 500, "items": {
            "bsonType": "object",
            "required": ["date", "category", "amount", "item_clear", "original_text"],
            "properties": {
                "date": {"bsonType": "date"},
                "category": {"enum": ["cash_loan", "cigarettes", "phone_credit",
                                      "cleaning_supplies", "unclear"]},
                "amount": NUM,
                "item_clear": {"bsonType": "bool"},
                "original_text": {"bsonType": "string"}}}},
        "totals": {"bsonType": "object", "additionalProperties": NUM},
        "data_source": SRC,
        "schema_version": VERSION}}}

# ------------------------------------------------------------------- stage 4
CATEGORIES = {"$jsonSchema": {
    "bsonType": "object",
    "required": ["_id", "name", "aggregated_only", "data_source", "schema_version"],
    "properties": {
        "_id": {"bsonType": "string"},
        "name": {"bsonType": "object", "required": ["en"]},
        "aggregated_only": {"bsonType": "bool"},
        "data_source": SRC, "schema_version": VERSION}}}

SUPPLIERS = {"$jsonSchema": {
    "bsonType": "object",
    "required": ["_id", "type", "display_name", "data_source", "schema_version"],
    "properties": {
        "_id": {"bsonType": "string"},
        "type": {"enum": ["rep", "brand", "category"]},
        "display_name": {"bsonType": "string"},
        "data_source": SRC, "schema_version": VERSION}}}

PRODUCTS = {"$jsonSchema": {
    "bsonType": "object",
    "required": ["_id", "name", "category_code", "is_service", "current_price", "current_cost",
                 "turnover_class", "price_ref", "data_source", "schema_version"],
    "properties": {
        "_id": {"bsonType": "string"},
        "name": {"bsonType": "object", "required": ["en"]},
        "category_code": {"bsonType": "string"},
        "is_service": {"bsonType": "bool"},
        "current_price": NUM, "current_cost": NUM,
        "turnover_class": {"enum": ["fast", "slow"]},
        "supplier_code": STR_NULL,
        "price_ref": {"bsonType": "object", "required": ["low", "high", "verified"],
                      "properties": {"low": NUM, "high": NUM,
                                     "verified": {"bsonType": "bool"}}},
        "data_source": SRC, "schema_version": VERSION}}}

PRICE_EVENTS = {"$and": [
    {"$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "product_id", "supplier_code", "effective_date", "old_cost",
                     "new_cost", "pct_change", "sell_price_at_event", "status",
                     "data_source", "schema_version"],
        "properties": {
            "_id": {"bsonType": "string"},
            "product_id": {"bsonType": "string"},
            "supplier_code": {"bsonType": "string"},
            "effective_date": {"bsonType": "date"},
            "old_cost": NUM, "new_cost": NUM,
            "pct_change": {"bsonType": "number"},
            "sell_price_at_event": NUM,
            "status": {"enum": ["open", "updated"]},
            "sell_price_updated_at": DATE_NULL,
            "new_sell_price": {"bsonType": ["number", "null"]},
            "data_source": SRC, "schema_version": VERSION}}},
    {"$expr": {"$gt": ["$new_cost", "$old_cost"]}},
    {"$expr": {"$or": [{"$ne": ["$status", "updated"]},
                       {"$eq": [{"$type": "$sell_price_updated_at"}, "date"]}]}}]}

STOCK_BATCHES = {"$jsonSchema": {
    "bsonType": "object",
    "required": ["_id", "product_id", "received_at", "qty_received", "qty_on_hand",
                 "unit_cost", "status", "data_source", "schema_version"],
    "properties": {
        "_id": {"bsonType": "string"},
        "product_id": {"bsonType": "string"},
        "supplier_code": STR_NULL,
        "received_at": {"bsonType": "date"},
        "expiry_date": DATE_NULL,
        "qty_received": NUM, "qty_on_hand": NUM, "qty_returned": NUM,
        "qty_written_off": NUM, "unit_cost": NUM,
        "status": {"enum": ["active", "depleted", "returned"]},
        "returned_at": DATE_NULL,
        "data_source": SRC, "schema_version": VERSION}}}

SALES = {"$and": [
    {"$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "ts", "payment_method", "lines", "total",
                     "data_source", "schema_version"],
        "properties": {
            "_id": {"bsonType": "string"},
            "ts": {"bsonType": "date"},
            "payment_method": {"enum": ["cash", "cashy", "fawry", "momken", "credit"]},
            "customer_code": STR_NULL,
            "lines": {"bsonType": "array", "minItems": 1, "maxItems": 60, "items": {
                "bsonType": "object",
                "required": ["product_id", "name_snapshot", "category_code", "qty",
                             "unit_price", "unit_cost"],
                "properties": {
                    "product_id": {"bsonType": "string"},
                    "name_snapshot": {"bsonType": "string"},
                    "category_code": {"bsonType": "string"},
                    "qty": {"bsonType": "number", "minimum": 0.001},
                    "unit_price": NUM, "unit_cost": NUM}}},
            "total": NUM,
            "data_source": SRC, "schema_version": VERSION}}},
    {"$expr": {"$lt": [{"$abs": {"$subtract": ["$total", {"$sum": {"$map": {
        "input": "$lines",
        "in": {"$multiply": ["$$this.qty", "$$this.unit_price"]}}}}]}}, 0.01]}},
    {"$expr": {"$or": [{"$ne": ["$payment_method", "credit"]},
                       {"$eq": [{"$type": "$customer_code"}, "string"]}]}}]}

CREDIT_ACCOUNTS = {"$jsonSchema": {
    "bsonType": "object",
    "required": ["_id", "entries", "balance", "data_source", "schema_version"],
    "properties": {
        "_id": {"bsonType": "string"},
        "entries": {"bsonType": "array", "maxItems": 2000, "items": {
            "bsonType": "object",
            "required": ["date", "type", "amount"],
            "properties": {"date": {"bsonType": "date"},
                           "type": {"enum": ["charge", "payment"]},
                           "amount": NUM}}},
        "balance": NUM,
        "oldest_open_charge_date": DATE_NULL,
        "data_source": SRC, "schema_version": VERSION}}}
