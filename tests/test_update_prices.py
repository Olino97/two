"""Acceptance test for update_prices.py (CLAUDE.md, step 6). No browser is opened."""
import csv
from datetime import date

import update_prices

ORIGINAL = (
    "model_key,display_name,storage_gb,ref_eur,ref_url,checked_on,note\n"
    "a_256,Phone A,256,870,https://example.test/a,2026-01-01,note\n"
    "b_256,Phone B,256,1140,https://example.test/b,2026-01-01,\n"
    "c_256,Phone C,256,975,https://example.test/c,2026-01-01,\n"
)


def test_prices_dates_and_backup(tmp_path, monkeypatch):
    path = tmp_path / "ref_prices.csv"
    path.write_text(ORIGINAL, encoding="utf-8")
    opened = []
    typed = iter(["849,90", "abc", "1100.00", ""])  # comma, a typo, dot, Enter
    monkeypatch.setattr("webbrowser.open", opened.append)
    monkeypatch.setattr("builtins.input", lambda prompt: next(typed))

    update_prices.update(path)

    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["ref_eur"] for r in rows] == ["849.90", "1100", "975"]
    assert [r["checked_on"] for r in rows] == [date.today().isoformat()] * 3
    assert rows[0]["note"] == "note"
    assert list(rows[0]) == ORIGINAL.splitlines()[0].split(",")
    assert opened == [f"https://example.test/{letter}" for letter in "abc"]
    assert (tmp_path / "ref_prices.bak.csv").read_text(encoding="utf-8") == ORIGINAL


def test_facebook_limits(capsys):
    # Used-phone settings of 17 Dec 2026, copied so later updates do not break the test.
    # The limit leaves out trip and battery, so it is the upper bound for a saved search.
    prices = [("Apple iPhone 15 Pro 256GB", 719), ("Apple iPhone 16 Pro Max 256GB", 725),
              ("Samsung Galaxy S24 Ultra 12/256GB", 584)]
    cfg = {"s_factor": 0.85, "C": 30, "d_pct": 0.01, "F": 0, "r": 0.04, "pi": 50,
           "warranty_pct": 0.07, "negotiate_band": 0.15}

    update_prices.print_limits(
        [{"display_name": name, "ref_eur": str(price)} for name, price in prices], cfg)

    # 15 Pro: (611.15 - 30 - 7.19 - 42.78 - 50) / 1.04 = 462.67, x 1.15 = 532
    assert capsys.readouterr().out.strip().splitlines()[1:] == [
        "iPhone 15 Pro 256GB: 532 €",
        "iPhone 16 Pro Max 256GB: 537 €",
        "Samsung Galaxy S24 Ultra 12/256GB: 416 €",
    ]


def _with_new_row(tmp_path, monkeypatch, answers):
    original = ORIGINAL + "d_512,Phone D,512,,https://example.test/d,,new\n"
    path = tmp_path / "ref_prices.csv"
    path.write_text(original, encoding="utf-8")
    typed = iter(answers)
    monkeypatch.setattr("webbrowser.open", lambda url: None)
    monkeypatch.setattr("builtins.input", lambda prompt: next(typed))
    update_prices.update(path)
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_new_row_gets_a_price(tmp_path, monkeypatch, capsys):
    # 17 Dec 2026: a new row with no price yet gets its first price.
    rows = _with_new_row(tmp_path, monkeypatch, ["", "", "", "1149"])
    assert rows[3]["ref_eur"] == "1149"
    assert rows[3]["checked_on"] == date.today().isoformat()
    assert "Phone D: " in capsys.readouterr().out  # now in the Facebook limits


def test_new_row_left_blank(tmp_path, monkeypatch, capsys):
    # Enter on a row with no price leaves it blank (still no alerts) and the others are saved.
    rows = _with_new_row(tmp_path, monkeypatch, ["900", "", "", ""])
    assert rows[0]["ref_eur"] == "900"
    assert rows[3]["ref_eur"] == "" and rows[3]["checked_on"] == ""
    out = capsys.readouterr().out
    assert "Left without a price" in out
    assert "Phone D: " not in out  # skipped in the Facebook limits
