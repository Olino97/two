"""Acceptance tests for evaluate.py, used-phone version (17 Dec 2026).

Config and reference prices are copied here on purpose, so that the weekly price update and
later config changes do not break the tests.
"""
import csv
import json
from datetime import date
from pathlib import Path

from evaluate import (battery_percent, evaluate, format_alert, load_towns, match_model,
                      normalize, seller_message)

BASE = Path(__file__).resolve().parent.parent
TOWNS = load_towns(Path(__file__).parent / "samples" / "towns_test.csv")  # made-up towns
TODAY = date(2026, 12, 21)
CFG = {
    "s_factor": 0.85, "C": 30, "d_pct": 0.01, "F": 0, "r": 0.04, "pi": 50, "warranty_pct": 0.07,
    "battery_swap_eur": 100, "battery_unknown_eur": 35, "battery_swap_below": 85,
    "battery_ok_from": 90, "czk_per_eur": 25.0, "max_ref_age_days": 7, "negotiate_band": 0.15,
    "scam_floor": 0.40, "notify_on": ["BUY-CHECK", "NEGOTIATE"],
    "travel_eur_per_km": 0.20, "meet_eur": 10, "alert_radius_km": 35,
}


def refs(checked_on="2026-12-21"):
    prices = {"iphone15pro_256": 719, "s24ultra_256": 584, "iphone16promax_256": 725}
    return {k: {"ref_eur": str(v), "checked_on": checked_on} for k, v in prices.items()}


def run(title, price=None, description="", source="bazos.sk", ref_date="2026-12-21"):
    listing = {"title": title, "description": description, "url": "https://example.test/1",
               "source": source, "price": price, "currency": None}
    return evaluate(listing, refs(ref_date), CFG, TODAY, towns=TOWNS)


# --- margin -------------------------------------------------------------------------------

def test_01_local_buy_check_with_good_battery():
    res = run("iPhone 15 Pro 256GB", 450, "Batéria 92 %, osobný odber Hometown")
    assert res["decision"] == "BUY-CHECK"
    assert res["notify"] is True
    assert res["battery_pct"] == 92 and res["battery_eur"] == 0
    # S 611.15 - C 30 - D 7.19 - warranty 42.78 - profit 50 - trip/time 10, / 1.04
    assert round(res["P_max"], 2) == 453.06
    assert round(res["E"], 2) == 53.18


def test_02_weak_battery_costs_a_new_one():
    res = run("iPhone 15 Pro 256GB", 450, "Batéria 80 %, Hometown")
    assert res["battery_eur"] == 100
    assert round(res["P_max"], 2) == 356.90
    assert res["decision"] == "SKIP"


def test_03_unknown_town_budgets_the_longest_trip_and_asks():
    res = run("iPhone 15 Pro 256GB", 400, "Predám, plne funkčný.")
    assert res["handover"] == "ask"
    assert res["trip_eur"] == 24  # 2 x 35 km x 0.20 € + 10 € time
    assert res["battery_eur"] == 35
    assert round(res["P_max"], 2) == 405.94
    assert res["decision"] == "BUY-CHECK"
    assert "Kde sa nachádzate? Kupujem iba s osobným odberom." in seller_message(res)
    assert "within ~30 min" in format_alert(res)


def test_04_negotiate_offer_rounded_down():
    res = run("iPhone 15 Pro 256GB", 480, "batéria 92% Hometown")
    assert res["decision"] == "NEGOTIATE"
    assert "ponúkam 450 €." in seller_message(res)


# --- pickup area (about 30 min by car from home) ------------------------------------------

def test_05_town_30_km_away_is_inside_the_area():
    res = run("iPhone 15 Pro 256GB", 420, "batéria 92%, odber Neartown")
    assert res["km"] == 30 and res["decision"] == "BUY-CHECK"
    assert round(res["trip_eur"], 2) == 22.0


def test_06_far_town_is_logged_but_not_alerted():
    res = run("iPhone 15 Pro 256GB", 300, "batéria 95%, osobný odber Bigcity")
    assert res["decision"] in ("BUY-CHECK-FAR", "NEGOTIATE-FAR")
    assert res["notify"] is False
    assert seller_message(res) is None


def test_07_czech_listing_without_town_is_far():
    res = run("iPhone 15 Pro 256GB: 9 000", source="bazos.cz")
    assert res["decision"].endswith("-FAR")
    assert res["notify"] is False


def test_08_shipping_only_is_far():
    res = run("iPhone 15 Pro 256GB", 380, "Hometown, posielam len poštou")
    assert "outside pickup area: no pickup" in res["reasons"]
    assert res["notify"] is False


# --- listing filters ------------------------------------------------------------------------

def test_09_sealed_phone_belongs_to_phone_deals():
    res = run("iPhone 15 Pro 256GB nový zapečatený", 600)
    assert res["decision"] == "SKIP"
    assert "sealed (phone-deals)" in res["reasons"]


def test_10_negated_damage_is_fine_real_damage_is_check():
    assert run("iPhone 15 Pro 256GB", 400, "Hometown, nikdy nebol poškodený ani opravovaný")[
        "decision"] == "BUY-CHECK"
    res = run("iPhone 15 Pro 256GB", 400, "Hometown, prasknutý displej")
    assert res["decision"] == "CHECK"
    assert any(r.startswith("flag:") for r in res["reasons"])


def test_11_instalments_are_check():
    assert run("iPhone 15 Pro 256GB", 400, "Hometown, ešte na splátky")["decision"] == "CHECK"


def test_12_wanted_ad_and_parts():
    assert run("Kúpim iPhone 15 Pro 256GB")["decision"] == "SKIP"
    assert run("iPhone 15 Pro 256GB na diely", 150)["decision"] == "SKIP"


def test_13_scam_floor():
    res = run("iPhone 15 Pro 256GB", 250, "Hometown")  # under 40 % of 719 €
    assert res["decision"] == "SCAM-RISK"
    assert res["notify"] is False


def test_14_reference_problems():
    assert "stale ref" in run("iPhone 15 Pro 256GB", 400, ref_date="2026-12-10")["reasons"]
    assert "no reference" in run("iPhone 15 Pro 512GB", 400)["reasons"]
    assert "storage unclear" in run("iPhone 15 Pro", 400)["reasons"]


# --- parsing --------------------------------------------------------------------------------

def test_15_models():
    assert match_model(normalize("iPhone 15 Pro Max 256")) == ["iphone15promax"]
    assert match_model(normalize("iPhone 15 Pro 256")) == ["iphone15pro"]
    assert match_model(normalize("iPhone 14 Plus")) == ["iphone14plus"]
    assert match_model(normalize("iPhone 16e")) == ["iphone16e"]
    assert match_model(normalize("Samsung S928B 256GB")) == ["s24ultra"]
    assert match_model(normalize("Galaxy S24 FE")) == ["s24other"]
    assert match_model(normalize("Galaxy S25 Ultra")) == ["s25ultra"]
    assert match_model(normalize("iPhone 13 Pro")) == []


def test_16_battery_percent():
    assert battery_percent(normalize("Zdravie batérie: 91%")) == 91
    assert battery_percent(normalize("Zdravím, batéria 87 %, kryt")) == 87
    assert battery_percent(normalize("Battery health 100%")) == 100
    assert battery_percent(normalize("100% funkčný, zľava 20 %")) is None


def test_17_samsung_sms_asks_for_google_account():
    res = run("Samsung Galaxy S24 Ultra 256GB", 330, "batéria 95 %, Hometown")
    assert res["decision"] == "BUY-CHECK"
    sms = seller_message(res)
    assert "Nastavenia > O telefóne" in sms and "Google a Samsung" in sms
    assert "Kde by sme sa mohli stretnúť?" in sms


def test_18_iphone_sms_asks_for_screenshots():
    res = run("iPhone 15 Pro 256GB", 450, "batéria 92%, Hometown")
    sms = seller_message(res)
    assert sms.startswith("Dobrý deň, píšem ohľadom inzerátu iPhone 15 Pro 256GB - mám záujem za Vašu cenu 450 €.")
    assert "Nastavenia > Všeobecné > Informácie (IMEI a zámok operátora)" in sms
    assert "Apple ID (Nájsť iPhone)" in sms


# --- real files -----------------------------------------------------------------------------

def test_19_real_config_and_ref_file():
    cfg = json.loads((BASE / "config.json").read_text(encoding="utf-8"))
    for key in CFG:
        assert key in cfg, key
    with open(BASE / "ref_prices.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    keys = {r["model_key"] for r in rows}
    assert {"iphone15pro_256", "iphone16promax_256", "s24ultra_256", "s25ultra_256"} <= keys
    assert all(r["ref_url"].startswith("https://") for r in rows)


def test_20_missing_towns_file_means_unknown_town(tmp_path):
    assert load_towns(tmp_path / "none.csv") == {}
    listing = {"title": "iPhone 15 Pro 256GB", "description": "Hometown", "url": "u",
               "source": "bazos.sk", "price": 400, "currency": None}
    res = evaluate(listing, refs(), CFG, TODAY, towns={})
    assert res["handover"] == "ask"
