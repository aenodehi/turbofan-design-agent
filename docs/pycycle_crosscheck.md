# pyCycle cross-check

Generated 2026-12-16 by `evals/compare_pycycle.py`. Basic = Mattingly single-spool, constant cp (Engine_Sizing_Agent); pyCycle = NASA pyCycle two-spool, real gas (Engine_PyCycle_Agent). Same inputs and assumptions in both models; airflow 100 lbm/s.

## A. Same design points

| Case | Fs basic | Fs pyCycle | ΔFs % | TSFC basic | TSFC pyCycle | ΔTSFC % | BPR basic | BPR pyCycle | ΔBPR % | f basic | f pyCycle |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Cruise M0.9 36k dry | 47.39 | 46.68 | -1.5 | 0.8455 | 0.7287 | -13.8 | 2.357 | 2.421 | +2.7 | 0.0374 | 0.0323 |
| Cruise M0.9 36k AB | 107.58 | 109.21 | +1.5 | 1.9279 | 1.7690 | -8.2 | 2.357 | 2.421 | +2.7 | 0.0374 | 0.0323 |
| Cruise M0.9 high OPR | 62.25 | 61.27 | -1.6 | 0.9086 | 0.7741 | -14.8 | 1.238 | 1.287 | +4.0 | 0.0352 | 0.0301 |
| Cruise M0.9 low OPR | 34.47 | 33.85 | -1.8 | 0.8156 | 0.6993 | -14.3 | 3.598 | 3.653 | +1.5 | 0.0359 | 0.0306 |
| Sea-level static dry | 69.15 | 59.87 | -13.4 | 0.6961 | 0.6028 | -13.4 | 1.609 | 2.032 | +26.3 | 0.0349 | 0.0304 |
| Sea-level static AB | 114.31 | 115.57 | +1.1 | 1.7818 | 1.6360 | -8.2 | 1.609 | 1.674 | +4.0 | 0.0349 | 0.0299 |
| SLS hot day (+40 F) dry | 72.29 | 71.66 | -0.9 | 0.7435 | 0.6190 | -16.7 | 1.235 | 1.305 | +5.6 | 0.0334 | 0.0284 |
| Supersonic M1.6 40k AB | 110.98 | 113.13 | +1.9 | 1.7982 | 1.6365 | -9.0 | 0.980 | 1.051 | +7.2 | 0.0322 | 0.0272 |
| Supersonic M1.6 40k dry | 45.86 | 44.85 | -2.2 | 1.0375 | 0.8959 | -13.7 | 1.799 | 1.901 | +5.7 | 0.0370 | 0.0324 |
| M0.9 with cooling + bleed | 47.74 | 46.83 | -1.9 | 0.8771 | 0.7425 | -15.3 | 1.778 | 1.895 | +6.5 | 0.0374 | 0.0280 |
| M0.9 with power extraction | 48.02 | 47.30 | -1.5 | 0.8672 | 0.7474 | -13.8 | 2.230 | 2.292 | +2.8 | 0.0374 | 0.0323 |
| Low Tt4 2800 R | 41.91 | 40.93 | -2.4 | 0.8517 | 0.7153 | -16.0 | 2.155 | 2.173 | +0.8 | 0.0313 | 0.0258 |

## B. Real engines

Sea-level static, standard day; cooling 12% and bleed 1.5% of core air; fan pressure ratio solved in each model so its bypass ratio equals the published one.

| Engine | Quantity | Published | Basic | Error % | pyCycle | Error % |
| --- | --- | --- | --- | --- | --- | --- |
| F100-PW-229 | Dry thrust, lbf | 17800 | 19336 | +8.6 | 19614 | +10.2 |
| F100-PW-229 | Dry SFC, lbm/(lbf·h) | 0.76 | 0.825 | +8.5 | 0.66 | -13.2 |
| F100-PW-229 | Afterburning thrust, lbf | 29100 | 29872 | +2.7 | 30633 | +5.3 |
| F100-PW-229 | Fan PR (solved) | — | 4.15 | | 4.32 | |
| F110-GE-129 | Afterburning thrust, lbf | 29000 | 31090 | +7.2 | 31911 | +10.0 |
| F110-GE-129 | Fan PR (solved) | — | 3.63 | | 3.78 | |
| EJ200 | Dry thrust, lbf | 13500 | 14979 | +11.0 | 15291 | +13.3 |
| EJ200 | Dry SFC, lbm/(lbf·h) | 0.775 | 0.886 | +14.3 | 0.745 | -3.9 |
| EJ200 | Afterburning thrust, lbf | 20250 | 21488 | +6.1 | 21976 | +8.5 |
| EJ200 | Fan PR (solved) | 4.20 | 4.85 | | 5.03 | |

Run time 453 s.
