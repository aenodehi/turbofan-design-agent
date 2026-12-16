# pyCycle cross-check

Generated 2026-12-16 by `evals/compare_pycycle.py`. Basic = Mattingly single-spool, constant cp (Engine_Sizing_Agent); pyCycle = NASA pyCycle two-spool, real gas (Engine_PyCycle_Agent). Same inputs and assumptions in both models; airflow 100 lbm/s.

## A. Same design points

| Case | Fs basic | Fs pyCycle | ΔFs % | TSFC basic | TSFC pyCycle | ΔTSFC % | BPR basic | BPR pyCycle | ΔBPR % | f basic | f pyCycle |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Cruise M0.9 36k dry | 47.39 | 46.01 | -2.9 | 0.8455 | 0.7394 | -12.5 | 2.357 | 2.421 | +2.7 | 0.0374 | 0.0323 |
| Cruise M0.9 36k AB | 107.58 | 107.93 | +0.3 | 1.9279 | 1.7900 | -7.2 | 2.357 | 2.421 | +2.7 | 0.0374 | 0.0323 |
| Cruise M0.9 high OPR | 62.25 | 60.51 | -2.8 | 0.9086 | 0.7839 | -13.7 | 1.238 | 1.287 | +4.0 | 0.0352 | 0.0301 |
| Cruise M0.9 low OPR | 34.47 | 33.25 | -3.5 | 0.8156 | 0.7120 | -12.7 | 3.598 | 3.653 | +1.5 | 0.0359 | 0.0306 |
| Sea-level static dry | 69.15 | 67.88 | -1.8 | 0.6961 | 0.5925 | -14.9 | 1.609 | 1.675 | +4.1 | 0.0349 | 0.0299 |
| Sea-level static AB | 114.31 | 114.31 | -0.0 | 1.7818 | 1.6540 | -7.2 | 1.609 | 1.674 | +4.0 | 0.0349 | 0.0299 |
| SLS hot day (+40 F) dry | 72.29 | 70.91 | -1.9 | 0.7435 | 0.6257 | -15.8 | 1.235 | 1.304 | +5.6 | 0.0334 | 0.0284 |
| Supersonic M1.6 40k AB | 110.98 | 111.80 | +0.7 | 1.7982 | 1.6560 | -7.9 | 0.980 | 1.051 | +7.2 | 0.0322 | 0.0272 |
| Supersonic M1.6 40k dry | 45.86 | 44.09 | -3.9 | 1.0375 | 0.9115 | -12.1 | 1.799 | 1.901 | +5.7 | 0.0370 | 0.0324 |
| M0.9 with cooling + bleed | 47.74 | 46.16 | -3.3 | 0.8771 | 0.7534 | -14.1 | 1.778 | 1.895 | +6.5 | 0.0374 | 0.0280 |
| M0.9 with power extraction | 48.02 | 46.62 | -2.9 | 0.8672 | 0.7583 | -12.6 | 2.230 | 2.292 | +2.8 | 0.0374 | 0.0323 |
| Low Tt4 2800 R | 41.91 | 40.29 | -3.9 | 0.8517 | 0.7267 | -14.7 | 2.155 | 2.173 | +0.8 | 0.0313 | 0.0258 |

## B. Real engines

Sea-level static, standard day; cooling 12% and bleed 1.5% of core air; fan pressure ratio solved in each model so its bypass ratio equals the published one.

| Engine | Quantity | Published | Basic | Error % | pyCycle | Error % |
| --- | --- | --- | --- | --- | --- | --- |
| F100-PW-229 | Dry thrust, lbf | 17800 | 19336 | +8.6 | 19421 | +9.1 |
| F100-PW-229 | Dry SFC, lbm/(lbf·h) | 0.76 | 0.825 | +8.5 | 0.666 | -12.3 |
| F100-PW-229 | Afterburning thrust, lbf | 29100 | 29872 | +2.7 | 30323 | +4.2 |
| F100-PW-229 | Fan PR (solved) | — | 4.15 | | 4.32 | |
| F110-GE-129 | Afterburning thrust, lbf | 29000 | 31090 | +7.2 | 31574 | +8.9 |
| F110-GE-129 | Fan PR (solved) | — | 3.63 | | 3.78 | |
| EJ200 | Dry thrust, lbf | 13500 | 14979 | +11.0 | 15146 | +12.2 |
| EJ200 | Dry SFC, lbm/(lbf·h) | 0.775 | 0.886 | +14.3 | 0.752 | -3.0 |
| EJ200 | Afterburning thrust, lbf | 20250 | 21488 | +6.1 | 21762 | +7.5 |
| EJ200 | Fan PR (solved) | 4.20 | 4.85 | | 5.03 | |

Run time 319 s.
