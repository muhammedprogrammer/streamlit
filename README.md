# ADS3102: MongoDB database and dashboard for a grocery outlet

A student project for ADS3102. It takes a grocery outlet's paper records (one weekly closing page and the worker ledger), models them as a MongoDB database, generates a larger synthetic dataset calibrated to the real figures, and answers nine business questions with named aggregation pipelines and a Streamlit dashboard.

Every number on the dashboard comes from one named pipeline in `pipelines.py`, and the pipeline name is printed on the tab that shows it.

## What is in the repository

| File | What it does |
|---|---|
| `config.py` | Paths, database name, connection string, the assumed week |
| `schemas.py` | `$jsonSchema` validators for the collections, plus the rules a plain schema cannot express |
| `load_real.py` | Loads the owner's records from `data/market_data.xlsx` |
| `generate_synthetic.py` | Builds the synthetic dataset (seed 20261207), calibrated to the real anchors |
| `load_synthetic.py` | Loads `data/synthetic/*.jsonl`; idempotent, touches only `data_source: "synthetic"` |
| `pipelines.py` | One named aggregation pipeline per business question, each declaring the index it needs |
| `explain_runner.py` | Before/after index evidence: execution stats, wall-clock, and a result fingerprint |
| `show_results.py` | Prints the headline answer of each pipeline as a sanity check |
| `app.py` | The Streamlit dashboard |
| `data_dictionary.md` | Field-level dictionary with REAL / ASSUMED / SYNTHETIC / DERIVED badges |
| `data/items_list.csv` | Item catalogue with price references and source links |

## The nine business questions

1. Which items had a supplier cost increase, by how much, and are we still selling at the old price?
2. Which items sell fast with a small margin, which sit long with a bigger one, and which category gives the most gross margin?
3. Which items are about to run out, so they can be reordered before a customer asks?
4. Which goods are not moving or near expiry and should be exchanged with the company?
5. Who owes money on credit and for how long?
6. Does the weekly closing add up (sales vs cash, wallets and payments), and where is the difference?
7. How much did each worker take per week (cash loans, cigarettes, phone credit, unclear items)?
8. How much is paid to each rep or supplier, and what share goes to each category?
9. Which weekdays and hours are the busiest?

## Requirements

Python 3.9 or newer (the code uses `zoneinfo`). Then:

```
pip install -r requirements.txt
```

## Running it

The order matters: the synthetic load reads what the real load has already written, and the dashboard reads from the pipelines.

```
python load_real.py
python generate_synthetic.py
python load_synthetic.py
python show_results.py        # optional sanity check
python explain_runner.py      # optional: index evidence
streamlit run app.py
```

## Configuration

`MONGO_URI` is read from the environment and falls back to a local server, so the project runs on a laptop with nothing set up:

```python
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
```

To point at MongoDB Atlas, set it for the session. Never commit the connection string: it contains the password.

PowerShell:

```
$env:MONGO_URI="mongodb+srv://<user>:<password>@<cluster>/..."
```

macOS / Linux:

```
export MONGO_URI="mongodb+srv://<user>:<password>@<cluster>/..."
```

In Atlas, add your IP under Network Access first, otherwise the connection times out.

## Data

`data/market_data.xlsx` and `data/items_list.csv` are committed. The first is the owner's records transcribed into a spreadsheet and `load_real.py` needs it; the second is the item catalogue.

`data/synthetic/` is not committed. It is produced by `generate_synthetic.py` from a fixed seed (20261207), so anyone can rebuild it, and committing 17 MB of generated rows would only bloat the repository.

## Notes and assumptions

- The week is 2026-12-01 to 2026-12-07. The closing page does not state which week it covers, so this is recorded as an assumption (`period_status: "assumed"`) rather than presented as fact.
- Worker and rep names are pseudonyms.
- 10,220 EGP of the 65,510 EGP in weekly payments is written against reps with no category, and is left as `category_source: "unknown"` rather than guessed.
- Every synthetic document carries `data_source: "synthetic"`, so real and generated records are never mixed silently.
