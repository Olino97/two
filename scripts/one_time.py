"""One-time: turn one feed back on, only if its last disable was caused by a 5xx answer."""
import json
import re
import sys
from pathlib import Path

name, data = sys.argv[1], Path(sys.argv[2])
state_path = data / "state.json"
state = json.loads(state_path.read_text(encoding="utf-8"))
feed = state["feeds"][name]
lines = (data / "log" / "poll.log").read_text(encoding="utf-8").splitlines()
hits = [line for line in lines if f" {name} disabled: " in line]
status = re.search(r"\(status (\d{3})", hits[-1]) if hits else None
code = int(status.group(1)) if status else None
print(f"disabled now: {feed['disabled']}, last status: {code}, at: {hits[-1][:25] if hits else None}")
if feed["disabled"] and code and 500 <= code < 600:
    feed["disabled"], feed["errors"] = False, 0
    temp = state_path.with_name("state.json.tmp")
    temp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    temp.replace(state_path)
    print("result: turned back on")
else:
    print("result: left as it was")
