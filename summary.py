"""Counts from the laptop and cloud logs: `python summary.py --days 7`.

Runs `git pull` first to get the cloud log. Each listing URL is counted once.
"""
import argparse
import csv
import statistics
import subprocess
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path(__file__).parent
LOG_DIR = BASE / "log"
CLOUD_LOG_DIR = BASE / "cloud" / "log"
REMINDER = ("GO needs >=4 BUY-CHECK in 2 weeks (paper trading) AND >=2 sellers who send an IMEI "
            "screenshot and battery health. 1-3 = CHANGE. 0 = STOP. Drop models whose median gap "
            "to the refurbished price is under 25 %.")


def pull():
    """Fetch the cloud log from GitHub. On failure the summary uses the copy already here."""
    try:
        subprocess.run(["git", "pull", "--ff-only", "--quiet"], cwd=BASE, check=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        print("Could not run git pull: the cloud log may be out of date.\n")


def unique_by_url(rows):
    """Keep the first row of each URL. Rows without a URL (paste mode) are all kept."""
    seen, unique = set(), []
    for row in rows:
        if row["url"] not in seen:
            unique.append(row)
        if row["url"]:
            seen.add(row["url"])
    return unique


def read_rows(log_dir, since):
    rows = []
    # The second file is used when the first one is open in Excel.
    for name in ("evaluations.csv", "evaluations_locked.csv"):
        path = log_dir / name
        if path.exists():
            with open(path, encoding="utf-8-sig", newline="") as f:
                rows += [r for r in csv.DictReader(f)
                         if datetime.fromisoformat(r["timestamp"]) >= since]
    return rows


def gap_lines(rows):
    """Per model: listings, median asking price, refurbished price and the gap between them."""
    by_model = defaultdict(list)
    for r in rows:
        if r.get("model_key") and r.get("price_eur") and r.get("H") and r["decision"] != "SCAM-RISK":
            by_model[f"{r['model_key']} {r['storage_gb']} GB"].append(
                (float(r["price_eur"]), float(r["H"]), r.get("P_max")))
    lines = []
    for model, values in sorted(by_model.items()):
        median = statistics.median(price for price, _, _ in values)
        ref = values[-1][1]
        under = sum(1 for price, _, pmax in values if pmax and price <= float(pmax))
        lines.append(f"  {model}: {len(values)} listings, median {median:.0f} € vs {ref:.0f} € "
                     f"({(1 - median / ref) * 100:.0f} % gap), {under} at or under max buy")
    return lines


def summary(days, log_dir=LOG_DIR, cloud_log_dir=CLOUD_LOG_DIR):
    since = datetime.now() - timedelta(days=days)
    # Laptop rows come first, so the cloud only adds listings the laptop did not log.
    rows = unique_by_url(read_rows(log_dir, since) + read_rows(cloud_log_dir, since))
    counts = Counter(r["decision"] for r in rows)
    lowest = {}
    for r in rows:
        if r["model_key"] and r["price_eur"]:
            model = f"{r['model_key']} {r['storage_gb']} GB"
            price = float(r["price_eur"])
            lowest[model] = min(price, lowest.get(model, price))

    lines = [f"Last {days} days: {len(rows)} listings logged", "", "Decisions:"]
    lines += [f"  {decision}: {count}" for decision, count in sorted(counts.items())] or ["  none"]
    lines += ["", "Lowest asking price:"]
    lines += [f"  {model}: {price:.2f} €" for model, price in sorted(lowest.items())] or ["  none"]
    lines += ["", "Private asking price vs refurbished with warranty (median, listings with a price):"]
    lines += gap_lines(rows) or ["  none"]
    lines += ["", f"BUY-CHECK listings: {counts['BUY-CHECK']}", "", REMINDER]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Counts from the log.")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--send", action="store_true",
                        help="send the summary to Telegram instead of printing it (cloud)")
    args = parser.parse_args()
    if args.send:
        # Cloud run: the log is decrypted into cloud/log; the run log is public, so print nothing.
        from notify import send
        ok = send(summary(args.days))
        print("Summary sent to Telegram." if ok else "Summary could not be sent.")
    else:
        pull()
        print(summary(args.days))
