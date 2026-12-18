"""The summary merges the laptop and cloud logs. git is never run here."""
from datetime import datetime

from summary import summary

HEADER = "timestamp,url,title,price_eur,model_key,storage_gb,decision\n"


def write_log(folder, rows):
    folder.mkdir()
    now = datetime.now().isoformat(timespec="seconds")
    lines = [f"{now},{url},x,{price},iphone17,256,{decision}\n" for url, price, decision in rows]
    (folder / "evaluations.csv").write_text(HEADER + "".join(lines), encoding="utf-8-sig")


def test_merges_and_counts_each_url_once(tmp_path):
    write_log(tmp_path / "laptop", [("https://a", 640, "BUY-CHECK"), ("", 700, "CHECK")])
    write_log(tmp_path / "cloud", [("https://a", 500, "SKIP"),
                                   ("https://b", 600, "BUY-CHECK"), ("", 710, "CHECK")])

    text = summary(7, tmp_path / "laptop", tmp_path / "cloud")

    assert "4 listings logged" in text
    assert "BUY-CHECK listings: 2" in text
    assert "  CHECK: 2" in text.splitlines()
    # 500 would show here if the cloud row for https://a had replaced the laptop row.
    assert "iphone17 256 GB: 600.00" in text
