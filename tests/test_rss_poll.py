"""Acceptance tests for rss_poll.py (CLAUDE.md, step 5). No network, no real Telegram."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import rss_poll

SAMPLES = Path(__file__).parent / "samples"
V1 = (SAMPLES / "feed_v1.xml").read_bytes()
V2 = (SAMPLES / "feed_v2.xml").read_bytes()
START = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
CFG = {
    "s_factor": 0.85, "C": 30, "d_pct": 0.01, "F": 0, "r": 0.04, "pi": 50, "warranty_pct": 0.07,
    "battery_swap_eur": 100, "battery_unknown_eur": 35, "battery_swap_below": 85, "battery_ok_from": 90,
    "czk_per_eur": 25.0, "max_ref_age_days": 7, "negotiate_band": 0.15,
    "scam_floor": 0.40, "notify_on": ["BUY-CHECK", "NEGOTIATE"],
    "travel_eur_per_km": 0.20, "meet_eur": 10, "alert_radius_km": 35,
    "min_fetch_minutes": 14, "max_consecutive_errors": 3,
    "feeds": [{"name": "test_feed", "url": "https://example.test/rss", "source": "bazos.sk"}],
}
REFS = {"iphone15pro_256": {"ref_eur": "719", "checked_on": "2026-12-13"}}


class Poller:
    """Runs rss_poll with a fake feed, a fake Telegram and files in a temporary folder."""

    def __init__(self, folder):
        self.state_path = folder / "state.json"
        self.log_dir = folder / "log"
        self.fetches = 0
        self.messages = []

    def run(self, minutes, body=V1, status=200, error=None, content_type="application/rss+xml"):
        def fetch(url):
            self.fetches += 1
            if error:
                raise error
            return status, content_type, body

        def send(text, prefix=True, html=False):
            self.messages.append(text)
            return True

        return rss_poll.run(CFG, REFS, self.state_path, self.log_dir, fetch, send,
                            START + timedelta(minutes=minutes))

    def state(self):
        return rss_poll.load_state(self.state_path)["feeds"]["test_feed"]

    def csv(self):
        path = self.log_dir / "evaluations.csv"
        return path.read_text(encoding="utf-8-sig") if path.exists() else ""


@pytest.fixture
def poller(tmp_path):
    return Poller(tmp_path)


def test_1_first_run_only_seeds(poller):
    stats = poller.run(0)
    assert poller.state()["seeded"] is True
    assert len(poller.state()["seen"]) == 3
    assert stats["evaluated"] == 0
    assert poller.messages == []


def test_2_new_listing_alerts(poller):
    poller.run(0)
    stats = poller.run(15, V2)
    assert stats["evaluated"] == 1
    assert len(poller.messages) == 2  # alert + ready-to-copy SMS for the seller
    assert poller.messages[0].startswith("BUY-CHECK: ")
    assert poller.messages[1].startswith("Dobrý deň, píšem ohľadom inzerátu Predám iPhone 15 Pro 256GB")
    assert "za Vašu cenu 400 €" in poller.messages[1]
    assert "BUY-CHECK" in poller.csv()


def test_3_same_feed_again(poller):
    poller.run(0)
    poller.run(15, V2)
    stats = poller.run(30, V2)
    assert stats["evaluated"] == 0
    assert len(poller.messages) == 2  # alert + ready-to-copy SMS for the seller


def test_4_time_guard(poller):
    poller.run(0)
    poller.run(15, V2)
    poller.run(30, V2)
    poller.run(35, V2)
    assert poller.fetches == 3


def test_5_blocked_feed_is_disabled(poller):
    poller.run(0, b"", status=403)
    assert poller.state()["disabled"] is True
    assert poller.messages == ["Feed test_feed disabled – the site said no"]
    poller.run(15)
    assert poller.fetches == 1
    assert len(poller.messages) == 1


def test_5b_html_page_is_still_a_block(poller):
    poller.run(0, b"<html>no</html>", status=200, content_type="text/html")
    assert poller.state()["disabled"] is True
    assert poller.messages == ["Feed test_feed disabled – the site said no"]


def test_5c_one_502_page_is_not_a_block(poller):
    # One 502 HTML page must not switch a feed off for good.
    poller.run(0)
    poller.run(15, b"", status=502, content_type="text/html")
    assert poller.state()["disabled"] is False
    assert poller.state()["errors"] == 1
    assert poller.messages == []
    assert poller.run(30, V2)["fetched"] == 1
    assert poller.state()["errors"] == 0


def test_5d_three_502_pages_in_a_row_disable(poller):
    for minutes in (0, 15, 30):
        poller.run(minutes, b"", status=502, content_type="text/html")
    assert poller.state()["disabled"] is True
    assert len(poller.messages) == 1
    assert "site said no" not in poller.messages[0]


def test_6_three_errors_disable(poller):
    for minutes in (0, 15):
        poller.run(minutes, b"", status=500)
        assert poller.state()["disabled"] is False
    poller.run(30, b"", status=500)
    assert poller.state()["disabled"] is True
    assert len(poller.messages) == 1


def test_6b_offline_never_disables(poller):
    # 16 Dec 2026: no Wi-Fi or a DNS failure must not switch the feed off.
    poller.run(0)
    for minutes in (15, 30, 45, 60, 75):
        poller.run(minutes, error=OSError("no network"))
    assert poller.state()["disabled"] is False
    assert poller.state()["errors"] == 0
    assert poller.messages == []
    stats = poller.run(90, V2)  # back online: works again without any manual step
    assert stats["fetched"] == 1
    assert len(poller.messages) == 2  # alert + ready-to-copy SMS for the seller


def test_7_unrelated_item_not_logged(poller):
    watch = (
        '<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>t</title>'
        "<item><title>Apple watch ultra 2: 210</title><link>https://example.test/inzerat/9</link>"
        "<guid>https://example.test/inzerat/9</guid></item></channel></rss>"
    ).encode("utf-8")
    poller.run(0)
    stats = poller.run(15, watch)
    assert stats["new"] == 1
    assert stats["evaluated"] == 0
    assert poller.csv() == ""


def test_monday_price_reminder_once(poller):
    # START is Sunday 12:00 UTC; Monday 07:00 UTC = 08:00 in Bratislava.
    poller.run(0)
    assert poller.messages == []
    poller.run(18 * 60 + 30)  # Monday 07:30 local: too early
    assert poller.messages == []
    poller.run(19 * 60)       # Monday 08:00 local
    poller.run(20 * 60)       # later the same Monday: not again
    assert len(poller.messages) == 1
    assert poller.messages[0].startswith("<b>") and "push_prices.bat" in poller.messages[0]
    poller.run(8 * 24 * 60)   # next Monday
    assert len(poller.messages) == 2
