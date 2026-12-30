"""Read the official Bazoš RSS feeds once and send an alert for each BUY-CHECK or NEGOTIATE listing."""
import io
import json
import os
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import feedparser

from evaluate import append_log, evaluate, format_alert, load_config, load_refs, seller_message
from notify import send
import photo_imei

BASE = Path(__file__).parent
SEEN_LIMIT = 3000
GAP_ITEMS = 45


class FeedError(Exception):
    """The site answered, but with an error page (counts towards disabling the feed)."""


def data_dir():
    # A relative PHONE_DEALS_DATA_DIR counts from the project folder; unset means that folder.
    return BASE / os.environ.get("PHONE_DEALS_DATA_DIR", "")


def fetch_url(url):
    # Plain urllib with default headers. No retries (CLAUDE.md hard rule 3).
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            return response.status, response.headers.get_content_type(), response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get_content_type(), b""


def write_poll_log(log_dir, now, message):
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / "poll.log", "a", encoding="utf-8") as f:
        f.write(f"{now.isoformat(timespec='seconds')} {message}\n")


def load_state(path):
    if not path.exists():
        return {"feeds": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(state, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(temp, path)


def log_evaluation(res, notified, log_dir):
    try:
        append_log(res, notified, log_dir / "evaluations.csv")
    except PermissionError:  # the CSV is open in Excel
        append_log(res, notified, log_dir / "evaluations_locked.csv")


def photo_check(res, state, state_path, log_dir, photo_fetch, send, now, run_flags):
    """Extra alert lines with the IMEI read from the listing photos (CLAUDE.md 0c), or ''."""
    ps = state.setdefault("photos", {"disabled": False, "known": {}})
    if ps["disabled"] or run_flags.get("photos_offline") or res["source"] not in ("bazos.sk", "bazos.cz"):
        return ""
    if not photo_imei.token_set():
        return ""  # dry run: no Telegram, and no secret to hash IMEIs with
    if not photo_imei.libraries_ok():
        write_poll_log(log_dir, now, "photos: zxing-cpp or Pillow missing, IMEI check skipped")
        return "\nIMEI: photo check not installed (run setup.bat)"
    try:
        imeis, fetched = photo_imei.photo_imeis(res["url"], photo_fetch)
        earlier = photo_imei.remember(ps["known"], imeis, res["url"]) if imeis else None
    except photo_imei.PhotosBlocked as error:
        ps["disabled"] = True
        save_state(state, state_path)
        write_poll_log(log_dir, now, f"photos disabled: blocked ({error})")
        send("Bazoš photo IMEI check disabled – the site said no. Feed alerts continue.")
        return ""
    except photo_imei.PhotosOffline as error:
        run_flags["photos_offline"] = True  # no more photo downloads in this run
        write_poll_log(log_dir, now, f"photos: offline, skipped for this run ({error})")
        return ""
    except Exception as error:  # the photo step must never cost an alert
        write_poll_log(log_dir, now, f"photos: error {type(error).__name__}, skipped")
        return ""
    # IMEIs are never written to the logs (the cloud log is committed to GitHub).
    write_poll_log(log_dir, now, f"photos: {fetched} fetched, IMEI {'found' if imeis else 'not found'}"
                                 f"{', seen in an earlier listing' if earlier else ''}")
    return "\n" + photo_imei.alert_lines(imeis, earlier)


PRICE_REMINDER = ("<b>🔔🔔 PONDELOK: SPUSTI push_prices.bat 🔔🔔</b>\n\n"
                  "<b>Zapíš nové ceny (Swappie / Back Market).</b>")


def price_reminder(state, state_path, log_dir, send, now):
    """Once every Monday from 8:00 local time: a bold reminder to type in this week's prices."""
    local = now.astimezone(ZoneInfo("Europe/Bratislava"))
    today = local.date().isoformat()
    if local.weekday() != 0 or local.hour < 8 or state.get("price_reminder") == today:
        return
    state["price_reminder"] = today
    save_state(state, state_path)  # saved first, so it is never sent twice
    if not send(PRICE_REMINDER, prefix=False, html=True):
        write_poll_log(log_dir, now, "price reminder could not be sent")


def run(cfg, refs, state_path, log_dir, fetch, send, now, photo_fetch=None):
    state = load_state(state_path)
    price_reminder(state, state_path, log_dir, send, now)
    run_flags = {}
    stats = {"fetched": 0, "new": 0, "evaluated": 0, "alerts": 0}

    for feed in cfg["feeds"]:
        name = feed["name"]
        fs = state["feeds"].setdefault(name, {
            "seen": [], "last_fetch": None, "errors": 0, "disabled": False,
            "seeded": False, "last_gap_warn": None,
        })
        if not feed.get("url") or fs["disabled"]:
            continue
        last = fs["last_fetch"]
        if last and now - datetime.fromisoformat(last) < timedelta(minutes=cfg["min_fetch_minutes"]):
            continue
        fs["last_fetch"] = now.isoformat()
        save_state(state, state_path)  # saved first, so a crash cannot cause an early second fetch

        def disable(why, message):
            fs["disabled"] = True
            save_state(state, state_path)
            write_poll_log(log_dir, now, f"{name} disabled: {why}")
            if not send(message):
                write_poll_log(log_dir, now, f"{name}: the 'disabled' message could not be sent")

        try:
            status, content_type, body = fetch(feed["url"])
            # BytesIO: feedparser must never treat the data as a URL and fetch it itself.
            entries = feedparser.parse(io.BytesIO(body)).entries
            # A 5xx page (e.g. 502) is the server failing, not a refusal: it counts as an error.
            blocked = status in (403, 429) or (status < 500 and not entries and "html" in content_type.lower())
            if not blocked and status >= 400:
                raise FeedError(f"HTTP {status}")
        except OSError as error:
            # No answer at all (no Wi-Fi, DNS failure, timeout): the laptop is offline, not
            # blocked. Skip this run without counting it, so the feed resumes by itself.
            write_poll_log(log_dir, now, f"{name}: offline, skipped ({type(error).__name__})")
            continue
        except Exception as error:
            fs["errors"] += 1
            write_poll_log(log_dir, now, f"{name}: error {fs['errors']}: {type(error).__name__} {error}")
            if fs["errors"] >= cfg["max_consecutive_errors"]:
                disable("too many errors",
                        f"Feed {name} disabled – {fs['errors']} errors in a row")
            continue

        if blocked:
            disable(f"blocked (status {status}, {content_type})",
                    f"Feed {name} disabled – the site said no")
            continue

        fs["errors"] = 0
        stats["fetched"] += 1
        seen = set(fs["seen"])
        new = []
        for entry in reversed(entries):  # the feed is newest first; we go oldest first
            entry_id = entry.get("id") or entry.get("link")
            if entry_id and entry_id not in seen:
                seen.add(entry_id)
                new.append(entry)
                fs["seen"].append(entry_id)
        fs["seen"] = fs["seen"][-SEEN_LIMIT:]

        if not fs["seeded"]:
            if entries:  # an empty answer must not count, or the next run would alert on everything
                fs["seeded"] = True
                write_poll_log(log_dir, now, f"{name}: first run, {len(new)} items marked as seen")
            continue

        stats["new"] += len(new)
        if len(entries) >= GAP_ITEMS and len(new) == len(entries):
            warned = fs["last_gap_warn"]
            if not warned or now - datetime.fromisoformat(warned) >= timedelta(hours=24):
                fs["last_gap_warn"] = now.isoformat()
                write_poll_log(log_dir, now, f"{name}: all {len(new)} items are new, "
                                             "listings were probably missed")

        for entry in new:
            listing = {
                "title": entry.get("title", ""), "description": entry.get("summary", ""),
                "url": entry.get("link", ""), "source": feed["source"],
                "price": None, "currency": None,
            }
            res = evaluate(listing, refs, cfg, now.date())
            if res["decision"] == "IGNORE":
                continue
            stats["evaluated"] += 1
            notified = False
            if res["notify"]:
                extra = ""
                if photo_fetch and cfg.get("photo_imei"):
                    extra = photo_check(res, state, state_path, log_dir, photo_fetch, send, now, run_flags)
                notified = send(format_alert(res) + extra)
                if notified and seller_message(res):
                    # Second message: only the SMS text, so it can be copied in one tap.
                    send(seller_message(res), prefix=False)
                stats["alerts"] += 1
            log_evaluation(res, notified, log_dir)

    save_state(state, state_path)
    line = "run: " + ", ".join(f"{key}: {value}" for key, value in stats.items())
    write_poll_log(log_dir, now, line)
    print(line)
    return stats


def main():
    now = datetime.now().astimezone()
    data = data_dir()
    log_dir = data / "log"
    try:
        run(load_config(), load_refs(), data / "state.json", log_dir, fetch_url, send, now,
            photo_fetch=fetch_url)
    except Exception:
        # The scheduled task has no window, so a crash must end up in the log.
        write_poll_log(log_dir, now, "crashed:\n" + traceback.format_exc())
        if os.environ.get("PHONE_DEALS_RUNNER") in ("cloud", "used"):
            # Public run log: no traceback there (it could quote a listing). It is in poll.log.
            print("crashed, details in the encrypted poll.log")
            raise SystemExit(1)
        raise


if __name__ == "__main__":
    main()
