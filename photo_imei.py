"""Read the IMEI from a Bazoš listing's photos (barcode or QR code on the box label).

Added 17 Dec 2026 with the owner's approval (CLAUDE.md section 0c). Only for listings that get an
alert. Photos are read in memory and never saved. IMEIs are kept only as keyed hashes.
"""
import hashlib
import hmac
import io
import re
from urllib.parse import urlparse

from notify import read_env

MAX_PHOTOS = 8
SCALES = (1, 2, 3)  # small labels decode only after upscaling
KNOWN_LIMIT = 2000


class PhotosBlocked(Exception):
    """Bazoš answered a photo request with 403/429 or an HTML page instead of a picture."""


class PhotosOffline(Exception):
    """No answer (no network, DNS, timeout): skip photos for the rest of this run."""


def luhn_ok(digits):
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def imeis_in_text(text):
    """15-digit numbers with a valid IMEI check digit, in order of appearance."""
    found = []
    for digits in re.findall(r"(?<!\d)\d{15}(?!\d)", text):
        if luhn_ok(digits) and digits not in found:
            found.append(digits)
    return found


def photo_urls(listing_url, count=MAX_PHOTOS):
    """https://mobil.bazos.sk/inzerat/198575738/... -> https://www.bazos.sk/img/<n>/738/198575738.jpg"""
    match = re.search(r"/inzerat/(\d+)/", listing_url)
    host = urlparse(listing_url).hostname or ""
    domain = re.search(r"bazos\.(sk|cz)$", host)
    if not match or not domain:
        return []
    ad_id = match.group(1)
    return [f"https://www.bazos.{domain.group(1)}/img/{n}/{ad_id[-3:]}/{ad_id}.jpg"
            for n in range(1, count + 1)]


def libraries_ok():
    try:
        import PIL.Image  # noqa: F401
        import zxingcpp  # noqa: F401
        return True
    except ImportError:
        return False


def read_imeis(image_bytes):
    """IMEIs found in the barcodes/QR codes of one photo ([] if none or unreadable)."""
    import zxingcpp
    from PIL import Image

    try:
        image = Image.open(io.BytesIO(image_bytes)).convert("L")
    except Exception:
        return []
    found = []
    for scale in SCALES:
        img = image if scale == 1 else image.resize((image.width * scale, image.height * scale))
        try:
            results = zxingcpp.read_barcodes(img, try_rotate=True, try_downscale=True)
        except Exception:  # zxing can fail on odd images; try the next scale
            continue
        for result in results:
            for imei in imeis_in_text(result.text):
                if imei not in found:
                    found.append(imei)
        if found:
            break
    return found


def photo_imeis(listing_url, fetch):
    """Download the listing's photos in order until one shows an IMEI.

    Returns (imeis, photos_fetched). Stops at the first 404 (no more photos) or other error,
    never retrying. Raises PhotosBlocked on 403/429 or an HTML page, PhotosOffline on OSError.
    """
    fetched = 0
    for url in photo_urls(listing_url):
        try:
            status, content_type, body = fetch(url)
        except OSError as error:
            raise PhotosOffline(type(error).__name__) from error
        except Exception:  # e.g. a cut-off download: give up for this listing
            break
        fetched += 1
        content_type = (content_type or "").lower()
        if status in (403, 429) or (status == 200 and "html" in content_type):
            raise PhotosBlocked(f"HTTP {status}, {content_type}")
        if status != 200 or not content_type.startswith("image/"):
            break  # 404 = no more photos; other answers: give up for this listing
        imeis = read_imeis(body)
        if imeis:
            return imeis, fetched
    return [], fetched


def imei_key(imei):
    """Keyed hash, so state.json (committed for the cloud copy) never holds a readable IMEI."""
    secret = read_env()["TG_TOKEN"].encode()  # the caller checks that a token exists
    return hmac.new(secret, imei.encode(), hashlib.sha256).hexdigest()[:20]


def remember(known, imeis, listing_url):
    """Store the IMEIs for this listing. Returns the earlier listing URL that had one of them."""
    earlier = None
    for imei in imeis:
        key = imei_key(imei)
        if earlier is None and key in known and known[key] != listing_url:
            earlier = known[key]
        known.pop(key, None)
        known[key] = listing_url  # re-inserted last, so the oldest are dropped first
    while len(known) > KNOWN_LIMIT:
        known.pop(next(iter(known)))
    return earlier


def token_set():
    return bool(read_env().get("TG_TOKEN"))


def alert_lines(imeis, earlier):
    if not imeis:
        return "IMEI: not readable in the listing photos"
    text = "IMEI from listing photo: " + ", ".join(imeis)
    if earlier:
        text += f"\nWARNING: same IMEI in an earlier listing (copied photo or re-post): {earlier}"
    return text
