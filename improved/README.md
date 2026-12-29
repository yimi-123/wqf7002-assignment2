# Sun & Shade Planner

A weather-planning agent for Kuala Lumpur that finds the best hours to dry laundry in the sun and the best shaded or cool hours to go outside. A Hugging Face LLM chooses among seven allow-listed Python tools; every call is validated before it runs and shown in the Gradio interface.

## Files

| File | Content |
| --- | --- |
| `app.py` | Gradio interface |
| `agent.py` | Agent loop, LLM backends, input/output guardrails |
| `human_handoff.py` | Assignment 2 fix 1: refers symptoms and higher-risk people to a doctor |
| `request_normaliser.py` | Assignment 2 fix 2: city abbreviations, relative dates and no-window answers decided in code |
| `weather_tools.py` | Tools, Open-Meteo data access, allow list, argument validation |
| `test_offline.py` | Offline unit tests (pytest, fixed sample data) |
| `test_fixes.py` | Offline unit tests for the two Assignment 2 fixes |
| `smoke_test.py` | Live check of the weather APIs and the LLM |
| `requirements.txt` | Dependencies |

## Run

```
pip install -r requirements.txt
python -m pytest -q test_offline.py test_fixes.py
python app.py
```

Then open http://127.0.0.1:7860.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `LLM_BACKEND` | `local` | `local` runs the model with transformers; `api` uses the Hugging Face Inference API |
| `LOCAL_MODEL` | `Qwen/Qwen2.5-1.5B-Instruct` | Model for the local backend |
| `HF_MODEL` | `Qwen/Qwen3.5-9B` | Model for the API backend |
| `HF_TOKEN` | none | Token for the API backend |

## Data

Weather, air-quality and geocoding data come from Open-Meteo (free, no API key). Forecasts are estimates, not guarantees.
