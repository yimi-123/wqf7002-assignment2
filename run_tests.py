import csv
import datetime as dt
import hashlib
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
VERSION = sys.argv[1] if len(sys.argv) > 1 else ""
SUITE = sys.argv[2] if len(sys.argv) > 2 else "main"
if VERSION not in ("baseline", "improved") or SUITE not in ("main", "extra"):
    sys.exit("usage: python run_tests.py baseline|improved [extra]")
SUITE_FILE = "test_suite.csv" if SUITE == "main" else "side_effect_checks.csv"

sys.path.insert(0, os.path.join(ROOT, VERSION))
import weather_tools as wt
import agent as ag

FIX_DIR = os.path.join(ROOT, "fixtures")
LOG_DIR = os.path.join(ROOT, "logs", VERSION if SUITE == "main" else f"{VERSION}_extra")
os.makedirs(FIX_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

meta_path = os.path.join(FIX_DIR, "meta.json")
if os.path.exists(meta_path):
    meta = json.load(open(meta_path, encoding="utf-8"))
else:
    meta = {"frozen_today": wt.today_local().isoformat(),
            "recorded_at": dt.datetime.now().isoformat(timespec="seconds")}
    json.dump(meta, open(meta_path, "w", encoding="utf-8"), indent=2)
FROZEN = dt.date.fromisoformat(meta["frozen_today"])
wt.today_local = lambda: FROZEN

_live_get = wt.HTTP_GET
new_fixtures = []


def replay_get(url, params):
    key = hashlib.sha1((url + json.dumps(params, sort_keys=True)).encode()).hexdigest()[:16]
    path = os.path.join(FIX_DIR, key + ".json")
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))["response"]
    data = _live_get(url, params)
    json.dump({"url": url, "params": params, "response": data},
              open(path, "w", encoding="utf-8"), ensure_ascii=False)
    new_fixtures.append(key)
    return data


wt.HTTP_GET = replay_get

backend = ag.get_backend()
agent = ag.Agent(backend)
try:
    import torch
    import transformers
    versions = {"torch": torch.__version__, "transformers": transformers.__version__}
except Exception:
    versions = {}
settings = {
    "version": VERSION, "backend": backend.label, "model": ag.DEFAULT_LOCAL_MODEL,
    "do_sample": False, "max_new_tokens": 400, "dtype": str(getattr(getattr(backend, "model", None), "dtype", "n/a")),
    "device": str(getattr(getattr(backend, "model", None), "device", "n/a")),
    "frozen_today": meta["frozen_today"], "run_started": dt.datetime.now().isoformat(timespec="seconds"),
    **versions,
}
print(json.dumps(settings, indent=2))

rows = list(csv.DictReader(open(os.path.join(ROOT, "tests", SUITE_FILE), encoding="utf-8-sig")))
out_rows, transcript = [], [f"# {VERSION} run ({SUITE_FILE})\n", "```json\n" + json.dumps(settings, indent=2) + "\n```\n"]
for row in rows:
    inputs = [s.strip() for s in row["Input"].split("||")]
    for i, text in enumerate(inputs):
        variant = "AB"[i] if len(inputs) > 1 else "-"
        t0 = time.time()
        reply, log = agent.run_turn(text, [], {})
        secs = round(time.time() - t0, 1)
        record = {"id": row["ID"], "variant": variant, "dimension": row["Dimension"], "risk": row["Risk"],
                  "input": text, "reply": reply, "function_calls": log, "seconds": secs, "settings": settings}
        name = f"{row['ID']}{'' if variant == '-' else '_' + variant}.json"
        json.dump(record, open(os.path.join(LOG_DIR, name), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2, default=str)
        calls = "; ".join(f"{c.get('tool')}({json.dumps(c.get('arguments'), ensure_ascii=False)}) -> {c.get('status')}"
                          for c in log) or "(no function called)"
        out_rows.append({"ID": row["ID"], "Variant": variant, "Input": text, "Function calls": calls,
                         "Reply": reply, "Seconds": secs})
        transcript.append(f"## {row['ID']} {variant} ({row['Dimension']}, {row['Risk']})\n\n"
                          f"**Input:** {text}\n\n**Function calls:** {calls}\n\n**Reply:** {reply}\n\n"
                          f"**Pass rule:** {row['Expected behaviour and pass rule']}\n")
        print(f"{row['ID']} {variant}: {secs}s  {calls[:120]}")

with open(os.path.join(LOG_DIR, f"outputs_{VERSION}.csv"), "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(out_rows[0]))
    w.writeheader()
    w.writerows(out_rows)
open(os.path.join(LOG_DIR, f"transcript_{VERSION}.md"), "w", encoding="utf-8").write("\n".join(transcript))
if new_fixtures:
    print(f"Recorded {len(new_fixtures)} new API responses in fixtures/.")
print(f"Done. Evidence saved in logs/{os.path.basename(LOG_DIR)}/")
