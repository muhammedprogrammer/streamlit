"""
generate_synthetic.py (Stage 3, step 3.4): seeded synthetic data for ADS3102.

Every document carries data_source="synthetic". Parameters are the hypotheses H1-H12
of the Stage 3.3 table. Nothing here is an owner statement except O1 (margin per unit
by turnover, "for example about 1 EGP fast / 5 EGP slow"). Real anchors (R1-R5) come
from the real xlsx through load_real.py.

Output: JSON Lines in data/synthetic/ plus _manifest.json. Loading into MongoDB is Stage 4.
Same SEED -> byte-identical output.
"""
import bisect
import csv
import json
import math
import random
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from itertools import accumulate
from zoneinfo import ZoneInfo  # on Windows: pip install tzdata

from openpyxl import load_workbook

import config
from load_real import build_closing, build_ledgers, read_rows

# ----------------------------------------------------------------- hypotheses
SEED = 20261207
GENERATOR_VERSION = "1.0"
ITEMS_CSV = config.BASE / "data" / "items_list.csv"
OUT_DIR = config.BASE / "data" / "synthetic"
TZ, UTC = ZoneInfo("Africa/Cairo"), timezone.utc

ANCHOR_START = date(2026, 12, 1)                 # ASSUMED (A01): real page = 12-01..12-07
END = ANCHOR_START + timedelta(days=6)
N_WEEKS = 104                                    # H1 (revised 52 -> 104 to reach tens of thousands of receipts)
START = ANCHOR_START - timedelta(days=7 * (N_WEEKS - 1))
ANCHOR_SALES = 47770                             # R1 (REAL)
WEEK_NOISE = 0.08                                # H1
# H4 (planted, UNVERIFIED). Python weekday(): Mon=0 ... Sun=6. Sums to 7.00
WEEKDAY_W = {5: 0.95, 6: 0.90, 0: 0.85, 1: 0.90, 2: 1.00, 3: 1.20, 4: 1.20}
HOURS = list(range(9, 23))
HOUR_W = [0.4, 0.6, 0.8, 1.0, 1.3, 1.2, 0.9, 0.8, 1.0, 1.3, 1.6, 1.7, 1.4, 0.8]
CHANNELS = {"cash": 2000, "cashy": 1870, "fawry": 3700, "momken": 3980}   # R2 (REAL, position)
CIG_COGS_SHARE = 0.4943                          # R3 (REAL)
CIG_ADJ = 1.08                                   # empirical: costs of other goods rise over the 2 years
FAST_SHARE = 0.70                                # H5
MARGIN = {"fast": (0.5, 2.0), "slow": (3.0, 8.0)}  # H6 around owner's "about 1 / about 5" (O1)
UPLIFT = 0.30                                    # widen top of UNVERIFIED ranges (spot-check)
N_EVENT_DATES = 8 * N_WEEKS // 52                # H7 (about 35 events a year)
CREDIT_RATE = 0.005                              # H8
CUSTOMERS = [f"CUST_{i:02d}" for i in range(1, 9)]
CUST_W = [5, 4, 3, 3, 2, 2, 3, 3]
OVERDUE = {"CUST_07", "CUST_08"}
SHELF = {"dairy_cheese": (20, 90), "frozen_foods": (90, 270), "ice_cream": (180, 365),
         "bakery_snacks": (3, 10), "sweets_snacks": (120, 365), "beverages": (120, 365),
         "pantry_staples": (180, 540)}           # H9 placeholders
LEDGER_CATS = ["cash_loan", "cigarettes", "phone_credit", "cleaning_supplies", "unclear"]
LEDGER_AMTS = {"cash_loan": [100, 200, 300], "default": [5, 10, 20, 25, 30, 45, 50]}


# -------------------------------------------------------------------- helpers
def half(x):
    return round(x * 2) / 2


def utc_midnight(d):
    return datetime(d.year, d.month, d.day, tzinfo=UTC)


def is_true(v):
    return str(v).strip().upper() == "TRUE"


def line_total(lines):
    return round(sum(l["qty"] * l["unit_price"] for l in lines), 2)


# ------------------------------------------------------------------- products
def load_items():
    with open(ITEMS_CSV, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    need = {"item_id", "category", "brand", "name", "size", "price_low", "price_high",
            "verified", "is_service"}
    missing = need - set(rows[0])
    if missing:
        raise SystemExit(f"items_list.csv is missing columns: {sorted(missing)}")
    keep = [r for r in rows if not is_true(r["is_service"]) and r["price_low"] and r["price_high"]]
    return sorted(keep, key=lambda r: r["item_id"])


def make_products(items, rng):
    cats = sorted({r["category"] for r in items} - {"cigarettes"})
    rep_of = {c: rng.choice(sorted(config.REPS)) for c in cats}
    cig = sorted((r for r in items if r["category"] == "cigarettes"),
                 key=lambda r: float(r["price_low"]))
    tier = {r["item_id"]: f"Cigarettes - tier {chr(65 + i)} (aggregated)" for i, r in enumerate(cig)}
    products, base = [], {}
    for r in items:
        cat, pid = r["category"], r["item_id"]
        is_cig = cat == "cigarettes"
        low, high = float(r["price_low"]), float(r["price_high"])
        verified = is_true(r["verified"])
        top = high if verified else high * (1 + UPLIFT)
        price = max(1.0, half(rng.uniform(low, top)))
        cls = "fast" if is_cig or rng.random() < FAST_SHARE else "slow"
        m = half(rng.uniform(*MARGIN[cls]))
        m = max(0.5, min(m, math.floor(0.4 * price * 2) / 2))
        name = tier[pid] if is_cig else " ".join(x for x in (r["brand"], r["name"], r["size"]) if x).strip()
        base[pid] = (price, price - m)
        products.append({
            "_id": pid, "name": {"en": name, "ar": None}, "category_code": cat,
            "is_service": False, "turnover_class": cls,
            "supplier_code": None if is_cig else rep_of[cat],
            "price_ref": {"low": low, "high": high, "verified": verified,
                          "range_widened": not verified},
            "data_source": "synthetic", "schema_version": 1,
            "assumption_refs": ["H5", "H6"]})
    return products, base


def popularity(products, base, rng):
    w = {p["_id"]: math.exp(rng.gauss(0, 0.9)) * (1.0 if p["turnover_class"] == "fast" else 0.12)
         for p in products}
    non = [p["_id"] for p in products if p["category_code"] != "cigarettes"]
    cig = [p["_id"] for p in products if p["category_code"] == "cigarettes"]
    if cig:  # R3: make cigarettes about 49.43% of cost of goods sold
        a_n = sum(w[i] * base[i][1] for i in non)
        a_c = sum(w[i] * base[i][1] for i in cig)
        f = CIG_ADJ * CIG_COGS_SHARE / (1 - CIG_COGS_SHARE) * a_n / a_c
        for i in cig:
            w[i] *= f
    return w


# ------------------------------------------------- cost-increase events (H7)
def build_timelines(products, base, rng):
    tl = {pid: [(START, price, cost)] for pid, (price, cost) in base.items()}
    by_rep = defaultdict(list)
    for p in products:
        if p["supplier_code"]:
            by_rep[p["supplier_code"]].append(p["_id"])
    names = {p["_id"]: p["name"]["en"] for p in products}
    span = (END - START).days
    dates = [START + timedelta(days=rng.randint(14, span - 30)) for _ in range(N_EVENT_DATES - 2)]
    dates += [END - timedelta(days=rng.randint(3, 25)) for _ in range(2)]
    events, last = [], {}
    for d in sorted(dates):
        rep = rng.choice(sorted(by_rep))
        base_pct = rng.uniform(6, 22)
        for pid in sorted(rng.sample(by_rep[rep], min(len(by_rep[rep]), rng.randint(3, 6)))):
            if pid in last and (d - last[pid]).days < 30:
                continue
            last[pid] = d
            _, price, cost = tl[pid][-1]
            pct = min(25.0, max(5.0, base_pct + rng.uniform(-3, 3)))
            new_cost = max(cost + 0.5, half(cost * (1 + pct / 100)))
            tl[pid].append((d, price, new_cost))
            ev = {"_id": f"pe:{pid}:{d.isoformat()}", "product_id": pid,
                  "product_name": names[pid], "supplier_code": rep,
                  "effective_date": utc_midnight(d), "old_cost": cost, "new_cost": new_cost,
                  "pct_change": round(100 * (new_cost - cost) / cost, 1),
                  "sell_price_at_event": price, "status": "open",
                  "sell_price_updated_at": None, "new_sell_price": None,
                  "data_source": "synthetic", "schema_version": 1, "assumption_refs": ["H7"]}
            lag = rng.randint(7, 21) if rng.random() < 0.6 else rng.randint(22, 90)
            u = d + timedelta(days=lag)
            if u <= END:   # otherwise the sell price is still the old one at the end: status stays open
                new_price = half(price + (new_cost - cost))
                tl[pid].append((u, new_price, new_cost))
                ev.update(status="updated", sell_price_updated_at=utc_midnight(u),
                          new_sell_price=new_price)
            events.append(ev)
    return tl, events


class Prices:
    def __init__(self, tl):
        self.tl = tl
        self.dates = {pid: [x[0] for x in v] for pid, v in tl.items()}

    def at(self, pid, day):
        i = bisect.bisect_right(self.dates[pid], day) - 1
        return self.tl[pid][i][1], self.tl[pid][i][2]


# ---------------------------------------------------------------------- sales
class Shop:
    def __init__(self, products, prices, weights):
        self.pids = [p["_id"] for p in products]
        self.names = {p["_id"]: p["name"]["en"] for p in products}
        self.cats = {p["_id"]: p["category_code"] for p in products}
        self.cum_w = list(accumulate(weights[i] for i in self.pids))
        self.prices = prices

    def add(self, lines, pid, qty, day):
        if pid in lines:
            lines[pid]["qty"] += qty
            return
        price, cost = self.prices.at(pid, day)
        lines[pid] = {"product_id": pid, "name_snapshot": self.names[pid],
                      "category_code": self.cats[pid], "qty": qty,
                      "unit_price": price, "unit_cost": cost}

    def basket(self, day, rng):
        n = rng.choices([1, 2, 3, 4, 5], [45, 27, 15, 8, 5])[0]
        lines = {}
        for pid in rng.choices(self.pids, cum_weights=self.cum_w, k=n):
            self.add(lines, pid, rng.choices([1, 2, 3], [85, 12, 3])[0], day)
        return list(lines.values())

    def gen_day(self, day, target, strict, rng):
        baskets, cum, fails = [], 0.0, 0
        while cum < target:
            b = self.basket(day, rng)
            t = line_total(b)
            if strict and cum + t > target:
                fails += 1
                if fails > 60:
                    break
                continue
            baskets.append(b)
            cum += t
        return baskets

    def exact_fill(self, day, residual, rng):
        """Anchor week only: cover the last few EGP exactly (coin change over today's prices)."""
        rem = int(round(residual * 2))
        if rem == 0:
            return []
        coins = defaultdict(list)
        for pid in self.pids:
            coins[int(round(self.prices.at(pid, day)[0] * 2))].append(pid)
        inf = 10 ** 9
        best, pick = [inf] * (rem + 1), [0] * (rem + 1)
        best[0] = 0
        for a in range(1, rem + 1):
            for c in sorted(coins):
                if c <= a and best[a - c] + 1 < best[a]:
                    best[a], pick[a] = best[a - c] + 1, c
        if best[rem] >= inf:
            raise RuntimeError("could not hit the anchor total exactly")
        items, a = [], rem
        while a > 0:
            items.append(rng.choice(coins[pick[a]]))
            a -= pick[a]
        out = []
        for i in range(0, len(items), 3):
            lines = {}
            for pid in items[i:i + 3]:
                self.add(lines, pid, 1, day)
            out.append(list(lines.values()))
        return out


def generate_sales(shop, rng):
    sales, credit, weekly = [], [], {}
    for k in range(N_WEEKS - 1, -1, -1):
        ws = ANCHOR_START - timedelta(days=7 * k)
        anchor = k == 0
        s = ANCHOR_SALES if anchor else ANCHOR_SALES * max(0.7, rng.gauss(1, WEEK_NOISE))
        week_total = 0.0
        for i in range(7):
            d = ws + timedelta(days=i)
            baskets = shop.gen_day(d, s * WEEKDAY_W[d.weekday()] / 7, anchor, rng)
            week_total += sum(line_total(b) for b in baskets)
            if anchor and i == 6:
                extra = shop.exact_fill(d, ANCHOR_SALES - week_total, rng)
                baskets += extra
                week_total += sum(line_total(b) for b in extra)
            times = sorted(datetime(d.year, d.month, d.day, rng.choices(HOURS, HOUR_W)[0],
                                    rng.randint(0, 59), rng.randint(0, 59), tzinfo=TZ).astimezone(UTC)
                           for _ in baskets)
            for n, (b, ts) in enumerate(zip(baskets, times), start=1):
                rid, total = f"R-{d:%Y%m%d}-{n:04d}", line_total(b)
                cust = None
                if rng.random() < CREDIT_RATE:
                    method, cust = "credit", rng.choices(CUSTOMERS, CUST_W)[0]
                    credit.append((cust, d, total, rid))
                else:
                    method = rng.choices(list(CHANNELS), list(CHANNELS.values()))[0]
                sales.append({"_id": rid, "ts": ts, "payment_method": method,
                              "customer_code": cust, "lines": b, "total": total,
                              "data_source": "synthetic", "schema_version": 1})
        weekly[k] = round(week_total)
    return sales, credit, weekly


# --------------------------------------------------------------- credit (H8)
def build_credit(credit_sales, rng):
    entries = {c: [] for c in CUSTOMERS}
    for cust, d, amount, rid in sorted(credit_sales, key=lambda x: (x[1], x[3])):
        entries[cust].append({"date": utc_midnight(d), "type": "charge", "amount": amount,
                              "receipt_id": rid})
        pay = d + timedelta(days=rng.randint(60, 180) if cust in OVERDUE else rng.randint(7, 45))
        if pay <= END:
            entries[cust].append({"date": utc_midnight(pay), "type": "payment",
                                  "amount": amount, "charge_ref": rid})
    docs = []
    for cust, es in entries.items():
        es.sort(key=lambda e: (e["date"], e["type"]))
        paid = {e["charge_ref"] for e in es if e["type"] == "payment"}
        open_charges = [e for e in es if e["type"] == "charge" and e["receipt_id"] not in paid]
        balance = round(sum(e["amount"] for e in open_charges), 2)
        docs.append({"_id": cust, "entries": es, "balance": balance,
                     "oldest_open_charge_date": min((e["date"] for e in open_charges), default=None),
                     "data_source": "synthetic", "schema_version": 1, "assumption_refs": ["H8"]})
    return docs


# ------------------------------------------------------------- stock (H9, O4)
def simulate_stock(products, prices, sales, rng):
    units = defaultdict(lambda: defaultdict(float))
    for s in sales:
        d = s["ts"].astimezone(TZ).date()
        for l in s["lines"]:
            units[l["product_id"]][d] += l["qty"]
    days = (END - START).days + 1
    out = []
    for p in products:
        pid, cat, fast = p["_id"], p["category_code"], p["turnover_class"] == "fast"
        sold = units.get(pid, {})
        lam = max(sum(sold.values()) / days, 0.05)
        shelf = SHELF.get(cat)
        interval = 14 if fast else 35
        if shelf:
            interval = max(1, min(interval, shelf[0] // 3))
        lead = min(2, interval)
        late = fast and cat != "cigarettes" and rng.random() < 0.10     # late reorder -> BQ3
        stale_p = 0 if cat == "cigarettes" else (0.03 if fast else 0.10)   # H9: lots that do not sell
        live = []
        d = START
        while d <= END:
            for b in live:   # expired and unsold -> exchanged with the company (O4)
                if b["expiry"] and b["expiry"] <= d and b["qty_on_hand"] > 0:
                    left = b["qty_on_hand"]
                    if left >= max(2, 0.10 * b["qty_received"]):   # worth exchanging (O4)
                        b.update(qty_returned=left, qty_on_hand=0, status="returned", returned_at=d)
                    else:                                         # small leftover: written off
                        b.update(qty_written_off=left, qty_on_hand=0, status="depleted")
            need = sold.get(d, 0)
            for b in sorted((x for x in live if x["qty_on_hand"] > 0 and not x["stale"]),   # stale lots do not sell
                            key=lambda x: (x["expiry"] or date.max, x["received"])):
                take = min(need, b["qty_on_hand"])
                b["qty_on_hand"] -= take
                need -= take
                if need <= 0:
                    break
            on_hand = sum(x["qty_on_hand"] for x in live if not x["stale"])
            if on_hand <= lam * lead and not (late and d > END - timedelta(days=9)):
                qty = max((12 if fast else 2) if not shelf or shelf[0] > 30 else 1,
                          math.ceil(lam * interval * rng.uniform(1.0, 1.3)))
                live.append({"_id": f"lot:{pid}:{d.isoformat()}", "product_id": pid,
                             "supplier_code": p["supplier_code"], "received": d,
                             "expiry": d + timedelta(days=rng.randint(*shelf)) if shelf else None,
                             "qty_received": qty, "qty_on_hand": qty, "qty_returned": 0, "qty_written_off": 0,
                             "unit_cost": prices.at(pid, d)[1], "status": "active",
                             "returned_at": None, "stale": rng.random() < stale_p})
            d += timedelta(days=1)
        for b in live:
            if b["qty_on_hand"] == 0 and b["status"] == "active":
                b["status"] = "depleted"
            out.append({
                "_id": b["_id"], "product_id": pid, "supplier_code": b["supplier_code"],
                "received_at": utc_midnight(b["received"]),
                "expiry_date": utc_midnight(b["expiry"]) if b["expiry"] else None,
                "qty_received": b["qty_received"], "qty_on_hand": b["qty_on_hand"],
                "qty_returned": b["qty_returned"], "qty_written_off": b["qty_written_off"], "unit_cost": b["unit_cost"],
                "status": b["status"],
                "returned_at": utc_midnight(b["returned_at"]) if b["returned_at"] else None,
                "gen_flag_stale": b["stale"], "data_source": "synthetic",
                "schema_version": 1, "assumption_refs": ["H9"]})
    return out


# ------------------------------------------------- closings and ledgers (H10, H11)
def real_templates():
    wb = load_workbook(config.XLSX_PATH, data_only=True)
    closing = build_closing(read_rows(wb["Page1_Closing"]))
    ledgers = {d["worker"]["code"]: d["totals"] for d in build_ledgers(read_rows(wb["Worker_Expenses"]))}
    return closing, ledgers


def gen_closings(real, weekly, rng):
    docs, prev_remaining = [], None
    tpl, w = real["payments"], real["written"]
    for k in range(N_WEEKS - 1, 0, -1):          # oldest first; week 0 is the real page
        ws = ANCHOR_START - timedelta(days=7 * k)
        sales = weekly[k]
        mix = {c: v * (1 + rng.gauss(0, 0.05)) for c, v in CHANNELS.items()}
        scale = sales * (w["current_balance"] / ANCHOR_SALES) * rng.uniform(0.8, 1.2) / sum(mix.values())
        channels = {c: int(round(v * scale / 10)) * 10 for c, v in mix.items()}
        current = sum(channels.values())
        diff = 0 if rng.random() < 0.7 else rng.choice([-1, 1]) * rng.randint(5, 150)
        remaining = max(0, sales - current + diff)
        deducted = int(round(10000 * rng.uniform(0.5, 1.5) / 500)) * 500
        rho = sales / ANCHOR_SALES * rng.uniform(0.9, 1.1)
        pays = [{**{k2: v for k2, v in p.items() if k2 not in ("source_row", "note")},
                 "amount": int(round(p["amount"] * rho * rng.uniform(0.9, 1.1) / 5)) * 5}
                for p in tpl]
        pay_sum = sum(p["amount"] for p in pays)
        purchases = int(round(pay_sum * (1 - rng.uniform(0, 0.02))))
        prev = prev_remaining if prev_remaining is not None else int(remaining * rng.uniform(0.7, 1.1))
        cig = sum(p["amount"] for p in pays if p["category_code"] == "cigarettes")
        written = {"purchases": purchases, "previous_balance": prev, "remaining_balance": remaining,
                   "current_balance": current, "sales": sales, "deducted": deducted,
                   "remaining_sales": sales - deducted}
        docs.append({
            "_id": f"closing:{ws.isoformat()}", "week_start": utc_midnight(ws),
            "week_end": utc_midnight(ws + timedelta(days=6)), "period_status": "assumed",
            "written": written, "channels": channels, "payments": pays,
            "computed": {"channels_sum": current, "channels_diff": 0,
                         "balance_diff": remaining + current - sales,
                         "deducted_diff": 0,
                         "payments_sum": pay_sum, "purchases_gap": pay_sum - purchases,
                         "cigarettes_share_pct": round(100 * cig / pay_sum, 2)},
            "data_source": "synthetic", "assumption_refs": ["H10"], "schema_version": 1})
        prev_remaining = remaining
    return docs


def gen_ledgers(tpl, rng):
    docs = []
    for k in range(N_WEEKS - 1, 0, -1):
        ws = ANCHOR_START - timedelta(days=7 * k)
        for code in sorted(tpl):
            t = tpl[code]
            goal = t["total"] * rng.uniform(0.6, 1.4)
            cats = [c for c in LEDGER_CATS if t.get(c, 0) > 0]
            avg = {c: sum(LEDGER_AMTS.get(c, LEDGER_AMTS["default"])) / len(LEDGER_AMTS.get(c, LEDGER_AMTS["default"]))
                   for c in cats}
            wts = [t[c] / avg[c] for c in cats]
            entries, cum = [], 0
            while cum < goal:
                c = rng.choices(cats, wts)[0]
                amt = rng.choice(LEDGER_AMTS.get(c, LEDGER_AMTS["default"]))
                entries.append({"date": utc_midnight(ws + timedelta(days=rng.randint(0, 6))),
                                "category": c, "unclear_group": None, "amount": amt,
                                "item_clear": c != "unclear", "original_text": f"synthetic {c}"})
                cum += amt
            entries.sort(key=lambda e: e["date"])
            totals = {c: sum(e["amount"] for e in entries if e["category"] == c) for c in LEDGER_CATS}
            totals["total"] = sum(e["amount"] for e in entries)
            docs.append({"_id": f"ledger:{code}:{ws.isoformat()}", "week_start": utc_midnight(ws),
                         "worker": {"code": code, "display_name": config.WORKERS[code]},
                         "entries": entries, "totals": totals, "data_source": "synthetic",
                         "assumption_refs": ["H11"], "schema_version": 1})
    return docs


# ------------------------------------------------------------------------ main
def enc(o):
    if isinstance(o, datetime):
        return {"$date": o.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")}
    raise TypeError(f"cannot serialise {type(o)}")


def write(name, docs):
    with open(OUT_DIR / f"{name}.jsonl", "w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, default=enc, ensure_ascii=False) + "\n")
    return len(docs)


def main():
    rng = random.Random(SEED)
    items = load_items()
    products, base = make_products(items, rng)
    weights = popularity(products, base, rng)
    tl, events = build_timelines(products, base, rng)
    prices = Prices(tl)
    shop = Shop(products, prices, weights)
    sales, credit_sales, weekly = generate_sales(shop, rng)
    credit_docs = build_credit(credit_sales, rng)
    batches = simulate_stock(products, prices, sales, rng)
    real_closing, ledger_tpl = real_templates()
    closings = gen_closings(real_closing, weekly, rng)
    ledgers = gen_ledgers(ledger_tpl, rng)
    for p in products:
        p["current_price"], p["current_cost"] = prices.at(p["_id"], END)
    cat_codes = sorted({p["category_code"] for p in products} | {"imported_goods", "frozen_foods",
                                                                 "ice_cream", "dairy_cheese"})
    categories = [{"_id": c, "name": {"en": c.replace("_", " ").title(), "ar": None},
                   "aggregated_only": c == "cigarettes", "data_source": "synthetic",
                   "schema_version": 1} for c in cat_codes]

    # ------------------------------------------------------------- self-checks
    anchor = round(sum(s["total"] for s in sales if s["ts"].astimezone(TZ).date() >= ANCHOR_START), 2)
    assert anchor == ANCHOR_SALES, f"anchor week is {anchor}, expected {ANCHOR_SALES}"
    assert all(abs(s["total"] - line_total(s["lines"])) < 0.01 for s in sales)
    assert all(s["customer_code"] for s in sales if s["payment_method"] == "credit")
    assert not any("tier" not in p["name"]["en"] for p in products if p["category_code"] == "cigarettes")
    cogs = defaultdict(float)
    for s in sales:
        for l in s["lines"]:
            cogs[l["category_code"]] += l["qty"] * l["unit_cost"]
    tot = sum(cogs.values())

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    counts = {n: write(n, d) for n, d in [
        ("categories", categories), ("products", products), ("price_events", events),
        ("stock_batches", batches), ("sales", sales), ("weekly_closings", closings),
        ("worker_ledgers", ledgers), ("credit_accounts", credit_docs)]}
    summary = {
        "seed": SEED, "generator_version": GENERATOR_VERSION, "counts": counts,
        "anchor_week_sales": anchor,
        "avg_receipt_egp": round(sum(s["total"] for s in sales) / len(sales), 2),
        "receipts_per_day": round(len(sales) / ((END - START).days + 1), 1),
        "cigarettes_cogs_share_pct": round(100 * cogs["cigarettes"] / tot, 2),
        "events_open": sum(e["status"] == "open" for e in events),
        "events_updated": sum(e["status"] == "updated" for e in events),
        "batches_returned": sum(b["status"] == "returned" for b in batches),
        "credit_sales": len(credit_sales),
        "hypotheses": "H1-H12, see Stage 3.3; every document has data_source=synthetic"}
    (OUT_DIR / "_manifest.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
