"""Replay the real delivery events of the risk-file orders to the flow B webhook (D5).

Standard library only. Run from the repository root:
    python scripts/replay_deliveries.py --dry-run        # build every payload, print counts, no calls
    python scripts/replay_deliveries.py --test --day-index 1
                                                         # one call to the n8n test URL, separate test log
    python scripts/replay_deliveries.py --days 1         # next pending day to the production URL
    python scripts/replay_deliveries.py                  # every pending day, in date order

The webhook URL and the token are read from .env (N8N_FLOW_B_WEBHOOK_URL, N8N_FLOW_B_TOKEN).
Accepted days are logged in data/flow_b/replay_log.csv (ignored by Git) and skipped on the next run.
The totals of the log are compared with docs/input_checks.txt in docs/replay_summary.txt.
"""

import argparse
import csv
import hashlib
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections import defaultdict
from pathlib import Path

# Inputs, verified as in scripts/check_inputs.py (D1)
RISK_PATH = Path("data/raw/test_risk_scores.csv")
RISK_BYTES = 1_413_591
RISK_SHA256 = "cc80b93a219be8d43c47ceea08f2a9fa721a7e458e5d836c7681f4472c0219bf"
ORDERS_ZIP_PATH = Path("data/raw/olist_processed_csv.zip")
ORDERS_ZIP_BYTES = 18_290_809
ORDERS_ZIP_SHA256 = "398cd4d4551c94f0b9bb49e9689ab20e80b3fdbc28959ef6eb9f2582607d7dec"

# Expected totals, copied from docs/input_checks.txt
EXPECTED = {
    "orders replayed": 12_507,
    "delivery days": 78,
    "first delivery day": "2018-07-03",
    "last delivery day": "2018-10-02",
    "largest day (deliveries)": 445,
}

LOG = Path("data/flow_b/replay_log.csv")
TEST_LOG = Path("data/flow_b/test_log.csv")
SUMMARY = Path("docs/replay_summary.txt")
LOG_FIELDS = ["day_index", "delivery_day", "order_id", "delivered_ts", "survey_at", "execution_id"]
TOKEN_HEADER = "X-Flow-B-Token"  # must match the header name in the n8n Header Auth credential
TIMEOUT_S = 120


def read_env(path=Path(".env")):
    """Read KEY=VALUE lines from .env; variables already set in the environment win."""
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():  # utf-8-sig drops a BOM if an editor added one
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    values.update({k: v for k, v in os.environ.items() if k.startswith("N8N_")})
    return values


def verify(path, expected_bytes, expected_sha):
    """Return the file bytes after checking size and SHA-256 (run check_inputs.py first)."""
    if not path.exists():
        sys.exit(f"{path} not found: run python scripts/check_inputs.py first")
    data = path.read_bytes()
    assert len(data) == expected_bytes, f"{path.name}: {len(data)} bytes, expected {expected_bytes}"
    assert hashlib.sha256(data).hexdigest() == expected_sha, f"{path.name}: SHA-256 does not match"
    return data


def build_days():
    """Group the risk-file orders by their real delivery date, in date order.

    Returns a list of (delivery_day, deliveries); each delivery has only order_id and delivered_ts (D5).
    """
    risk_bytes = verify(RISK_PATH, RISK_BYTES, RISK_SHA256)
    zip_bytes = verify(ORDERS_ZIP_PATH, ORDERS_ZIP_BYTES, ORDERS_ZIP_SHA256)
    risk_ids = [row["order_id"] for row in csv.DictReader(io.StringIO(risk_bytes.decode("utf-8-sig")))]
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        orders_text = z.read("orders.csv").decode("utf-8-sig")
    delivered = {row["order_id"]: row["delivered_ts"] for row in csv.DictReader(io.StringIO(orders_text))}

    by_day = defaultdict(list)
    for order_id in risk_ids:
        ts = delivered.get(order_id, "")
        assert ts, f"order {order_id} has no delivery time in orders.csv"
        by_day[ts[:10]].append({"order_id": order_id, "delivered_ts": ts})
    # Within a day, deliveries go in time order (order_id breaks ties, so the payload is reproducible).
    return [(day, sorted(by_day[day], key=lambda d: (d["delivered_ts"], d["order_id"])))
            for day in sorted(by_day)]


def totals(days):
    """The figures compared with EXPECTED, from a list of (day, deliveries)."""
    return {
        "orders replayed": sum(len(d) for _, d in days),
        "delivery days": len(days),
        "first delivery day": days[0][0] if days else "-",
        "last delivery day": days[-1][0] if days else "-",
        "largest day (deliveries)": max((len(d) for _, d in days), default=0),
    }


def read_log(path):
    """Rows of a log file grouped by delivery day (empty if the file does not exist)."""
    logged = defaultdict(list)
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                logged[row["delivery_day"]].append(row)
    return logged


def append_log(path, rows):
    new_file = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new_file:
            writer.writeheader()
        writer.writerows(rows)


def post(url, token, payload):
    """POST the payload as JSON; return (HTTP status, parsed response)."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", TOKEN_HEADER: token},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            status, body = response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:  # 4xx and 5xx still carry a body worth showing
        status, body = error.code, error.read().decode("utf-8", errors="replace")
    try:
        return status, json.loads(body)
    except json.JSONDecodeError:
        return status, {"status": "unreadable response", "body": body[:500]}


def check_response(status, response, day, deliveries):
    """Return None if the flow accepted this day exactly as sent, else the problem found."""
    if status != 200 or response.get("status") != "accepted":
        return f"HTTP {status}, response: {json.dumps(response)[:500]}"
    if response.get("delivery_day") != day:
        return f"response is for day {response.get('delivery_day')}, not {day}"
    surveys = response.get("surveys") or []
    sent = {d["order_id"]: d["delivered_ts"] for d in deliveries}
    returned = {s.get("order_id"): s for s in surveys}
    if len(surveys) != len(sent) or set(returned) != set(sent):
        return f"{len(surveys)} surveys returned for {len(sent)} deliveries sent"
    wrong = [i for i, s in returned.items()
             if s.get("delivered_ts") != sent[i] or s.get("survey_at") != sent[i]]
    if wrong:
        return f"survey_at or delivered_ts differs from the payload for {len(wrong)} orders"
    return None


def write_summary(days, logged):
    """Compare the logged totals with the source and with docs/input_checks.txt."""
    logged_days = [(day, logged[day]) for day, _ in days if day in logged]
    source, log = totals(days), totals(logged_days)
    complete = len(logged_days) == len(days)
    lines = ["Flow B replay summary (D5)", "",
             f"{'figure':<26}{'expected':>12}{'source':>12}{'log':>12}  status"]
    for key, expected in EXPECTED.items():
        if expected == source[key] == log[key]:
            status = "PASS"
        elif expected == source[key] and not complete:
            status = "PENDING"  # the source is right; the log is still missing days
        else:
            status = "FAIL"
        lines.append(f"{key:<26}{expected:>12}{source[key]:>12}{log[key]:>12}  {status}")
    execution_ids = {row["execution_id"] for rows in logged.values() for row in rows}
    lines += ["", f"Distinct n8n executions in the log: {len(execution_ids)}",
              f"Replay complete: {'yes' if complete else 'no'}"]
    SUMMARY.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nSummary written to {SUMMARY}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="build the payloads and print counts; no calls")
    parser.add_argument("--days", type=int, help="send only the next N pending days")
    parser.add_argument("--test", action="store_true",
                        help="send one day to the n8n test URL (/webhook-test/); written to a separate test log")
    parser.add_argument("--day-index", type=int, default=1, help="day sent by --test (1 = first delivery day)")
    parser.add_argument("--sleep", type=float, default=1.0, help="seconds between calls (default 1)")
    args = parser.parse_args()

    days = build_days()
    n_days = len(days)
    payloads = [{"day_index": i + 1, "n_days": n_days, "delivery_day": day, "deliveries": deliveries}
                for i, (day, deliveries) in enumerate(days)]

    if args.dry_run:
        for key, value in totals(days).items():
            status = "PASS" if EXPECTED[key] == value else "FAIL"
            print(f"{key:<26}{value:>12}  expected {EXPECTED[key]}  {status}")
        largest = max(payloads, key=lambda p: len(p["deliveries"]))
        print(f"Largest payload: {largest['delivery_day']}, {len(json.dumps(largest).encode('utf-8')):,} bytes")
        print("Example payload (first day, first two deliveries):")
        print(json.dumps({**payloads[0], "deliveries": payloads[0]["deliveries"][:2]}, indent=2))
        return

    env = read_env()
    url, token = env.get("N8N_FLOW_B_WEBHOOK_URL", ""), env.get("N8N_FLOW_B_TOKEN", "")
    if not url or not token:
        sys.exit("Set N8N_FLOW_B_WEBHOOK_URL and N8N_FLOW_B_TOKEN in .env")

    if args.test:
        if "/webhook/" not in url:
            sys.exit("N8N_FLOW_B_WEBHOOK_URL must be the production URL (it contains /webhook/)")
        if not 1 <= args.day_index <= n_days:
            sys.exit(f"--day-index must be between 1 and {n_days}")
        selected, log_path, test_url = [payloads[args.day_index - 1]], TEST_LOG, url.replace("/webhook/", "/webhook-test/")
    else:
        logged = read_log(LOG)
        pending = [p for p in payloads if p["delivery_day"] not in logged]
        selected = pending[: args.days] if args.days else pending
        log_path, test_url = LOG, None
        print(f"{n_days - len(pending)} of {n_days} days already logged; sending {len(selected)}")

    for i, payload in enumerate(selected):
        day, deliveries = payload["delivery_day"], payload["deliveries"]
        status, response = post(test_url or url, token, payload)
        problem = check_response(status, response, day, deliveries)
        if problem:
            sys.exit(f"Stopped at day {payload['day_index']} ({day}), not logged: {problem}")
        execution_id = str(response.get("execution_id", ""))
        append_log(log_path, [{"day_index": payload["day_index"], "delivery_day": day, "order_id": s["order_id"],
                               "delivered_ts": s["delivered_ts"], "survey_at": s["survey_at"],
                               "execution_id": execution_id} for s in response["surveys"]])
        email = " (summary email sent)" if response.get("email_sent") else ""
        print(f"Day {payload['day_index']:>2} of {n_days} ({day}): {len(deliveries):>3} surveys, "
              f"execution {execution_id}{email}")
        if i < len(selected) - 1:
            time.sleep(args.sleep)

    if not args.test:
        write_summary(days, read_log(LOG))


if __name__ == "__main__":
    main()
