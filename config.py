import os
from pathlib import Path

BASE = Path(__file__).parent
XLSX_PATH = BASE / "data" / "market_data.xlsx"
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
DB_NAME = "ads3102"

WEEK_START = "2026-12-01"   # ASSUMED (A01)
WEEK_END = "2026-12-07"     # ASSUMED (A01)

# Pseudonyms only (rule 6). Never put real names here.
WORKERS = {"W01": "Mostafa Hamed", "W02": "Karim Sherif"}
REPS = {"REP_01": "Hany Said", "REP_02": "Tamer Fathy", "REP_03": "Sameh Ragab"}