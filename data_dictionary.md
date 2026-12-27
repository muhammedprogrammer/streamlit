# ADS3102 Data Dictionary (v1)

Project: MongoDB database and dashboard for a grocery outlet in Alexandria (shop name used with the owner's consent; no personal names; worker and rep names are pseudonyms).

**Badges.** REAL = copied from the owner's records. ASSUMED = a decision of mine about something the records do not say. SYNTHETIC = produced by the seeded generator (`generate_synthetic.py`, seed 20261207), calibrated to REAL anchors. DERIVED = computed from other fields.

---

## A. From the paper page to MongoDB (REAL data)

The owner's closing page and worker ledger were transcribed by me into `market_data.xlsx` (one row per written line, with the sheet row kept for traceability). `load_real.py` loads them.

### A1. Closing page → `weekly_closings` (1 document, `_id = closing:2026-12-01`)

| What is on the paper page | xlsx (sheet Page1_Closing) | Document field | Badge | Note |
|---|---|---|---|---|
| Nine purchase / payment lines: label and amount | Section = Purchases_List, Item, Amount_EGP | `payments[].payee_label`, `payments[].amount` | REAL | Embedded array (bounded, read with the totals) |
| Type of line (rep, brand, or category) | Item_Type | `payments[].payee_type` = rep / brand / category | REAL | |
| Rep lines written as codes | Item = "REP_0x (sales rep)" | `payments[].payee_code` = REP_01..03, reference to `suppliers._id` | REAL (code), pseudonym for the name | Null on brand and category lines |
| Category named in the label (frozen goods, ice cream, imported goods, cigarettes) | Item | `payments[].category_code`, `category_source = "written"` | REAL | |
| Brand line "Domty Banih" | Item | `category_code = dairy_cheese`, `category_source = "assumed"` | ASSUMED (A14) | My decision |
| Three rep lines (1,220 + 1,000 + 8,000 EGP) | Item | `category_code = null`, `category_source = "unknown"` | REAL amount, category unknown | 10,220 EGP of 65,510 has no category |
| Seven total lines (purchases, previous balance, remaining balance, current balance, sales, deducted, remaining sales) | Section = Totals | `written.{purchases, previous_balance, remaining_balance, current_balance, sales, deducted, remaining_sales}` | REAL | Numbers as written |
| Four cash channels (cash, Cashy, Fawry, Momken) | Section = Cash_Position | `channels.{cash, cashy, fawry, momken}` | REAL | Shows where the balance sits, not how customers paid (A12) |
| Which week the page covers | not on the page | `week_start`, `week_end`, `period_status = "assumed"` | ASSUMED (A01) | 2026-12-01 to 2026-12-07 |
| Differences between the numbers | not on the page | `computed.{channels_sum, channels_diff, balance_diff, deducted_diff, payments_sum, purchases_gap, cigarettes_share_pct}` | DERIVED (Computed pattern) | Real week: gap 29,800, unexplained |
| Which spreadsheet row a line came from | row number | `payments[].source_row` | REAL | |

### A2. Worker ledger → `worker_ledgers` (2 documents, one per worker per week, Bucket pattern)

| Ledger column | Document field | Badge | Note |
|---|---|---|---|
| Worker_Code (W01, W02) | `worker.code`; `worker.display_name` is a pseudonym from `config.py` | REAL (code) | No real names stored |
| Category: cash_loan, cigarettes, phone_credit, cleaning_supplies | `entries[].category` (same value) | REAL | `cleaning_supplies` was added after reading the real data (D15) |
| Category: unclear_item_1..N | `entries[].category = "unclear"`, `entries[].unclear_group = "unclear_item_N"` | REAL | See "unclear items" below |
| Item_Clear | `entries[].item_clear` (true / false) | REAL | |
| Original_Text | `entries[].original_text` | REAL | Kept word for word |
| Start_Date | `entries[].date` | ASSUMED (A15) | Treated as the entry date |
| Amount_EGP | `entries[].amount` | REAL | |
| (sums) | `totals.{cash_loan, cigarettes, phone_credit, cleaning_supplies, unclear, total}` | DERIVED | W01: 695 EGP (12 rows); W02: 225 EGP (5 rows) |
| Week | `week_start` | ASSUMED (A01) | |

**How unclear items are handled.** Of the 920 EGP in the two ledgers, 220 EGP (23.9%) is written as unclear. (1) They are never given a guessed category. (2) The original text is stored unchanged and `item_clear = false`. (3) The amount counts in `totals.unclear` and in `totals.total`, so no money disappears from the worker's total, and the dashboard shows the unclear share as its own number.

---

## B. Synthetic collections (SYNTHETIC, all documents have `data_source = "synthetic"`)

| Collection | Main fields | Pattern / design reason | Hypotheses |
|---|---|---|---|
| `categories` | `_id`, `name{en, ar}`, `aggregated_only` | Referenced by code; `cigarettes` is aggregated only, no brands | D12 |
| `products` | `_id`, `name{en, ar}`, `category_code`, `supplier_code`, `turnover_class`, `current_price`, `current_cost`, `price_ref{low, high, verified, range_widened}` | Price ranges come from the compiled items list; only rows I confirmed are `verified` | H5, H6, D22 |
| `price_events` | `product_id`, `product_name` (copy), `supplier_code`, `effective_date`, `old_cost`, `new_cost`, `pct_change`, `sell_price_at_event`, `status` (open / updated), `sell_price_updated_at`, `new_sell_price` | Own collection: queried across products by date (BQ1) | H7 |
| `stock_batches` | `product_id`, `supplier_code`, `received_at`, `expiry_date`, `qty_received`, `qty_on_hand`, `qty_returned`, `qty_written_off`, `unit_cost`, `status` (active / depleted / returned) | Own collection: queried across products by expiry (BQ3, BQ4) | H9 |
| `sales` | `ts` (UTC), `payment_method`, `customer_code`, `lines[]` {`product_id`, `name_snapshot`, `category_code`, `qty`, `unit_price`, `unit_cost`}, `total` | One document per receipt; lines embedded; price and cost copied at sale time (Extended Reference; history cannot change); `total` is Computed | H1–H6 |
| `weekly_closings` | as in A1 | 103 synthetic weeks next to the 1 real week | H10 |
| `worker_ledgers` | as in A2 | 206 synthetic worker-weeks next to the 2 real | H11 |
| `credit_accounts` | `_id` (customer code), `entries[]` {`date`, `type`, `amount`}, `balance`, `oldest_open_charge_date` | Embedded entries (rare, small); balance is Computed | H8 |

**Excluded on purpose:** tobacco brand names, customer names, real worker names, and the ten digital-service items (commission model, D23).

**Time.** Instants are stored in UTC. Weekday and hour are computed in the pipelines with the `Africa/Cairo` timezone (D10).

**Money.** Numbers in EGP, never strings (D06).
