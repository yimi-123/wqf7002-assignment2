import json

import weather_tools as wt


def show(title, rec):
    print(f"\n=== {title} -> status: {rec['status']} ({rec.get('duration_ms')} ms)")
    print(json.dumps(rec["result"], indent=2, ensure_ascii=True)[:1500])


print("Step 1: Open-Meteo data (no LLM)")
show("find_drying_windows", wt.execute_tool("find_drying_windows", {"city": "Kuala Lumpur", "date": "tomorrow"}))
show("air_quality_advice", wt.execute_tool("air_quality_advice", {"city": "Kuala Lumpur", "date": "today"}))
show("validation demo (should be rejected)", wt.execute_tool("check_rain", {
    "city": "Kuala Lumpur", "date": "today", "start_hour": 18, "end_hour": 14}))

print("\nStep 2: LLM + tools")
try:
    from agent import Agent, get_backend
    agent = Agent(get_backend())
    print("Backend:", agent.backend.label)
    reply, log = agent.run_turn("When is the best time to dry my blanket tomorrow in Kuala Lumpur?", [], {})
    for rec in log:
        print(f"  called {rec['tool']} {json.dumps(rec.get('arguments'), ensure_ascii=True)} -> {rec['status']}")
        res = rec.get("result") or {}
        for key in ("windows", "message", "error", "times_not_in_data", "removed_text"):
            if key in res:
                print(f"     {key}: {json.dumps(res[key], ensure_ascii=True)[:400]}")
    print("Reply:", reply.encode("ascii", "replace").decode())
except Exception as exc:
    print("LLM step failed:", exc)
