"""Telegram sender. `python notify.py "test"` or `python notify.py --find-chat`."""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).parent
ENV_PATH = BASE / ".env"
LOG_PATH = BASE / "log" / "notify_errors.log"


def read_env():
    env = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip()
    # Environment variables win over .env (the cloud copy has no .env file).
    for key in ("TG_TOKEN", "TG_CHAT"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def call_api(token, method, params=None):
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = urllib.parse.urlencode(params).encode() if params else None
    with urllib.request.urlopen(url, data=data, timeout=10) as response:
        return json.load(response)


def describe(error):
    # Never use str(error): some errors contain the URL, and the URL contains the token.
    return f"{type(error).__name__} {getattr(error, 'code', '')}".strip()


def send(text, prefix=True, html=False):
    """prefix=False leaves out "[laptop]"/"[cloud]", for text meant to be copied as it is.
    html=True lets Telegram show <b>bold</b> text."""
    if prefix:
        text = f"[{os.environ.get('PHONE_DEALS_RUNNER') or 'laptop'}] {text}"
    env = read_env()
    token, chat = env.get("TG_TOKEN"), env.get("TG_CHAT")
    if not token or not chat:
        if os.environ.get("PHONE_DEALS_RUNNER") in ("cloud", "used"):
            # The repository is public, so are its run logs: never print listings there.
            print("[DRY-RUN] Telegram secrets missing, message not printed.")
            return False
        print(f"[DRY-RUN] {text}")
        return True
    try:
        params = {"chat_id": chat, "text": text}
        if html:
            params["parse_mode"] = "HTML"
        call_api(token, "sendMessage", params)
        return True
    except Exception as error:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} sendMessage failed: {describe(error)}\n")
        return False


def find_chat():
    token = read_env().get("TG_TOKEN")
    if not token:
        print("Put TG_TOKEN=<token from @BotFather> into the .env file first.")
        return
    try:
        updates = call_api(token, "getUpdates")["result"]
    except Exception as error:
        print(f"Telegram request failed: {describe(error)}. Check TG_TOKEN in .env.")
        return
    chats = {u["message"]["chat"]["id"]: u["message"]["chat"].get("first_name", "")
             for u in updates if "message" in u}
    if not chats:
        print("No chats yet. Send any message (for example 'hi') to your bot, then run this again.")
    for chat_id, name in chats.items():
        print(f"TG_CHAT={chat_id}   ({name})")


if __name__ == "__main__":
    if sys.argv[1:] == ["--find-chat"]:
        find_chat()
    elif len(sys.argv) == 2:
        if not send(sys.argv[1]):
            print(f"Not sent. See {LOG_PATH}")
    else:
        print('Usage: python notify.py "test"   or   python notify.py --find-chat')
