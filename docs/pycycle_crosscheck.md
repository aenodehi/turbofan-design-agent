# pyCycle cross-check

Generated 2026-12-23 by `evals/compare_pycycle.py`. Basic = Mattingly single-spool, constant cp (Engine_Sizing_Agent); pyCycle = NASA pyCycle two-spool, real gas (Engine_PyCycle_Agent). Same inputs and assumptions in both models; airflow 100 lbm/s.

## A. Same design points

| Case | Fs basic | Fs pyCycle | ΔFs % | TSFC basic | TSFC pyCycle | ΔTSFC % | BPR basic | BPR pyCycle | ΔBPR % | f basic | f pyCycle |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Cruise M0.9 36k dry | 46.71 | 46.01 | -1.5 | 0.8579 | 0.7394 | -13.8 | 2.357 | 2.421 | +2.7 | 0.0374 | 0.0323 |
| Cruise M0.9 36k AB | 106.31 | 107.93 | +1.5 | 1.9508 | 1.7900 | -8.2 | 2.357 | 2.421 | +2.7 | 0.0374 | 0.0323 |
| Cruise M0.9 high OPR | 61.47 | 60.51 | -1.6 | 0.9201 | 0.7839 | -14.8 | 1.238 | 1.287 | +4.0 | 0.0352 | 0.0301 |
| Cruise M0.9 low OPR | 33.86 | 33.25 | -1.8 | 0.8303 | 0.7120 | -14.3 | 3.598 | 3.653 | +1.5 | 0.0359 | 0.0306 |
| Sea-level static dry | 68.42 | 67.88 | -0.8 | 0.7036 | 0.5925 | -15.8 | 1.609 | 1.675 | +4.1 | 0.0349 | 0.0299 |
| Sea-level static AB | 113.07 | 114.31 | +1.1 | 1.8014 | 1.6540 | -8.2 | 1.609 | 1.674 | +4.0 | 0.0349 | 0.0299 |
| SLS hot day (+40 F) dry | 71.52 | 70.91 | -0.9 | 0.7514 | 0.6257 | -16.7 | 1.235 | 1.304 | +5.6 | 0.0334 | 0.0284 |
| Supersonic M1.6 40k AB | 109.67 | 111.80 | +1.9 | 1.8198 | 1.6560 | -9.0 | 0.980 | 1.051 | +7.2 | 0.0322 | 0.0272 |
| Supersonic M1.6 40k dry | 45.08 | 44.09 | -2.2 | 1.0554 | 0.9115 | -13.6 | 1.799 | 1.901 | +5.7 | 0.0370 | 0.0324 |
| M0.9 with cooling + bleed | 47.05 | 46.16 | -1.9 | 0.8899 | 0.7534 | -15.3 | 1.778 | 1.895 | +6.5 | 0.0374 | 0.0280 |
| M0.9 with power extraction | 47.33 | 46.62 | -1.5 | 0.8799 | 0.7583 | -13.8 | 2.230 | 2.292 | +2.8 | 0.0374 | 0.0323 |
| Low Tt4 2800 R | 41.26 | 40.29 | -2.4 | 0.8652 | 0.7267 | -16.0 | 2.155 | 2.173 | +0.8 | 0.0313 | 0.0258 |

## B. Real engines

Sea-level static, standard day; cooling 12% and bleed 1.5% of core air; fan pressure ratio solved in each model so its bypass ratio equals the published one.

| Engine | Quantity | Published | Basic | Error % | pyCycle | Error % |
| --- | --- | --- | --- | --- | --- | --- |
| F100-PW-229 | Dry thrust, lbf | 17800 | 19142 | +7.5 | 19421 | +9.1 |
| F100-PW-229 | Dry SFC, lbm/(lbf·h) | 0.76 | 0.833 | +9.6 | 0.666 | -12.3 |
| F100-PW-229 | Afterburning thrust, lbf | 29100 | 29566 | +1.6 | 30323 | +4.2 |
| F100-PW-229 | Fan PR (solved) | — | 4.15 | | 4.32 | |
| F110-GE-129 | Afterburning thrust, lbf | 29000 | 30757 | +6.1 | 31574 | +8.9 |
| F110-GE-129 | Fan PR (solved) | — | 3.63 | | 3.78 | |
| EJ200 | Dry thrust, lbf | 13500 | 14835 | +9.9 | 15146 | +12.2 |
| EJ200 | Dry SFC, lbm/(lbf·h) | 0.775 | 0.894 | +15.4 | 0.752 | -3.0 |
| EJ200 | Afterburning thrust, lbf | 20250 | 21277 | +5.1 | 21762 | +7.5 |
| EJ200 | Fan PR (solved) | 4.20 | 4.85 | | 5.03 | |

Run time 409 s.
