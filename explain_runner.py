"""
explain_runner.py (Stage 5): evidence for the Query Layer.

For every pipeline in pipelines.py:
  1. drop all secondary indexes (clean slate)
  2. BEFORE: explain("executionStats") + median wall-clock of 5 runs + a fingerprint of the result
  3. create the index(es) that pipeline declares
  4. AFTER: the same measurements
  5. check that the result is identical before and after (an index must never change the answer)
At the end all indexes are created again, ready for the dashboard.

Outputs: data/explain/explain_results.csv, data/explain/<pipeline>_<before|after>.json (raw explain).
"""
import csv
import hashlib
import json
import statistics
import time

from pymongo import MongoClient

import config
import pipelines as P

OUT = config.BASE / "data" / "explain"
RUNS = 5


def drop_secondary(db):
    for name in db.list_collection_names():
        for idx in db[name].index_information():
            if idx != "_id_":
                db[name].drop_index(idx)


def find_values(obj, key):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key:
                yield v
            yield from find_values(v, key)
    elif isinstance(obj, list):
        for v in obj:
            yield from find_values(v, key)


def explain(db, p):
    return db.command({"explain": {"aggregate": p["collection"], "pipeline": p["pipeline"], "cursor": {}},
                       "verbosity": "executionStats"})


def summarize(e):
    cursor = next((s["$cursor"] for s in e.get("stages", []) if "$cursor" in s), e)
    plan = cursor.get("queryPlanner", {}).get("winningPlan", {})
    plan = plan.get("queryPlan", plan)
    stages = list(find_values(plan, "stage"))
    es = cursor.get("executionStats", {})
    return {
        "stage": "IXSCAN" if "IXSCAN" in stages else "COLLSCAN" if "COLLSCAN" in stages else "/".join(stages),
        "covered": "PROJECTION_COVERED" in stages,
        "index": next(iter(find_values(plan, "indexName")), None),
        "keys_examined": es.get("totalKeysExamined"), "docs_examined": es.get("totalDocsExamined"),
        "n_returned": es.get("nReturned"), "explain_ms": es.get("executionTimeMillis"),
        "lookup": sorted({f"{st.get('strategy')}/{st.get('indexName')}" for st in _lookup_stages(plan)})}


def _lookup_stages(plan):
    if isinstance(plan, dict):
        if plan.get("stage") == "EQ_LOOKUP":
            yield plan
        for v in plan.values():
            yield from _lookup_stages(v)
    elif isinstance(plan, list):
        for v in plan:
            yield from _lookup_stages(v)


def fingerprint(docs):
    return hashlib.md5(json.dumps(docs, default=str, sort_keys=True).encode()).hexdigest()[:10]


def measure(db, p):
    e = explain(db, p)
    run = lambda: list(db[p["collection"]].aggregate(p["pipeline"]))
    result = run()                                   # warm-up, also the result to fingerprint
    times = []
    for _ in range(RUNS):
        t = time.perf_counter()
        run()
        times.append((time.perf_counter() - t) * 1000)
    s = summarize(e)
    s.update(median_ms=round(statistics.median(times), 1), fingerprint=fingerprint(result))
    return s, e


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    db = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=3000)[config.DB_NAME]
    rows = []
    for name in P.PIPELINES:
        p = P.get(name)
        drop_secondary(db)
        before, e_before = measure(db, p)
        P.ensure_indexes(db, name)
        after, e_after = measure(db, p)
        for tag, e in (("before", e_before), ("after", e_after)):
            (OUT / f"{name}_{tag}.json").write_text(json.dumps(e, indent=1, default=str), encoding="utf-8")
        rows.append({
            "bq": p["bq"], "pipeline": name, "collection": p["collection"],
            "collection_docs": db[p["collection"]].estimated_document_count(),
            "index": ", ".join(i[2] for i in p["indexes"]),
            "stage_before": before["stage"], "stage_after": after["stage"] + (" (covered)" if after["covered"] else ""),
            "keys_before": before["keys_examined"], "keys_after": after["keys_examined"],
            "docs_before": before["docs_examined"], "docs_after": after["docs_examined"],
            "returned_before": before["n_returned"], "returned_after": after["n_returned"],
            "explain_ms_before": before["explain_ms"], "explain_ms_after": after["explain_ms"],
            "median_ms_before": before["median_ms"], "median_ms_after": after["median_ms"],
            "lookup_after": " ".join(after["lookup"]),
            "same_result": before["fingerprint"] == after["fingerprint"]})
    P.ensure_indexes(db)

    with open(OUT / "explain_results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    print(f"\n{'BQ':4}{'collection':16}{'docs':>7}  {'stage before -> after':28}{'docsExamined':>16}{'keys after':>11}"
          f"{'returned':>9}{'explain ms':>12}{'median ms (5 runs)':>20}  same")
    for r in rows:
        print(f"{r['bq']:4}{r['collection']:16}{r['collection_docs']:>7}  "
              f"{(r['stage_before'] + ' -> ' + r['stage_after']):28}"
              f"{str(r['docs_before']) + ' -> ' + str(r['docs_after']):>16}{r['keys_after']:>11}"
              f"{r['returned_after']:>9}{str(r['explain_ms_before']) + ' -> ' + str(r['explain_ms_after']):>12}"
              f"{str(r['median_ms_before']) + ' -> ' + str(r['median_ms_after']):>20}  {r['same_result']}")
    bad = [r["pipeline"] for r in rows if not r["same_result"]]
    print("\nALL RESULTS IDENTICAL BEFORE AND AFTER INDEXING" if not bad else f"\nRESULT CHANGED for: {bad}")
    print(f"files written to {OUT}")


if __name__ == "__main__":
    main()
