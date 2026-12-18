"""Score a USED phone listing (used-phones-deals, copied from phone-deals 17 Dec 2026). Also: `python evaluate.py --paste` for a listing copied by hand."""
import csv
import html
import json
import re
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path

from notify import send

BASE = Path(__file__).parent
LOG_PATH = BASE / "log" / "evaluations.csv"

HARD_SKIP = [
    "kupim", "koupim", "hladam", "hledam", "vymenim", "vymena", "na diely", "na dily",
    "nefunkc", "blokovan", "zamknut", "replika", "kopia", "kopie", "iba krabica",
    "len krabica", "jen krabice", "prazdna krabic",
]
# Factory-sealed phones belong to phone-deals, not to this bot (owner, 17 Dec 2026).
SEALED_MARKERS = [r"\b(zapecaten|nerozbalen|sealed|zafoliovan)", r"\bv folii"]
# Words that make a used listing a CHECK (no alert): damage, repairs, instalments, locks.
CHECK_FLAGS = [
    "splatk", "leasing", "viazan", "icloud", "poskoden", "poskozen", "prasknut", "praskl",
    "rozbit", "neoriginal", "nefunguj", "nejde", "vadn", "oprav", "menen displej",
    "vymenen displej", "vymeneny displej", "burn", "vypalen",
]
# A flag does not count right after a negation: "nebol poškodený", "bez prasklín".
NEGATIONS = ["ani ", "nebol ", "nebyl ", "nikdy ", "bez ", "nikdy nebol ", "nikdy nebyl "]
WHOLE_WORDS = set()
# Listings that do not offer personal pickup (the owner buys only in person, 17 Dec 2026).
NO_PICKUP = ["len postou", "iba postou", "len zaslan", "iba zaslan", "len posielam",
             "iba posielam", "jen postou", "pouze postou", "pouze zaslan", "jen zaslan",
             "osobny odber nie", "osobny odber nemozny", "osobni predani ne"]
BATTERY_PATTERN = (r"(?:bateri\w*|batteri\w*|battery|kapacit\w*|zdravi\w*|health)"
                   r"[^0-9%]{0,25}?(\d{2,3})\s?%")
# Order matters: each match is removed before the next pattern is tried.
MODEL_PATTERNS = [
    (r"iphone\s*16\s*pro\s*max", "iphone16promax"),
    (r"iphone\s*16\s*pro", "iphone16pro"),
    (r"iphone\s*16\s*(?:\+|plus\b)", "iphone16plus"),
    (r"iphone\s*16\s*e\b", "iphone16e"),
    (r"iphone\s*16\b", "iphone16"),
    (r"iphone\s*15\s*pro\s*max", "iphone15promax"),
    (r"iphone\s*15\s*pro", "iphone15pro"),
    (r"iphone\s*15\s*(?:\+|plus\b)", "iphone15plus"),
    (r"iphone\s*15\b", "iphone15"),
    (r"iphone\s*14\s*pro\s*max", "iphone14promax"),
    (r"iphone\s*14\s*pro", "iphone14pro"),
    (r"iphone\s*14\s*(?:\+|plus\b)", "iphone14plus"),
    (r"iphone\s*14\b", "iphone14"),
    (r"(?:galaxy\s+s\s?25|\bs25)\s*ultra\b|\bs938", "s25ultra"),
    (r"(?:galaxy\s+s\s?25|\bs25)\s*(?:\+|plus\b|edge\b|fe\b)", "s25other"),
    (r"galaxy\s+s\s?25\b|\bs25\b", "s25"),
    (r"(?:galaxy\s+s\s?24|\bs24)\s*ultra\b|\bs928", "s24ultra"),
    (r"(?:galaxy\s+s\s?24|\bs24)\s*(?:\+|plus\b|fe\b)", "s24other"),
    (r"galaxy\s+s\s?24\b|\bs24\b", "s24"),
]
STORAGE_PATTERNS = [
    r"\b\d{1,2}\s?/\s?(\d{3,4})\b",
    r"\b(\d{3,4})\s?gb\b",
    r"\b([12])\s?tb\b",
]
PRICE_PATTERN = r"(\d{1,3}(?:[ .]\d{3})+|\d+)([.,]\d{1,2})?\s?(€|(?:eur|kc|czk)\b)"
SOURCES = ["bazos.sk", "bazos.cz", "bazar.sk", "facebook", "other"]
SOURCE_CURRENCY = {"bazos.cz": "CZK", "bazos.sk": "EUR", "bazar.sk": "EUR"}
# Town abbreviations sellers write in capitals ("odber BA"). Matched case-sensitively.
TOWN_ABBREVIATIONS = {
    "BA": "Bratislava", "Ba": "Bratislava", "KE": "Košice", "Ke": "Košice",
    "NR": "Nitra", "TT": "Trnava", "TN": "Trenčín", "BB": "Banská Bystrica",
}
_towns_cache = {}


def normalize(text):
    text = unicodedata.normalize("NFKD", text.replace("\xa0", " "))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().split())


def strip_html(text):
    return html.unescape(re.sub(r"<[^>]*>", " ", text))


def parse_price(norm):
    found = []
    for whole, decimals, symbol in re.findall(PRICE_PATTERN, norm):
        amount = float(whole.replace(" ", "").replace(".", "") + decimals.replace(",", "."))
        price = (amount, "EUR" if symbol in ("€", "eur") else "CZK")
        if price not in found:
            found.append(price)
    if not found:
        return None, None, 0
    return found[0][0], found[0][1], len(found)


def bazos_title_price(raw_title):
    match = re.search(r":\s*(\d[\d\s]*)\s*$", raw_title)
    return float(re.sub(r"\s", "", match.group(1))) if match else None


def match_model(norm):
    keys = []
    for pattern, key in MODEL_PATTERNS:
        norm, count = re.subn(pattern, " ", norm)
        if count and key not in keys:
            keys.append(key)
    return keys


def match_storage(norm):
    sizes = []
    for pattern in STORAGE_PATTERNS:
        for value in re.findall(pattern, norm):
            size = int(value)
            if size in (1, 2):
                size *= 1024
            if size in (128, 256, 512, 1024, 2048) and size not in sizes:
                sizes.append(size)
    return sizes


def load_refs(path=BASE / "ref_prices.csv"):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {row["model_key"]: row for row in csv.DictReader(f)}


def load_towns(path=BASE / "towns.csv"):
    """Town name -> (regex on normalized text, approximate road km from home, country SK/CZ).

    towns.csv is private (it shows where home is), so it is not in the public repository:
    the cloud writes it from the TOWNS_CSV secret. Without it every town counts as unknown."""
    path = Path(path)
    if path not in _towns_cache:
        towns = {}
        if path.exists():
            with open(path, encoding="utf-8-sig", newline="") as f:
                towns = {row["town"]: (re.compile(row["pattern"]), float(row["km_from_home"]),
                                       row.get("country"))
                         for row in csv.DictReader(f)}
        _towns_cache[path] = towns
    return _towns_cache[path]


def find_towns(raw_text, towns):
    """Towns named in the listing text, in the order of the towns table."""
    norm = normalize(raw_text)
    found = [town for town, (pattern, *_) in towns.items() if pattern.search(norm)]
    for abbreviation, town in TOWN_ABBREVIATIONS.items():
        if town not in found and re.search(r"(?<!\w)" + abbreviation + r"(?![\w])", raw_text):
            found.append(town)
    return found


def trip_cost(km, cfg):
    """Round trip by car from home."""
    return 2 * km * cfg["travel_eur_per_km"]


def load_config(path=BASE / "config.json"):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def max_buy(H, cfg, extra_cost=0.0):
    """P_max: the highest purchase price that still leaves the minimum profit.

    H is the reference price of a refurbished phone with warranty (Swappie / Back Market).
    extra_cost is a one-off cost of this phone: the trip to the seller and the battery."""
    S = cfg["s_factor"] * H
    D = cfg["d_pct"] * H
    W = cfg["warranty_pct"] * S  # 12-month warranty reserve (used goods, § 619 OZ)
    return (S - cfg["C"] - D - W - cfg["F"] - cfg["pi"] - extra_cost) / (1 + cfg["r"])


def has_term(term, text, negatable=False):
    """True if the term starts a word in the text. With negatable=True a match right after
    "nebol", "nikdy", "bez" and similar does not count ("nebol poškodený")."""
    end = r"\b" if term in WHOLE_WORDS else ""
    for match in re.finditer(r"\b" + re.escape(term) + end, text):
        before = text[:match.start()]
        if not (negatable and any(before.endswith(n) for n in NEGATIONS)):
            return True
    return False


def battery_percent(text):
    """Battery health in % from the listing text ("batéria 87 %", "zdravie batérie: 91%"), or None."""
    values = [int(v) for v in re.findall(BATTERY_PATTERN, text) if 60 <= int(v) <= 100]
    return min(values) if values else None


def battery_cost(percent, cfg):
    """Expected battery cost: a new battery below battery_swap_below %, nothing from battery_ok_from %."""
    if percent is None:
        return cfg["battery_unknown_eur"]
    if percent < cfg["battery_swap_below"]:
        return cfg["battery_swap_eur"]
    if percent >= cfg["battery_ok_from"]:
        return 0.0
    return cfg["battery_unknown_eur"]


def evaluate(listing, refs, cfg, today, towns=None):
    title = listing["title"]
    res = {
        "decision": None, "model_key": None, "storage_gb": None, "price_eur": None,
        "H": None, "P_max": None, "E": None, "disc_vs_H": None, "reasons": [],
        "notify": False, "url": listing["url"], "source": listing["source"], "title": title,
        "town": None, "km": None, "trip_eur": 0.0, "handover": None,
        "battery_pct": None, "battery_eur": None,
    }

    def decide(decision, reason=None):
        res["decision"] = decision
        if reason:
            res["reasons"].append(reason)
        res["notify"] = decision in cfg["notify_on"]
        return res

    norm_title = normalize(title)
    text = normalize(title + " " + strip_html(listing.get("description") or ""))

    for term in HARD_SKIP:
        if has_term(term, text):
            return decide("SKIP", f"excluded:{term}")
    if any(re.search(pattern, text) for pattern in SEALED_MARKERS):
        return decide("SKIP", "sealed (phone-deals)")

    models = match_model(norm_title) or match_model(text)
    if not models:
        return decide("IGNORE")
    if len(models) > 1:
        return decide("CHECK", "multiple models")
    res["model_key"] = models[0]

    sizes = match_storage(norm_title) or match_storage(text)
    if len(sizes) != 1:
        return decide("CHECK", "storage unclear")
    res["storage_gb"] = sizes[0]

    ref = refs.get(f"{models[0]}_{sizes[0]}")
    if ref is None:
        return decide("CHECK", "no reference")
    if not ref.get("checked_on") or not ref.get("ref_eur"):
        # New row with no price typed in yet (filled in on Monday).
        return decide("CHECK", "stale ref")
    if (today - date.fromisoformat(ref["checked_on"])).days > cfg["max_ref_age_days"]:
        return decide("CHECK", "stale ref")

    price = listing.get("price")
    symbol = None
    if price is None and listing["source"] in ("bazos.sk", "bazos.cz"):
        price = bazos_title_price(title)
    if price is None:
        price, symbol, count = parse_price(text)
        if count > 1:
            return decide("CHECK", "multiple prices")
    elif listing.get("price") is not None:
        symbol = parse_price(text)[1]  # price typed by hand: guess the currency from the text
    if price is None or price <= 0:
        return decide("CHECK", "no price")

    currency = listing.get("currency") or symbol or SOURCE_CURRENCY.get(listing["source"])
    if currency not in ("EUR", "CZK"):
        return decide("CHECK", "currency unclear")

    price_eur = price / cfg["czk_per_eur"] if currency == "CZK" else price
    H = float(ref["ref_eur"])
    S = cfg["s_factor"] * H
    D = cfg["d_pct"] * H
    W = cfg["warranty_pct"] * S
    battery = battery_percent(text)
    batt = battery_cost(battery, cfg)
    res.update(battery_pct=battery, battery_eur=batt)
    trip = 0.0
    far = None  # why the seller is outside the pickup area (no alert, logged for the data)
    # Personal pickup only, about 30 min by car from home (owner, 17 Dec 2026).
    # No shipping. The trip and the time spent are part of the margin.
    radius = cfg["alert_radius_km"]
    country = "CZ" if currency == "CZK" else "SK"
    km = listing.get("distance_km")
    if km is None:
        raw = title + " " + strip_html(listing.get("description") or "")
        table = towns if towns is not None else load_towns()
        found = find_towns(raw, table)
        if len(found) == 1:
            res["town"] = found[0]
            km = table[found[0]][1]
            if len(table[found[0]]) > 2 and table[found[0]][2] in ("SK", "CZ"):
                country = table[found[0]][2]
        elif found:
            res["reasons"].append("towns:" + "/".join(found))
            near = [t for t in found if table[t][1] <= radius]
            if not near:
                far = "towns far"
    if any(has_term(term, text) for term in NO_PICKUP):
        far = "no pickup"
    elif country == "CZ" and km is None:
        far = "Czech seller"
    if km is not None:
        res["km"] = km
        if km > radius:
            far = f"{res['town'] or 'seller'} ~{km:.0f} km"
        res["handover"] = "meet"
        trip = trip_cost(km, cfg) + cfg["meet_eur"]
        res["reasons"].append(f"trip {res['town'] or 'seller'} ~{km:.0f} km {trip:.0f} €")
    else:
        # Bazoš RSS has no location and most texts name no town: budget the longest trip
        # and let the owner check the town on the listing page before writing.
        res["handover"] = "ask"
        trip = trip_cost(radius, cfg) + cfg["meet_eur"]
        res["reasons"].append(f"town unknown, trip budgeted {radius:.0f} km {trip:.0f} €")
    if far:
        res["reasons"].append(f"outside pickup area: {far}")
    P_max = max_buy(H, cfg, trip + batt)
    E = S - price_eur - cfg["C"] - D - W - cfg["F"] - cfg["r"] * price_eur - trip - batt
    res.update(price_eur=price_eur, H=H, P_max=P_max, E=E, disc_vs_H=1 - price_eur / H,
               trip_eur=trip, currency=currency, czk_per_eur=cfg["czk_per_eur"])

    if price_eur > 2 * H:
        return decide("CHECK", "price implausible")

    flags = [term for term in CHECK_FLAGS if has_term(term, text, negatable=True)]
    if flags:
        res["reasons"].append("flag:" + ",".join(flags))
    if battery is not None:
        res["reasons"].append(f"battery {battery}% ({batt:.0f} €)")
    dirty = bool(flags)

    if price_eur < cfg["scam_floor"] * H:
        if dirty:
            return decide("CHECK", "very low price")
        return decide("SCAM-RISK", "below scam floor")
    if price_eur <= P_max:
        return decide("CHECK" if dirty else ("BUY-CHECK-FAR" if far else "BUY-CHECK"))
    if price_eur <= P_max * (1 + cfg["negotiate_band"]):
        return decide("CHECK" if dirty else ("NEGOTIATE-FAR" if far else "NEGOTIATE"))
    return decide("SKIP", "above band")


def _money(value):
    return "?" if value is None else f"{value:.2f}"


def format_line(res):
    return (
        f"{res['decision']} | {res['title']} | {res['model_key'] or '?'} {res['storage_gb'] or '?'} GB"
        f" | price {_money(res['price_eur'])} € | max buy {_money(res['P_max'])} €"
        f" | profit {_money(res['E'])} € | {', '.join(res['reasons']) or '-'}"
    )


def travel_line(res):
    where = res.get("town") or "Seller"
    if res.get("km") is not None:
        return (f"{where} ~{res['km']:.0f} km from home: trip and time ~{res['trip_eur']:.0f} € "
                "are already in max buy and profit\n")
    return ("Town not in the text: open the listing and write only if it is within ~30 min of "
            f"home (trip ~{res['trip_eur']:.0f} € budgeted)\n")


def seller_message(res):
    """A ready-to-copy SMS for the seller (Slovak, or Czech for bazos.cz). The owner sends it by hand.

    BUY-CHECK: accept the asking price. NEGOTIATE: offer max buy (trip and battery
    included when known), rounded down to 10 € or 100 Kč. It asks for the checks a used phone
    needs before a meeting: IMEI and carrier lock screenshot, battery health, repairs,
    instalments, and the account sign-out at handover. Personal pickup only, no shipping."""
    if res["decision"] not in ("BUY-CHECK", "NEGOTIATE") or res["P_max"] is None:
        return None
    czech = res.get("currency") == "CZK"
    rate = res.get("czk_per_eur") or 25.0
    if res["decision"] == "BUY-CHECK":
        amount = res["price_eur"] * rate if czech else res["price_eur"]
    elif czech:
        amount = int(res["P_max"] * rate // 100 * 100)
    else:
        amount = int(res["P_max"] // 10 * 10)
    price = f"{amount:,.0f}".replace(",", " ") + (" Kč" if czech else " €")
    title = re.sub(r":\s*[\d\s]*$", "", res["title"]).strip()[:60]
    apple = (res.get("model_key") or "").startswith("iphone")
    if czech:
        offer = (f"mám zájem za Vaši cenu {price}." if res["decision"] == "BUY-CHECK"
                 else f"nabízím {price}.")
        where = ("Nastavení > Obecné > Informace" if apple else "Nastavení > O telefonu")
        account = "Apple ID (Najít iPhone)" if apple else "účtu Google a Samsung"
        return (f"Dobrý den, píšu ohledně inzerátu {title} - {offer} "
                f"Můžete mi poslat screenshot z {where} (IMEI a zámek operátora) a stav baterie v %? "
                "Byl telefon opravovaný nebo je na splátky? Při předání se prosím odhlásíte "
                f"z {account} a telefon resetujete. Kde by se dalo předat osobně? Děkuji.")
    offer = (f"mám záujem za Vašu cenu {price}." if res["decision"] == "BUY-CHECK"
             else f"ponúkam {price}.")
    where = ("Nastavenia > Všeobecné > Informácie" if apple else "Nastavenia > O telefóne")
    account = "Apple ID (Nájsť iPhone)" if apple else "účtu Google a Samsung"
    meet = ("Kde by sme sa mohli stretnúť?" if res.get("handover") == "meet"
            else "Kde sa nachádzate? Kupujem iba s osobným odberom.")
    return (f"Dobrý deň, píšem ohľadom inzerátu {title} - {offer} "
            f"Mohli by ste mi poslať screenshot z {where} (IMEI a zámok operátora) a zdravie batérie v %? "
            "Bol telefón opravovaný alebo je na splátky? Pri odovzdaní sa prosím odhlásite "
            f"z {account} a telefón resetujete. {meet} Ďakujem.")


def battery_line(res):
    if res.get("battery_pct") is None:
        return f"Battery: not in the text, {_money(res.get('battery_eur'))} € budgeted\n"
    return f"Battery: {res['battery_pct']} %, {_money(res.get('battery_eur'))} € budgeted\n"


def format_alert(res):
    disc = "?" if res["disc_vs_H"] is None else f"{res['disc_vs_H'] * 100:.1f}"
    return (
        f"{res['decision']}: {res['title']}\n"
        f"Price {_money(res['price_eur'])} € | max buy {_money(res['P_max'])} €"
        f" | {disc}% under refurbished {_money(res['H'])} € | est. profit {_money(res['E'])} €\n"
        f"{battery_line(res)}"
        f"{travel_line(res)}"
        f"{res['url']}\n"
        "Before buying: IMEI (*#06#) = screenshot, carrier lock none, Find My / Google account "
        "removed and reset in front of you, parts history, your own SIM, contract + bank transfer."
    )


def append_log(res, notified, log_path=LOG_PATH):
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        "timestamp", "source", "url", "title", "price_eur", "model_key", "storage_gb",
        "H", "P_max", "E", "disc_vs_H", "battery_pct", "decision", "reasons", "notified",
    ]
    new = not log_path.exists()
    row = dict(res, timestamp=datetime.now().isoformat(timespec="seconds"),
               reasons="; ".join(res["reasons"]), notified=notified)
    # utf-8-sig on the first write lets Excel show Slovak letters correctly.
    with open(log_path, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        if new:
            writer.writeheader()
        writer.writerow(row)


def paste():
    title = input("Title: ").strip()
    print("Description (finish with a line containing only a dot):")
    lines = []
    while (line := input()).strip() != ".":
        lines.append(line)
    url = input("URL: ").strip()

    source = None
    while source not in SOURCES:
        source = input(f"Source ({', '.join(SOURCES)}): ").strip().lower() or "other"

    while True:
        raw = input("Price (blank = read from text): ").replace(" ", "").replace(",", ".")
        try:
            price = float(raw) if raw else None
            break
        except ValueError:
            print("Type a number, for example 640")

    currencies = {"": None, "€": "EUR", "eur": "EUR", "kc": "CZK", "czk": "CZK"}
    while (raw := normalize(input("Currency EUR/CZK (blank = guess): "))) not in currencies:
        print("Type EUR or CZK, or leave it blank")

    distance = None
    while True:
        raw_km = input("Seller's distance from home in km (blank = find the town in the text): ")
        raw_km = raw_km.strip().replace(",", ".")
        try:
            distance = float(raw_km) if raw_km else None
            break
        except ValueError:
            print("Type a number of km, for example 200, or leave it blank")

    listing = {"title": title, "description": "\n".join(lines), "url": url,
               "source": source, "price": price, "currency": currencies[raw],
               "distance_km": distance}
    res = evaluate(listing, load_refs(), load_config(), date.today())
    print(format_line(res))
    if res["decision"] == "IGNORE":
        return

    notified = False
    if res["notify"]:
        notified = send(format_alert(res))
        if notified and seller_message(res):
            send(seller_message(res), prefix=False)
    append_log(res, notified)


if __name__ == "__main__":
    if sys.argv[1:] == ["--paste"]:
        paste()
    else:
        print("Usage: python evaluate.py --paste")
