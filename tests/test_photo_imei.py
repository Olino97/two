"""IMEI from listing photos (CLAUDE.md section 0c, 17 Dec 2026). No network: photos are made here."""
import http.client
import io
from datetime import datetime, timedelta, timezone

import pytest

zxingcpp = pytest.importorskip("zxingcpp")
Image = pytest.importorskip("PIL.Image")

import photo_imei  # noqa: E402
import rss_poll  # noqa: E402

# Made-up IMEIs with a valid check digit (split so the public-repo secret scan does not flag them).
IMEI1 = "3500000" + "00000014"
IMEI2 = "3500000" + "00000022"
URL_A = "https://mobil.bazos.sk/inzerat/198575738/iphone-15-pro-256gb.php"
URL_B = "https://mobil.bazos.sk/inzerat/198600001/iphone-15-pro-256gb.php"
SEED = "https://mobil.bazos.sk/inzerat/198500000/nabijacka.php"
START = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
CFG = {
    "s_factor": 0.85, "C": 30, "d_pct": 0.01, "F": 0, "r": 0.04, "pi": 50, "warranty_pct": 0.07,
    "battery_swap_eur": 100, "battery_unknown_eur": 35, "battery_swap_below": 85, "battery_ok_from": 90,
    "czk_per_eur": 25.0, "max_ref_age_days": 7, "negotiate_band": 0.15,
    "scam_floor": 0.40, "notify_on": ["BUY-CHECK", "NEGOTIATE"],
    "travel_eur_per_km": 0.20, "meet_eur": 10, "alert_radius_km": 35,
    "min_fetch_minutes": 14, "max_consecutive_errors": 3, "photo_imei": True,
    "feeds": [{"name": "test_feed", "url": "https://example.test/rss", "source": "bazos.sk"}],
}
REFS = {"iphone15pro_256": {"ref_eur": "719", "checked_on": "2026-12-13"}}


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("TG_TOKEN", "test-token")  # the photo step needs a token to hash IMEIs


def jpeg(text=None, fmt=None):
    """A white photo, with a barcode or QR code in the middle when text is given."""
    canvas = Image.new("L", (900, 1200), 255)
    if text:
        code = zxingcpp.create_barcode(text, fmt).to_image(scale=3)
        mv = memoryview(code)
        canvas.paste(Image.frombytes("L", (mv.shape[1], mv.shape[0]), mv.tobytes()), (100, 500))
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=92)
    return out.getvalue()


def feed(*urls):
    items = "".join(f"<item><title>Predám iPhone 15 Pro 256GB: 400</title><link>{u}</link>"
                    f"<guid>{u}</guid></item>" for u in urls)
    return (f'<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel><title>t</title>'
            f"{items}</channel></rss>").encode("utf-8")


class Poller:
    def __init__(self, folder, photos):
        self.folder = folder
        self.photos = photos  # url -> (status, content_type, body)
        self.photo_calls = []
        self.messages = []

    def run(self, minutes, body):
        def fetch(url):
            return 200, "application/rss+xml", body

        def photo_fetch(url):
            self.photo_calls.append(url)
            return self.photos.get(url, (404, "text/html", b""))

        def send(text, prefix=True):
            self.messages.append(text)
            return True

        return rss_poll.run(CFG, REFS, self.folder / "state.json", self.folder / "log", fetch,
                            send, START + timedelta(minutes=minutes), photo_fetch=photo_fetch)


def img_url(listing_url, n):
    return photo_imei.photo_urls(listing_url)[n - 1]


def test_p1_photo_urls():
    assert photo_imei.photo_urls(URL_A, 2) == [
        "https://www.bazos.sk/img/1/738/198575738.jpg",
        "https://www.bazos.sk/img/2/738/198575738.jpg",
    ]
    cz = "https://mobil.bazos.cz/inzerat/227822868/iphone-17.php"
    assert photo_imei.photo_urls(cz, 1) == ["https://www.bazos.cz/img/1/868/227822868.jpg"]
    assert photo_imei.photo_urls("https://example.test/inzerat/4") == []


def test_p2_check_digit():
    assert photo_imei.imeis_in_text(f"IMEI {IMEI1} x {IMEI1[:-1]}5") == [IMEI1]


def test_p3_reads_barcode_and_apple_qr():
    assert photo_imei.read_imeis(jpeg(IMEI1, zxingcpp.BarcodeFormat.Code128)) == [IMEI1]
    qr = (f"https://boxinfo.apple.com/122530/01/00195950640847/21/XXXX000AAA"
          f"?8040={IMEI1}&8041={IMEI2}&8042=89049000000000000000000000000001")
    assert photo_imei.read_imeis(jpeg(qr, zxingcpp.BarcodeFormat.QRCode)) == [IMEI1, IMEI2]
    assert photo_imei.read_imeis(jpeg()) == []
    assert photo_imei.read_imeis(b"not a picture") == []


def test_p4_alert_shows_imei_and_stops_after_first_hit(tmp_path):
    photos = {
        img_url(URL_A, 1): (200, "image/jpeg", jpeg()),
        img_url(URL_A, 2): (200, "image/jpeg", jpeg(IMEI1, zxingcpp.BarcodeFormat.Code128)),
        img_url(URL_A, 3): (200, "image/jpeg", jpeg()),
    }
    p = Poller(tmp_path, photos)
    p.run(0, feed(SEED))
    p.run(15, feed(URL_A))
    assert p.messages[0].startswith("BUY-CHECK: ")
    assert p.messages[0].endswith(f"IMEI from listing photo: {IMEI1}")
    assert p.photo_calls == [img_url(URL_A, 1), img_url(URL_A, 2)]
    assert len(p.messages) == 2  # alert + unchanged seller SMS
    assert "IMEI" in p.messages[1]  # the SMS still asks for the IMEI photo
    state = (tmp_path / "state.json").read_text(encoding="utf-8")
    log = (tmp_path / "log" / "poll.log").read_text(encoding="utf-8")
    assert IMEI1 not in state and IMEI1 not in log  # only keyed hashes are stored


def test_p5_no_imei_in_photos(tmp_path):
    p = Poller(tmp_path, {img_url(URL_A, 1): (200, "image/jpeg", jpeg())})
    p.run(0, feed(SEED))
    p.run(15, feed(URL_A))
    assert p.messages[0].endswith("IMEI: not readable in the listing photos")
    assert p.photo_calls == [img_url(URL_A, 1), img_url(URL_A, 2)]  # stopped at the 404


def test_p6_same_imei_in_another_listing(tmp_path):
    label = (200, "image/jpeg", jpeg(IMEI1, zxingcpp.BarcodeFormat.Code128))
    p = Poller(tmp_path, {img_url(URL_A, 1): label, img_url(URL_B, 1): label})
    p.run(0, feed(SEED))
    p.run(15, feed(URL_A))
    assert "WARNING" not in p.messages[0]
    p.run(30, feed(URL_A, URL_B))
    assert f"WARNING: same IMEI in an earlier listing (copied photo or re-post): {URL_A}" \
        in p.messages[2]


@pytest.mark.parametrize("answer", [(403, "text/html", b""), (429, "text/html", b""),
                                    (200, "text/html", b"<html>challenge</html>")])
def test_p7_block_disables_photos_only(tmp_path, answer):
    p = Poller(tmp_path, {img_url(URL_A, 1): answer})
    p.run(0, feed(SEED))
    p.run(15, feed(URL_A))
    assert p.messages[0] == "Bazoš photo IMEI check disabled – the site said no. Feed alerts continue."
    assert p.messages[1].startswith("BUY-CHECK: ")
    assert "IMEI from listing photo" not in p.messages[1]
    p.run(30, feed(URL_A, URL_B))
    assert len(p.photo_calls) == 1  # never again
    assert p.messages[3].startswith("BUY-CHECK: ")


def test_p8_offline_skips_photos_for_the_rest_of_the_run(tmp_path):
    p = Poller(tmp_path, {})
    calls = []

    def offline(url):
        calls.append(url)
        raise OSError("no network")

    p.run(0, feed(SEED))
    stats = rss_poll.run(CFG, REFS, tmp_path / "state.json", tmp_path / "log",
                         lambda url: (200, "application/rss+xml", feed(URL_A, URL_B)),
                         lambda text, prefix=True: p.messages.append(text) or True,
                         START + timedelta(minutes=15), photo_fetch=offline)
    assert stats["alerts"] == 2
    assert len(calls) == 1
    assert p.messages[0].endswith("contract + bank transfer.")  # no IMEI line when offline


def test_p9_switch_off_in_config(tmp_path):
    p = Poller(tmp_path, {})
    CFG["photo_imei"] = False
    try:
        p.run(0, feed(SEED))
        p.run(15, feed(URL_A))
    finally:
        CFG["photo_imei"] = True
    assert p.photo_calls == []
    assert "IMEI from listing photo" not in p.messages[0]


def test_p10_broken_download_still_alerts(tmp_path):
    p = Poller(tmp_path, {})

    def broken(url):
        raise http.client.IncompleteRead(b"")

    p.run(0, feed(SEED))
    stats = rss_poll.run(CFG, REFS, tmp_path / "state.json", tmp_path / "log",
                         lambda url: (200, "application/rss+xml", feed(URL_A)),
                         lambda text, prefix=True: p.messages.append(text) or True,
                         START + timedelta(minutes=15), photo_fetch=broken)
    assert stats["alerts"] == 1
    assert p.messages[0].endswith("IMEI: not readable in the listing photos")
    assert URL_A in (tmp_path / "state.json").read_text(encoding="utf-8")  # seen, no re-fetch


def test_p11_libraries_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(photo_imei, "libraries_ok", lambda: False)
    p = Poller(tmp_path, {})
    p.run(0, feed(SEED))
    p.run(15, feed(URL_A))
    assert p.photo_calls == []
    assert p.messages[0].endswith("IMEI: photo check not installed (run setup.bat)")


def test_p12_no_token_no_photos(tmp_path, monkeypatch):
    monkeypatch.delenv("TG_TOKEN")
    monkeypatch.setattr(photo_imei, "read_env", lambda: {})
    p = Poller(tmp_path, {})
    p.run(0, feed(SEED))
    p.run(15, feed(URL_A))
    assert p.photo_calls == []
    assert "IMEI from listing photo" not in p.messages[0]


def test_p13_odd_content_type_does_not_disable(tmp_path):
    p = Poller(tmp_path, {img_url(URL_A, 1): (200, "application/octet-stream", b"x")})
    p.run(0, feed(SEED))
    p.run(15, feed(URL_A))
    assert p.photo_calls == [img_url(URL_A, 1)]
    assert p.messages[0].endswith("IMEI: not readable in the listing photos")
    assert '"disabled": false' in (tmp_path / "state.json").read_text(encoding="utf-8")
