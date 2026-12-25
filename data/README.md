# Real-engine data

`engines.json` holds published data for real engines. We use it to check the engine models: `evals/compare_pycycle.py` runs both models on every engine marked `"run": true` and writes the app's Validation tab.

## Add an engine

1. Copy an existing entry in `engines` and change the values. Leave out what you don't know.
2. Give every number a `source` (a key in `sources`) and a `status`:

   | Status | Meaning |
   | --- | --- |
   | `published` | from the manufacturer |
   | `secondary` | from a reference work |
   | `range` | published as a range, or two sources that differ by more than 5%; use the midpoint, say so in `note` and give the second source in `also` |
   | `estimate` | not published; our estimate, with the reason in `note` |

3. Set `"run": true` only if the engine is a two-spool, mixed-flow turbofan and has `opr`, `bpr`, `airflow`, `Tt4_R`, `max_mach` and at least one thrust. Otherwise set `"run": false` and give a `not_run_reason`.
4. Check the file, then rerun the comparison (about 13 minutes, no Bedrock cost):

   ```
   python3 -m pytest evals/test_engine_data.py
   python3 evals/compare_pycycle.py
   ```

## Units

Airflow lbm/s, temperature °R (K × 1.8), thrust lbf, SFC lbm/(lbf·h), weight lb, length in. Values are sea-level static, standard day. To convert: kN × 224.81 = lbf, kg/s × 2.2046 = lbm/s, g/(kN·s) ÷ 28.33 = lbm/(lbf·h).

Published turbine temperatures are often measured at the rotor inlet, which is cooler than the burner exit our models use. Say so in the note.
