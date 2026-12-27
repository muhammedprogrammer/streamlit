"""
app.py (Stage 6): Streamlit dashboard. Every chart, table and number below is computed from the
output of one named pipeline in pipelines.py; the pipeline name is printed on every tab.
Run:  streamlit run app.py
"""
import json
import os

import altair as alt
import pandas as pd
import streamlit as st
from pymongo import MongoClient

import config
import pipelines as P

st.set_page_config(page_title="Business Questions - Daman outlet", layout="wide")

BADGE_COLOR = {"REAL": "#1b7f3b", "ASSUMED": "#b26a00", "SYNTHETIC": "#2b5fa8"}
SRC_SCALE = alt.Scale(domain=["real", "synthetic"], range=["#1b7f3b", "#2b5fa8"])
FEEDBACK_FILE = config.BASE / "data" / "owner_feedback.json"
DAYS = {1: "Mon", 2: "Tue", 3: "Wed", 4: "Thu", 5: "Fri", 6: "Sat", 7: "Sun"}


# ------------------------------------------------------------------ helpers
@st.cache_resource
def get_db():
    uri = os.environ.get("MONGO_URI", config.MONGO_URI)
    db = MongoClient(uri, serverSelectionTimeoutMS=4000)[os.environ.get("DB_NAME", config.DB_NAME)]
    db.command("ping")
    try:
        P.ensure_indexes(db)
    except Exception:       # read-only account: the dashboard still works, just without creating indexes
        pass
    return db


@st.cache_data(ttl=900, show_spinner="Running the aggregation pipeline...")
def fetch(name, params=()):
    return P.run(get_db(), name, **dict(params))


def badges(*kinds):
    st.markdown(" ".join(
        f'<span style="background:{BADGE_COLOR[k]};color:white;padding:2px 10px;border-radius:10px;'
        f'font-size:0.8rem;margin-right:6px">{k}</span>' for k in kinds), unsafe_allow_html=True)


def header(bq, en, ar, owner_tag, kinds, pipeline, note=None):
    st.subheader(f"{bq}: {en}")
    st.markdown(f'<div dir="rtl" style="font-size:1.15rem">{ar}</div>', unsafe_allow_html=True)
    st.caption(f"Question provenance: {owner_tag}  |  Computed by pipeline: `{pipeline}`")
    badges(*kinds)
    if note:
        st.info(note)


def show_df(df):
    try:
        st.dataframe(df, hide_index=True, width="stretch")
    except TypeError:
        st.dataframe(df, hide_index=True, use_container_width=True)


def show_chart(chart):
    try:
        st.altair_chart(chart, width="stretch")
    except TypeError:
        st.altair_chart(chart, use_container_width=True)


def dates(df, *cols):
    for c in cols:
        if c in df:
            df[c] = pd.to_datetime(df[c]).dt.strftime("%Y-%m-%d")
    return df


def egp(x):
    return f"{x:,.0f} EGP"


# --------------------------------------------------------------------- start
try:
    get_db()
except Exception as exc:
    st.error(f"Cannot reach MongoDB ({exc}). Start mongod, load the data (see README steps) and reload.")
    st.stop()

st.title("منفذ ضمان - Business Questions Dashboard")
st.caption("A student project: a MongoDB database and nine aggregation pipelines that answer the shop's questions.")

tabs = st.tabs(["Start", "BQ1 Prices", "BQ2 Margin", "BQ3 Running out", "BQ4 Exchange", "BQ5 Credit",
                "BQ6 Closing", "BQ7 Workers", "BQ8 Suppliers", "BQ9 Busy times", "Owner feedback & limits"])

# --------------------------------------------------------------------- Start
with tabs[0]:
    st.markdown("### How to read this dashboard")
    st.markdown("Every card carries a badge that says where its data comes from:")
    badges("REAL")
    st.markdown("copied from the owner's own records (one closing page and one worker ledger).")
    badges("ASSUMED")
    st.markdown("a decision of mine about something the records do not say (for example, that the closing page covers one week).")
    badges("SYNTHETIC")
    st.markdown("produced by a seeded generator and calibrated to the real totals. It shows that the pipeline works; "
                "it does **not** describe the shop.")
    st.markdown("### The nine questions")
    st.markdown(
        "| # | Question | Where the question comes from |\n|---|---|---|\n"
        "| BQ1 | Which supplier cost increases are we still selling at the old price? | OWNER-STATED (first part); the rest derived |\n"
        "| BQ2 | Fast items with small margin vs slow items with bigger margin; best category | DERIVED from his pricing explanation |\n"
        "| BQ3 | Which items are about to run out? | OWNER-AGREED when prompted |\n"
        "| BQ4 | Which goods are not moving or near expiry? | OWNER-AGREED when prompted |\n"
        "| BQ5 | Who owes money on credit, and for how long? | DERIVED |\n"
        "| BQ6 | Does the weekly closing add up? | DERIVED |\n"
        "| BQ7 | How much does each worker take per week? | DERIVED |\n"
        "| BQ8 | How much is paid to each rep and category? | DERIVED |\n"
        "| BQ9 | Which weekdays and hours are busiest? | OWNER-AGREED when prompted |")
    st.caption("Provenance labels are from the requirements stage; only BQ1's first sentence is in the owner's own words.")

# ----------------------------------------------------------------------- BQ1
with tabs[1]:
    header("BQ1", "Which items had a supplier cost increase, by how much, and are we still selling at the old price?",
           "الأسعار بتيجي بتزيد مرة واحدة ويقولك تبيعها بنفس السعر والزبون ميوافقش. أنهي أصناف زادت من المورد، زادت قد إيه، وأنا لسه ببيعها بالسعر القديم؟",
           "OWNER-STATED (first sentence), rest DERIVED", ["SYNTHETIC"], "bq1_cost_increases")
    df = pd.DataFrame(fetch("bq1_cost_increases"))
    old = df[df["still_selling_at_old_price"]]
    c = st.columns(4)
    c[0].metric("Cost increases (12 months)", len(df))
    c[1].metric("Still sold at the old price", len(old))
    c[2].metric("Average increase of those", f"{old['pct_change'].mean():.1f}%" if len(old) else "-")
    c[3].metric("Worst margin per unit", f"{old['margin_if_price_unchanged'].min():.1f} EGP" if len(old) else "-")
    st.markdown("**Items still sold at the old price** (margin per unit if the price stays unchanged; negative = selling below cost)")
    show_df(dates(old[["product_name", "supplier_code", "effective_date", "pct_change", "old_cost", "new_cost",
                       "sell_price_at_event", "margin_if_price_unchanged", "days_open"]].copy(), "effective_date"))
    upd = df[df["status"] == "updated"]
    if len(upd):
        st.markdown("**How long it took to change the sell price** (events already repriced)")
        show_chart(alt.Chart(upd).mark_bar().encode(
            alt.X("days_to_reprice:Q", bin=alt.Bin(step=7), title="Days until the sell price changed"),
            alt.Y("count()", title="Number of increases")).properties(height=250))

# ----------------------------------------------------------------------- BQ2
with tabs[2]:
    header("BQ2", "Which items sell fast with a small margin, which sit long with a bigger one, and which category gives the most gross margin?",
           "إيه الأصناف اللي بتتباع بسرعة وربحها صغير، واللي بتقعد كتير وربحها أكبر، وأنهي قسم بيجيب أكبر ربح؟",
           "DERIVED", ["SYNTHETIC"], "bq2_speed_vs_margin",
           "Speed = rank by units sold in the last 91 days, split in thirds. Gross margin = price minus cost of goods "
           "(rent, electricity, wages and spoilage are not included).")
    res = fetch("bq2_speed_vs_margin")[0]
    prod, cat = pd.DataFrame(res["products"]), pd.DataFrame(res["categories"])
    top = cat.iloc[0]
    c = st.columns(3)
    c[0].metric("Category with most gross margin", top["_id"])
    c[1].metric("Its gross margin (91 days)", egp(top["gross_margin"]))
    c[2].metric("Its margin on sales", f"{top['margin_pct']:.1f}%")
    show_chart(alt.Chart(cat).mark_bar().encode(
        x=alt.X("gross_margin:Q", title="Gross margin, last 91 days (EGP)"),
        y=alt.Y("_id:N", sort="-x", title="Category"),
        tooltip=["_id", alt.Tooltip("gross_margin:Q", format=",.0f"), alt.Tooltip("margin_pct:Q", format=".1f")]).properties(height=320))
    st.markdown("**Units sold against margin per unit** (each dot is a product)")
    show_chart(alt.Chart(prod).mark_circle(size=70).encode(
        x=alt.X("units:Q", scale=alt.Scale(type="log"), title="Units sold (log scale)"),
        y=alt.Y("margin_per_unit:Q", title="Margin per unit (EGP)"),
        color=alt.Color("speed:N", sort=["fast", "medium", "slow"]),
        tooltip=["name", "category", "units", alt.Tooltip("margin_per_unit:Q", format=".2f"), "speed"]).properties(height=380))
    a, b = st.columns(2)
    cols = ["name", "units", "margin_per_unit", "gross_margin"]
    a.markdown("**Fast sellers, smallest margin per unit**")
    with a:
        show_df(prod[prod["speed"] == "fast"].sort_values("units", ascending=False).head(8)[cols].round(2))
    b.markdown("**Slow sellers, biggest margin per unit**")
    with b:
        show_df(prod[prod["speed"] == "slow"].sort_values("margin_per_unit", ascending=False).head(8)[cols].round(2))

# ----------------------------------------------------------------------- BQ3
with tabs[3]:
    header("BQ3", "Which items are about to run out so I can reorder before the customer asks?",
           "إيه الأصناف اللي قربت تخلص عشان أطلبها قبل ما الزبون يسأل؟",
           "OWNER-AGREED (prompted)", ["SYNTHETIC"], "bq3_running_out",
           "Days of cover = units in stock / average daily sales of the last 14 days.")
    cover = st.slider("Warn when stock covers at most this many days", 1, 7, 3, key="bq3_cover")
    df = pd.DataFrame(fetch("bq3_running_out", (("cover_days", cover),)))
    c = st.columns(2)
    c[0].metric("Items to reorder", len(df))
    c[1].metric("Already at zero stock", int((df["on_hand"] == 0).sum()) if len(df) else 0)
    if len(df):
        show_chart(alt.Chart(df).mark_bar().encode(
            x=alt.X("days_of_cover:Q", title="Days of cover"), y=alt.Y("name:N", sort="x", title=None),
            tooltip=["name", "on_hand", alt.Tooltip("daily_rate:Q", format=".2f"), alt.Tooltip("days_of_cover:Q", format=".1f")]).properties(height=max(120, 32 * len(df))))
        show_df(df[["name", "daily_rate", "on_hand", "days_of_cover"]].round(2))
    else:
        st.success("Nothing is about to run out at this setting.")

# ----------------------------------------------------------------------- BQ4
with tabs[4]:
    header("BQ4", "Which goods are not moving or near expiry and should be exchanged with the company?",
           "إيه البضاعة اللي واقفة ومش بتتحرك أو قربت تنتهي صلاحيتها وأرجعها للشركة تبدلها؟",
           "OWNER-AGREED (prompted)", ["SYNTHETIC"], "bq4_exchange_candidates")
    a, b = st.columns(2)
    expiry = a.slider("Near expiry: within this many days", 7, 60, 30, key="bq4_expiry")
    idle = b.slider("Not moving: no sale in this many days", 14, 60, 30, key="bq4_idle")
    df = pd.DataFrame(fetch("bq4_exchange_candidates", (("expiry_days", expiry), ("idle_days", idle))))
    c = st.columns(3)
    c[0].metric("Products to check", len(df))
    c[1].metric("Stock value at cost", egp(df["stock_value_at_cost"].sum()) if len(df) else "0 EGP")
    c[2].metric("Near expiry", int(df["reason"].str.contains("expir").sum()) if len(df) else 0)
    if len(df):
        by = df.groupby("reason", as_index=False)["stock_value_at_cost"].sum()
        show_chart(alt.Chart(by).mark_bar().encode(
            x=alt.X("stock_value_at_cost:Q", title="Stock value at cost (EGP)"), y=alt.Y("reason:N", sort="-x", title=None)).properties(height=160))
        show_df(df[["name", "reason", "on_hand", "stock_value_at_cost", "days_to_expiry", "supplier_code"]].round(1))

# ----------------------------------------------------------------------- BQ5
with tabs[5]:
    header("BQ5", "Who owes money on credit and for how long?", "مين عليه فلوس شكك دين ومن إمتى؟",
           "DERIVED", ["SYNTHETIC"], "bq5_credit_owed",
           "Credit customers are codes only (no names). The owner says credit is rare and only for people he knows.")
    df = pd.DataFrame(fetch("bq5_credit_owed"))
    if len(df):
        c = st.columns(3)
        c[0].metric("Customers who owe", len(df))
        c[1].metric("Total owed", egp(df["balance"].sum()))
        c[2].metric("Oldest open charge", f"{int(df['days_open'].max())} days")
        show_chart(alt.Chart(df).mark_bar().encode(
            x=alt.X("balance:Q", title="Balance owed (EGP)"), y=alt.Y("customer:N", sort="-x", title=None),
            color=alt.Color("age_bucket:N", sort=["0-30 days", "31-60 days", "over 60 days"], title="Age of oldest charge"),
            tooltip=["customer", "balance", "days_open"]).properties(height=240))
        show_df(dates(df[["customer", "balance", "oldest_open_charge_date", "days_open", "age_bucket",
                          "charges_total", "payments_total", "last_payment_date"]].copy(), "oldest_open_charge_date", "last_payment_date"))
    else:
        st.success("Nobody owes money.")

# ----------------------------------------------------------------------- BQ6
with tabs[6]:
    header("BQ6", "Does the weekly closing add up (sales vs cash, wallets and payments), and where is the difference?",
           "حساب الأسبوع مظبوط؟ المبيعات بتساوي الفلوس اللي في الدرج والمحافظ والمدفوعات؟ والفرق فين؟",
           "DERIVED", ["REAL", "SYNTHETIC", "ASSUMED"], "bq6_weekly_reconciliation",
           "Only the week of 2026-12-01 is REAL (its week is ASSUMED to be 1-7 Dec). The other weeks are synthetic; their small "
           "discrepancies are planted. All differences are recomputed from the raw fields, not read from stored totals.")
    weeks = st.slider("Weeks to show", 8, 52, 26, key="bq6_weeks")
    df = pd.DataFrame(fetch("bq6_weekly_reconciliation", (("weeks", weeks),)))
    real = df[df["data_source"] == "real"]
    if len(real):
        r = real.iloc[0]
        st.markdown("**The real week**")
        c = st.columns(5)
        c[0].metric("Sales written", egp(r["sales"]))
        c[1].metric("Cash + wallets vs current balance", f"{r['channels_diff']:+,.0f}")
        c[2].metric("Balance difference", f"{r['balance_diff']:+,.0f}")
        c[3].metric("Payment lines vs purchases written", f"{r['purchases_gap']:+,.0f} EGP")
        c[4].metric("Gap as share of payment lines", f"{r['gap_pct']:.1f}%")
        st.warning("The nine payment lines add up to more than the purchases total written on the page. "
                   "The cause is unknown; this is a question for the owner, not a conclusion.")
    c = st.columns(2)
    c[0].metric("Weeks needing attention", f"{int(df['needs_attention'].sum())} of {len(df)}")
    c[1].metric("Stored totals equal recomputed totals", "all weeks" if df["stored_matches_recomputed"].all() else "NOT ALL")
    d2 = df.assign(week_start=pd.to_datetime(df["week_start"]))
    enc = dict(x=alt.X("week_start:T", title="Week"), y=alt.Y("gap_pct:Q", title="Payment-line gap (% of lines)"),
               tooltip=["week_start:T", "gap_pct", "balance_diff", "purchases_gap"])
    line = alt.Chart(d2).mark_line(point=True).encode(color=alt.Color("data_source:N", scale=SRC_SCALE), **enc)
    real_pt = alt.Chart(d2[d2["data_source"] == "real"]).mark_point(size=320, filled=True, color="#1b7f3b").encode(**enc)
    show_chart((line + real_pt).properties(height=280))
    st.markdown("**Weeks that need attention**")
    show_df(dates(df[df["needs_attention"]][["week_start", "data_source", "sales", "channels_diff", "balance_diff",
                                             "deducted_diff", "purchases_gap", "gap_pct"]].copy(), "week_start").round(1))

# ----------------------------------------------------------------------- BQ7
with tabs[7]:
    header("BQ7", "How much did each worker take per week (cash loans, cigarettes, phone credit, unclear items)?",
           "كل عامل سحب قد إيه في الأسبوع (سلف، سجاير، كروت شحن، حاجات مش واضحة)؟",
           "DERIVED", ["REAL", "SYNTHETIC", "ASSUMED"], "bq7_worker_spending",
           "Workers are codes W01 and W02. 'Unclear' items are kept with their original text and never guessed.")
    scope = st.radio("Show", ["The real week only", "Last 26 weeks (real + synthetic)"], horizontal=True, key="bq7_scope")
    params = (("data_source", "real"),) if scope.startswith("The real") else ()
    res = fetch("bq7_worker_spending", params)[0]
    weekly, by = pd.DataFrame(res["weekly"]), pd.DataFrame(res["by_worker"])
    c = st.columns(len(by))
    for i, (_, w) in enumerate(by.iterrows()):
        c[i].metric(f"{w['_id']}: average per week", egp(w["avg_per_week"]))
        c[i].caption(f"{w['unclear_share_pct']:.0f}% of it is written as unclear")
    cats = ["cash_loan", "cigarettes", "phone_credit", "cleaning_supplies", "unclear"]
    long = weekly.melt(id_vars=["week_start", "worker", "data_source"], value_vars=cats, var_name="category", value_name="EGP")
    long["week"] = pd.to_datetime(long["week_start"]).dt.strftime("%Y-%m-%d")
    show_chart(alt.Chart(long).mark_bar().encode(
        x=alt.X("week:O", title="Week starting", axis=alt.Axis(labelAngle=-45)), y=alt.Y("EGP:Q", title="EGP"),
        color=alt.Color("category:N", title="Category"), column=alt.Column("worker:N", title=None),
        tooltip=["week", "worker", "category", "EGP"]).properties(height=280, width=380))
    show_df(by.rename(columns={"_id": "worker"}).round(1))

# ----------------------------------------------------------------------- BQ8
with tabs[8]:
    header("BQ8", "How much is paid to each rep or supplier, and what share goes to each category?",
           "بدفع لكل مندوب ومورد كام، وكل قسم (زي السجاير) واخد كام من اللي بدفعه؟",
           "DERIVED", ["REAL", "SYNTHETIC", "ASSUMED"], "bq8_payments_by_payee",
           "In the real week, three rep lines have no category on the page, so they are shown as 'unassigned' and not guessed. "
           "Placing one brand line under dairy is an assumption.")
    scope = st.radio("Show", ["The real week only", "Last 13 weeks (real + synthetic)"], horizontal=True, key="bq8_scope")
    params = (("data_source", "real"),) if scope.startswith("The real") else ()
    res = fetch("bq8_payments_by_payee", params)[0]
    payee, cat = pd.DataFrame(res["by_payee"]), pd.DataFrame(res["by_category"])
    payee["payee"] = payee["_id"].apply(lambda x: x["label"])
    payee["type"] = payee["_id"].apply(lambda x: x["type"])
    un = cat[cat["_id"] == "unassigned"]["share_pct"]
    c = st.columns(3)
    c[0].metric("Total paid", egp(cat["amount"].sum()))
    c[1].metric("Largest category", f"{cat.iloc[0]['_id']} ({cat.iloc[0]['share_pct']:.1f}%)")
    c[2].metric("Category unknown", f"{un.iloc[0]:.1f}%" if len(un) else "0%")
    a, b = st.columns(2)
    with a:
        st.markdown("**Share by category**")
        show_chart(alt.Chart(cat).mark_bar().encode(
            x=alt.X("share_pct:Q", title="Share of payments (%)"), y=alt.Y("_id:N", sort="-x", title=None),
            tooltip=["_id", "amount", alt.Tooltip("share_pct:Q", format=".1f")]).properties(height=280))
    with b:
        st.markdown("**Amount by payee**")
        show_chart(alt.Chart(payee).mark_bar().encode(
            x=alt.X("amount:Q", title="EGP"), y=alt.Y("payee:N", sort="-x", title=None), color="type:N",
            tooltip=["payee", "type", "amount", alt.Tooltip("share_pct:Q", format=".1f")]).properties(height=280))
    show_df(payee[["payee", "type", "category", "amount", "share_pct"]].round(1))

# ----------------------------------------------------------------------- BQ9
with tabs[9]:
    header("BQ9", "Which weekdays and hours are the busiest?", "إيه الأيام والساعات الأزحم في الأسبوع؟",
           "OWNER-AGREED (prompted)", ["SYNTHETIC"], "bq9_busy_times",
           "The pattern here was planted in the data generator (hypothesis H4), so the pipeline can only find what was put in. "
           "The owner has not told us his busy times.")
    df = pd.DataFrame(fetch("bq9_busy_times"))
    df["day"] = df["weekday"].map(DAYS)
    by_day = df.groupby(["weekday", "day"], as_index=False)["receipts"].sum().sort_values("receipts", ascending=False)
    by_hour = df.groupby("hour", as_index=False)["receipts"].sum().sort_values("receipts", ascending=False)
    c = st.columns(3)
    c[0].metric("Busiest weekday", by_day.iloc[0]["day"])
    c[1].metric("Quietest weekday", by_day.iloc[-1]["day"])
    c[2].metric("Busiest hour", f"{int(by_hour.iloc[0]['hour'])}:00")
    show_chart(alt.Chart(df).mark_rect().encode(
        x=alt.X("hour:O", title="Hour of day (Cairo time)"), y=alt.Y("day:N", sort=list(DAYS.values()), title=None),
        color=alt.Color("avg_receipts_per_week:Q", title="Receipts per week"),
        tooltip=["day", "hour", alt.Tooltip("avg_receipts_per_week:Q", format=".1f"), alt.Tooltip("revenue:Q", format=",.0f")]).properties(height=320))

# ------------------------------------------------------------------ feedback
with tabs[10]:
    st.subheader("Owner feedback")
    data = None
    if FEEDBACK_FILE.exists():
        try:
            data = json.loads(FEEDBACK_FILE.read_text(encoding="utf-8"))
        except Exception:
            st.error("data/owner_feedback.json exists but is not valid JSON.")
    if data and data.get("feedback"):
        st.success("Feedback recorded from the owner, in his own words:")
        for f in data["feedback"]:
            st.markdown(f"**{f.get('date', '')}** ({f.get('channel', '')})")
            st.markdown(f'<div dir="rtl">{f.get("verbatim", "")}</div>', unsafe_allow_html=True)
            if f.get("english"):
                st.caption(f"English: {f['english']}")
    else:
        st.info("No owner feedback has been recorded yet. This tab shows only what the owner actually said; nothing is written here "
                "unless it comes from the feedback log.")
    if data and data.get("attempts"):
        st.markdown("**Attempts to collect feedback**")
        show_df(pd.DataFrame(data["attempts"]))
    st.subheader("What this dashboard can and cannot tell you")
    st.markdown(
        "- **REAL:** one closing page (BQ6, BQ8) and one worker ledger (BQ7). The period of the page is *assumed* to be 1-7 Dec 2026.\n"
        "- **SYNTHETIC:** all items, prices, costs, receipts, stock, expiry dates, credit and price changes. They are generated, "
        "calibrated to the real weekly sales (47,770 EGP), the real payment mix and the real cigarette share. "
        "Patterns such as the busy days, the low cigarette margin and the supplier price rises are hypotheses I chose, "
        "so the dashboard shows they can be *detected*, not that they are *true* for the shop.\n"
        "- **Unexplained:** the real week's payment lines exceed the purchases written by 29,800 EGP, and 23.9% of worker spending is unclear.\n"
        "- **Single interview, no second visit** before this version; the owner was not part of choosing the charts.")
