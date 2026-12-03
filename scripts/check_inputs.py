"""Download the two upstream inputs, verify them and report the counts cited by this project (D1).

Standard library only. Run from the repository root:
    python scripts/check_inputs.py
Downloads go to data/raw/ (ignored by Git). The report is written to docs/input_checks.txt.
"""

import csv
import hashlib
import io
import urllib.request
import zipfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

RISK_URL = ("https://github.com/pedroleite-code/olist-late-delivery-prediction/"
            "releases/download/v1.0/test_risk_scores.csv")
RISK_BYTES = 1_413_591
RISK_SHA256 = "cc80b93a219be8d43c47ceea08f2a9fa721a7e458e5d836c7681f4472c0219bf"

ORDERS_ZIP_URL = ("https://github.com/pedroleite-code/olist-logistics-analysis/"
                  "releases/download/v1.0/olist_processed_csv.zip")
ORDERS_ZIP_BYTES = 18_290_809
ORDERS_ZIP_SHA256 = "398cd4d4551c94f0b9bb49e9689ab20e80b3fdbc28959ef6eb9f2582607d7dec"

RAW = Path("data/raw")
REPORT = Path("docs/input_checks.txt")
FLAG_THRESHOLD = 0.9  # capacity rule: weekly_risk_percentile above 0.9 (D1)

lines = []


def report(text=""):
    print(text)
    lines.append(text)


def download(url, path, expected_bytes, expected_sha):
    """Download once, then verify size and SHA-256 every run."""
    if not path.exists():
        urllib.request.urlretrieve(url, path)
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    assert len(data) == expected_bytes, f"{path.name}: {len(data)} bytes, expected {expected_bytes}"
    assert sha == expected_sha, f"{path.name}: SHA-256 {sha} does not match"
    report(f"{path.name}: {len(data):,} bytes, SHA-256 {sha} (PASS)")
    return data


RAW.mkdir(parents=True, exist_ok=True)
report("Input checks for n8n-ops-alerts (D1)")
report()

# 1. Downloads and integrity
risk_bytes = download(RISK_URL, RAW / "test_risk_scores.csv", RISK_BYTES, RISK_SHA256)
zip_bytes = download(ORDERS_ZIP_URL, RAW / "olist_processed_csv.zip", ORDERS_ZIP_BYTES, ORDERS_ZIP_SHA256)

risk = list(csv.DictReader(io.StringIO(risk_bytes.decode("utf-8-sig"))))
with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
    orders_text = z.read("orders.csv").decode("utf-8-sig")
orders = {row["order_id"]: row for row in csv.DictReader(io.StringIO(orders_text))}

# 2. Risk file structure
report()
report(f"Risk file rows: {len(risk):,}")
report(f"Risk file columns: {', '.join(risk[0].keys())}")
ids = [r["order_id"] for r in risk]
assert len(set(ids)) == len(ids), "order_id is not unique in the risk file"
report("order_id unique in the risk file: PASS")
report(f"Purchases from {min(r['purchase_ts'] for r in risk)} to {max(r['purchase_ts'] for r in risk)}")
report(f"Fixed-cutoff notices (notified_fixed_cutoff = True): {sum(r['notified_fixed_cutoff'] == 'True' for r in risk):,}")

# 3. Join with the upstream orders table
matched = [orders.get(i) for i in ids]
n_matched = sum(m is not None for m in matched)
n_delivered = sum(m is not None and m["delivered_ts"] != "" for m in matched)
same_state = sum(m is not None and m["customer_state"] == r["customer_state"] for m, r in zip(matched, risk))
report()
report(f"Orders matched in orders.csv by order_id: {n_matched:,} of {len(risk):,}")
report(f"Matched orders with a delivery time: {n_delivered:,}")
report(f"Matched orders with the same customer_state in both files: {same_state:,}")

# 4. Flow A: weeks and flagged orders
weeks = Counter(r["purchase_week"] for r in risk)
flagged = Counter(r["purchase_week"] for r in risk if float(r["weekly_risk_percentile"]) > FLAG_THRESHOLD)
report()
report(f"Purchase weeks (Monday of the week): {len(weeks)}")
report("week        orders  flagged")
for w in sorted(weeks):
    report(f"{w}  {weeks[w]:6,}  {flagged[w]:7,}")
report(f"Total       {sum(weeks.values()):6,}  {sum(flagged.values()):7,}")

# 5. Flagged orders already delivered when flow A runs (Monday after the purchase week)
early = []
for r, m in zip(risk, matched):
    if float(r["weekly_risk_percentile"]) > FLAG_THRESHOLD and m and m["delivered_ts"]:
        run_day = datetime.strptime(r["purchase_week"], "%Y-%m-%d") + timedelta(days=7)
        if datetime.strptime(m["delivered_ts"], "%Y-%m-%d %H:%M:%S") < run_day:
            early.append(m)
report()
report(f"Flagged orders delivered before the Monday after their purchase week: {len(early):,}")
report(f"Of these, late (is_late = True in orders.csv): {sum(m['is_late'] == 'True' for m in early):,}")

# 6. Flow B: delivery days for the replay
days = Counter(m["delivered_ts"][:10] for m in matched if m and m["delivered_ts"])
report()
report(f"Distinct delivery days (one webhook call each): {len(days)}")
report(f"Deliveries from {min(days)} to {max(days)}; largest day: {max(days.values()):,} deliveries")

REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"\nReport written to {REPORT}")
