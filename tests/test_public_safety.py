"""The repository is PUBLIC (owner, 17 Dec 2026). These checks run with every test run and
fail if a file that would be committed contains a secret, data or a private file."""
import hashlib
import re
import subprocess
import unicodedata
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
ALLOWED_CSV = {"ref_prices.csv", "towns_test.csv"}
# Personal words that must never be public (owner's rule 5): name, logins and home city.
# Stored as hashes so this public file does not contain them either.
PRIVATE_WORD_HASHES = {"7dfef7aed2105b7e", "086971a00ac9383c", "d8f9c02e07295573"}
PRIVATE_PREFIX_HASHES = {5: {"dcbbe1af4fe6cfde"}}  # city name in any grammatical case
SECRET_PATTERNS = [
    (r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b", "Telegram bot token"),
    (r"\bgh[pousr]_[A-Za-z0-9]{30,}\b", "GitHub token"),
    (r"\bgithub_pat_[A-Za-z0-9_]{30,}\b", "GitHub token"),
    (r"(?m)^[ \t]*(TG_TOKEN|TG_CHAT|DATA_KEY)[ \t]*=[ \t]*\S+", "secret value assigned"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key"),
    (r"\b\d{15}\b", "15-digit number (IMEI?)"),
]


def files_to_commit():
    """Tracked files plus untracked ones that .gitignore does not exclude."""
    try:
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                             cwd=BASE, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        out = "\n".join(str(p.relative_to(BASE)) for p in BASE.rglob("*") if p.is_file()
                        and ".git" not in p.parts and ".venv" not in p.parts)
    return [line for line in out.splitlines() if line]


def test_no_private_files():
    bad = []
    for name in files_to_commit():
        path = Path(name)
        if path.name == ".env" or path.suffix in (".enc", ".xlsx", ".docx", ".pdf"):
            bad.append(name)
        elif path.parts[0] in ("cloud", "log", "private", "notes"):
            bad.append(name)
        elif path.suffix == ".csv" and path.name not in ALLOWED_CSV:
            bad.append(name)
        elif path.name in ("state.json", "evaluations.csv", "poll.log"):
            bad.append(name)
    assert bad == [], f"must not be in the public repo: {bad}"


def _hash(word):
    return hashlib.sha256(word.encode()).hexdigest()[:16]


def private_words(text):
    """Words of the text that are on the private list (accents and case ignored)."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    found = set()
    for word in re.findall(r"[a-z0-9_]+", text):
        if _hash(word) in PRIVATE_WORD_HASHES:
            found.add(word)
        for length, hashes in PRIVATE_PREFIX_HASHES.items():
            if len(word) >= length and _hash(word[:length]) in hashes:
                found.add(word)
    return found


def test_no_personal_words():
    found = []
    for name in files_to_commit():
        path = BASE / name
        if path.is_file():
            words = private_words(name + " " + path.read_text(encoding="utf-8", errors="ignore"))
            if words:
                found.append(f"{name}: {len(words)} private word(s)")
    assert found == [], f"personal data in public files: {found}"


def test_no_secrets_in_files():
    found = []
    for name in files_to_commit():
        path = BASE / name
        if not path.is_file() or name.endswith("test_public_safety.py"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern, what in SECRET_PATTERNS:
            if re.search(pattern, text):
                found.append(f"{name}: {what}")
    assert found == [], f"possible secrets: {found}"
