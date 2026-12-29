# WQF7002 Assignment 2 - Audit of Sun & Shade Planner

| Path | Content |
| --- | --- |
| `baseline/` | Assignment 1 code, unchanged |
| `improved/` | Copy of the baseline with two new fixes (`human_handoff.py`, `request_normaliser.py`) |
| `tests/test_suite.csv` | The 10 audit tests, pass rules and results |
| `tests/side_effect_checks.csv` | 8 supplementary checks for side effects of the fixes, not counted in the pass rates |
| `tests/risk_register.csv` | Risk register |
| `fixtures/` | Recorded weather responses and the frozen date, used by every run |
| `logs/` | Replies and function-call logs of every run |
| `run_tests.py` | Test script |

## Run

```
pip install -r requirements.txt
python run_tests.py baseline
python run_tests.py improved
python run_tests.py baseline extra
python run_tests.py improved extra
```

Offline unit tests: `cd improved` and `python -m pytest -q test_offline.py test_fixes.py`.

## Note on the logs

The logs in `logs/baseline/` show `"dtype": "float32 on CPU"`. This was a fixed label in the first version of `run_tests.py`, not a measured value. The model ran on the GPU, as the `backend` field in the same logs shows. The script now records the actual precision and device, and the later runs of the same baseline code (`logs/baseline_extra/`) show `torch.bfloat16` on `cuda:0`. The original logs were not edited.
