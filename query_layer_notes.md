# Query Layer notes (Stage 5)

Files: `pipelines.py` (nine named pipelines and their indexes), `explain_runner.py` (before/after evidence), `show_results.py` (headline answers).
Dataset: 34,108 receipts (sales), 4,094 stock batches, 70 price events, 104 closings, 208 worker ledgers, 8 credit accounts, 104 products. Only the closing page and the worker ledger are REAL; the rest is SYNTHETIC (so BQ1-BQ5 and BQ9 demonstrate the pipelines, they do not describe the shop).

## 1. The nine pipelines

| BQ | Pipeline | Collection | What it does | Provenance of its data |
|---|---|---|---|---|
| BQ1 | `bq1_cost_increases` | price_events | Cost increases in the last 12 months, joined to the product; flags items still sold at the old price, days open, margin if the price stays unchanged | SYNTHETIC |
| BQ2 | `bq2_speed_vs_margin` | sales | Last 91 days: unwind lines, group by product (units, revenue, gross margin), rank by units into fast / medium / slow thirds, and group by category with `$facet` | SYNTHETIC |
| BQ3 | `bq3_running_out` | sales (+ `$lookup` stock_batches) | Daily sales rate over 14 days against stock on hand; lists items with 3 days of cover or less | SYNTHETIC |
| BQ4 | `bq4_exchange_candidates` | stock_batches (+ `$lookup` sales) | Active stock that expires within 30 days or has not sold in 30 days, with stock value at cost | SYNTHETIC |
| BQ5 | `bq5_credit_owed` | credit_accounts | Customers with a balance, days since the oldest open charge, age bucket | SYNTHETIC |
| BQ6 | `bq6_weekly_reconciliation` | weekly_closings | Recomputes every difference from the raw fields, flags weeks that need attention, and checks the stored Computed fields against the recomputed ones | REAL week + SYNTHETIC weeks |
| BQ7 | `bq7_worker_spending` | worker_ledgers | Per worker-week and per worker: totals, categories, unclear share (`$facet`) | REAL week + SYNTHETIC weeks |
| BQ8 | `bq8_payments_by_payee` | weekly_closings | Unwinds payment lines; amount and share by payee and by category (unassigned shown separately) | REAL week + SYNTHETIC weeks (`data_source="real"` gives the real week only) |
| BQ9 | `bq9_busy_times` | sales | Receipts and revenue by weekday and hour in `Africa/Cairo` | SYNTHETIC (the pattern is planted, H4) |

Every pipeline has a deterministic sort (tie-breaker on `_id`), so the same data always gives the same answer.

## 2. Why each index (equality, sort, range order)

| Pipeline | Index | Reasoning |
|---|---|---|
| BQ1 | `price_events {effective_date:-1, product_id:1}` | One range filter on `effective_date`; the sort (`effective_date` desc, `product_id`) is read straight from the index |
| BQ2 | `sales {ts:1}` | One range filter on receipt time; no equality field |
| BQ3 | `sales {ts:1}` and `stock_batches {product_id:1, status:1}` | The 14-day range on `ts`; the `$lookup` joins on `product_id` (equality) and filters `status` (equality) |
| BQ4 | `stock_batches {status:1, qty_on_hand:1}` and `sales {ts:1}` | Equality first (`status`), then range (`qty_on_hand > 0`): the general rule, and it keeps working for other statuses. On our data the reverse order also examines 162 keys, because only active batches have stock; for `status = returned` and `qty_on_hand >= 0` the equality-first order examines 96 keys against 122. The `$lookup` runs once per product and filters the last 30 days by `ts` |
| BQ5 | `credit_accounts {balance:1}` | Range filter `balance > 0` |
| BQ6, BQ8 | `weekly_closings {week_start:-1}` | Range filter on `week_start`; BQ6 also sorts on it |
| BQ7 | `worker_ledgers {week_start:-1}` | Range filter on `week_start` |
| BQ9 | `sales {ts:1, total:1}` | Range on `ts`; `total` is the only other field the pipeline reads, so the index covers the whole query (no document fetch) |

The rule used: equality fields first, then sort fields, then range fields (ESR). Where a pipeline has no equality or sort field, the single range key is the index.

## 3. Explain results (reference run: the student's own machine, MongoDB 8.3.11)

"docs examined" and "stage" come from `explain("executionStats")`; "median ms" is the median wall-clock time of 5 runs of the whole pipeline. All nine results are identical before and after indexing.

| BQ | Collection (docs) | Stage before -> after | Docs examined | Keys examined (after) | Returned | Median ms |
|---|---|---|---|---|---|---|
| BQ1 | price_events (70) | COLLSCAN -> IXSCAN | 70 -> 33 | 33 | 33 | 6.8 -> 6.2 |
| BQ2 | sales (34,108) | COLLSCAN -> IXSCAN | 34,108 -> 4,179 | 4,179 | 4,179 | 46.8 -> 28.6 |
| BQ3 | sales (34,108) | COLLSCAN -> IXSCAN | 34,108 -> 672 | 672 | 672 | 312.1 -> 18.2 |
| BQ4 | stock_batches (4,094) | COLLSCAN -> IXSCAN | 4,094 -> 162 | 162 | 101 | 4,235 -> 673 |
| BQ5 | credit_accounts (8) | COLLSCAN -> IXSCAN | 8 -> 5 | 5 | 5 | 1.5 -> 2.9 |
| BQ6 | weekly_closings (104) | COLLSCAN -> IXSCAN | 104 -> 26 | 26 | 26 | 3.2 -> 2.5 |
| BQ7 | worker_ledgers (208) | COLLSCAN -> IXSCAN | 208 -> 52 | 52 | 52 | 2.2 -> 3.8 |
| BQ8 | weekly_closings (104) | COLLSCAN -> IXSCAN | 104 -> 13 | 13 | 13 | 4.0 -> 3.1 |
| BQ9 | sales (34,108) | COLLSCAN -> IXSCAN (covered) | 34,108 -> 0 | 8,418 | 98 | 87.5 -> 38.9 |

## 4. How to read it honestly

- **The index changes the plan in all nine cases** (COLLSCAN to IXSCAN). The time difference is large only where the collection is large: BQ2 (about 1.6x), BQ3 (about 17x), BQ4 (about 6x) and BQ9 (about 2x).
- **BQ4: the speed-up comes from the `sales {ts:1}` index, not the `stock_batches` one.** Tested separately: with only the stock_batches index the time did not change (4,094 documents is trivial); with only the sales index it dropped about 7x. The `$lookup` scans sales once per product, so the `ts` index is what matters.
- **BQ9 is a covered query** (0 documents examined, 8,418 index keys): MongoDB answered from the index alone because `total` is in the index. The size of the time gain depends on the machine (about 2x here, none on a second test server), so the document count is the stable evidence, not the milliseconds.
- **BQ1, BQ5, BQ6, BQ7, BQ8 run on 8 to 208 documents.** The plan changes, but the times differ by milliseconds in either direction, which is noise. The indexes are there for design correctness and growth, and no speed-up is claimed for them.
- Milliseconds are single measurements on one machine; use the document counts as the stable evidence.
