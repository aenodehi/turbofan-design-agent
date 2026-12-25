# pyCycle cross-check

Generated 2026-12-25 by `evals/compare_pycycle.py`. Basic = Mattingly single-spool, constant cp (Engine_Sizing_Agent); pyCycle = NASA pyCycle two-spool, real gas (Engine_PyCycle_Agent). Same inputs and assumptions in both models; airflow 100 lbm/s.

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

Sea-level static, standard day; cooling 12% and bleed 1.5% of core air (F107: uncooled, bleed 0.5%); default component efficiencies; fan pressure ratio solved in each model so its bypass ratio equals the published one.

| Engine | Quantity | Published | Basic | Error % | pyCycle | Error % |
| --- | --- | --- | --- | --- | --- | --- |
| F100-PW-229 | Dry thrust, lbf | 17800 | 19142 | +7.5 | 19421 | +9.1 |
| F100-PW-229 | Dry SFC, lbm/(lbf·h) | 0.76 | 0.833 | +9.6 | 0.666 | -12.3 |
| F100-PW-229 | Afterburning thrust, lbf | 29100 | 29566 | +1.6 | 30323 | +4.2 |
| F100-PW-229 | Fan PR (solved) | — | 4.15 | | 4.32 | |
| F110-GE-129 | Afterburning thrust, lbf | 29000 | 30757 | +6.1 | 31573 | +8.9 |
| F110-GE-129 | Fan PR (solved) | — | 3.63 | | 3.78 | |
| EJ200 | Dry thrust, lbf | 13500 | 14835 | +9.9 | 15146 | +12.2 |
| EJ200 | Dry SFC, lbm/(lbf·h) | 0.775 | 0.894 | +15.4 | 0.752 | -3.0 |
| EJ200 | Afterburning thrust, lbf | 20250 | 21277 | +5.1 | 21762 | +7.5 |
| EJ200 | Afterburning SFC, lbm/(lbf·h) | 1.695 | 1.604 | -5.3 | 1.456 | -14.1 |
| EJ200 | Fan PR (solved) | 4.20 | 4.85 | | 5.03 | |
| F107-WR-400 | Dry thrust, lbf | 639.8 | 744 | +16.3 | 731 | +14.3 |
| F107-WR-400 | Dry SFC, lbm/(lbf·h) | 0.6831 | 0.737 | +7.9 | 0.569 | -16.8 |
| F107-WR-400 | Exhaust gas temperature, °R | 1589.4 | 1623 | +2.1 | 1594 | +0.3 |
| F107-WR-400 | Fan PR (solved) | — | 2.47 | | 2.46 | |
| F404-GE-400 | Dry thrust, lbf | 10600 | 11616 | +9.6 | 11793 | +11.3 |
| F404-GE-400 | Dry SFC, lbm/(lbf·h) | 0.815 | 0.881 | +8.1 | 0.72 | -11.7 |
| F404-GE-400 | Afterburning thrust, lbf | 16000 | 17202 | +7.5 | 17591 | +9.9 |
| F404-GE-400 | Afterburning SFC, lbm/(lbf·h) | 1.84 | 1.659 | -9.8 | 1.507 | -18.1 |
| F404-GE-400 | Fan PR (solved) | 4.10 | 4.36 | | 4.51 | |
| F414-GE-400 | Dry thrust, lbf | 13000 | 15179 | +16.8 | 15517 | +19.4 |
| F414-GE-400 | Afterburning thrust, lbf | 22000 | 21631 | -1.7 | 22146 | +0.7 |
| F414-GE-400 | Fan PR (solved) | — | 5.15 | | 5.37 | |
| RM12 | Dry thrust, lbf | 12140 | 12527 | +3.2 | 12726 | +4.8 |
| RM12 | Dry SFC, lbm/(lbf·h) | 0.844 | 0.88 | +4.3 | 0.717 | -15.1 |
| RM12 | Afterburning thrust, lbf | 18100 | 18542 | +2.4 | 18973 | +4.8 |
| RM12 | Afterburning SFC, lbm/(lbf·h) | 1.79 | 1.648 | -8.0 | 1.496 | -16.4 |
| RM12 | Fan PR (solved) | — | 4.46 | | 4.62 | |
| M88-2 | Dry thrust, lbf | 11240 | 13407 | +19.3 | 13722 | +22.1 |
| M88-2 | Dry SFC, lbm/(lbf·h) | 0.78 | 0.949 | +21.7 | 0.807 | +3.4 |
| M88-2 | Afterburning thrust, lbf | 16860 | 18364 | +8.9 | 18764 | +11.3 |
| M88-2 | Afterburning SFC, lbm/(lbf·h) | 1.66 | 1.562 | -5.9 | 1.419 | -14.5 |
| M88-2 | Fan PR (solved) | — | 5.29 | | 5.48 | |
| F100-PW-100 | Dry thrust, lbf | 14670 | 14850 | +1.2 | 14979 | +2.1 |
| F100-PW-100 | Dry SFC, lbm/(lbf·h) | 0.72 | 0.761 | +5.7 | 0.607 | -15.7 |
| F100-PW-100 | Afterburning thrust, lbf | 23830 | 24579 | +3.1 | 25178 | +5.7 |
| F100-PW-100 | Afterburning SFC, lbm/(lbf·h) | 2.5 | 1.853 | -25.9 | 1.68 | -32.8 |
| F100-PW-100 | Fan PR (solved) | — | 3.27 | | 3.36 | |
| TF30-P-100 | Dry thrust, lbf | 15300 | 14924 | -2.5 | 14947 | -2.3 |
| TF30-P-100 | Dry SFC, lbm/(lbf·h) | 0.67 | 0.737 | +10.0 | 0.565 | -15.7 |
| TF30-P-100 | Afterburning thrust, lbf | 25100 | 25963 | +3.4 | 26576 | +5.9 |
| TF30-P-100 | Afterburning SFC, lbm/(lbf·h) | 2.5 | 2.028 | -18.9 | 1.841 | -26.3 |
| TF30-P-100 | Fan PR (solved) | 2.43 | 2.70 | | 2.76 | |
| RD-33 | Dry thrust, lbf | 11230 | 12971 | +15.5 | 13157 | +17.2 |
| RD-33 | Dry SFC, lbm/(lbf·h) | 0.77 | 0.857 | +11.4 | 0.709 | -7.9 |
| RD-33 | Afterburning thrust, lbf | 18285 | 19580 | +7.1 | 20007 | +9.4 |
| RD-33 | Afterburning SFC, lbm/(lbf·h) | 1.975 | 1.712 | -13.3 | 1.556 | -21.2 |
| RD-33 | Fan PR (solved) | — | 3.98 | | 4.10 | |
| AL-31F | Dry thrust, lbf | 17200 | 18721 | +8.8 | 18979 | +10.3 |
| AL-31F | Dry SFC, lbm/(lbf·h) | 0.78 | 0.831 | +6.6 | 0.683 | -12.4 |
| AL-31F | Afterburning thrust, lbf | 27560 | 28831 | +4.6 | 29487 | +7.0 |
| AL-31F | Afterburning SFC, lbm/(lbf·h) | 1.96 | 1.726 | -11.9 | 1.568 | -20.0 |
| AL-31F | Fan PR (solved) | — | 3.90 | | 4.02 | |
| F125-GA-100 | Dry thrust, lbf | 6295 | 7125 | +13.2 | 7217 | +14.6 |
| F125-GA-100 | Dry SFC, lbm/(lbf·h) | 0.8 | 0.874 | +9.2 | 0.72 | -10.0 |
| F125-GA-100 | Afterburning thrust, lbf | 9240 | 10720 | +16.0 | 10944 | +18.4 |
| F125-GA-100 | Afterburning SFC, lbm/(lbf·h) | 2.06 | 1.735 | -15.8 | 1.578 | -23.4 |
| F125-GA-100 | Fan PR (solved) | — | 3.84 | | 3.93 | |
| F124-GA-100 | Dry thrust, lbf | 6300 | 7214 | +14.5 | 7301 | +15.9 |
| F124-GA-100 | Dry SFC, lbm/(lbf·h) | 0.81 | 0.872 | +7.6 | 0.712 | -12.1 |
| F124-GA-100 | Fan PR (solved) | 2.50 | 3.84 | | 3.94 | |

Error over all engines with a known turbine temperature, %:

| Quantity | Engines | Basic RMS | Basic mean | pyCycle RMS | pyCycle mean |
| --- | --- | --- | --- | --- | --- |
| Dry thrust | 11 | 12.0 | +10.3 | 13.2 | +11.5 |
| Dry SFC | 11 | 11.2 | +10.3 | 11.9 | -10.4 |
| Exhaust gas temperature | 1 | 2.1 | +2.1 | 0.3 | +0.3 |
| Afterburning thrust | 9 | 7.5 | +6.4 | 9.7 | +8.8 |
| Afterburning SFC | 8 | 14.8 | -13.3 | 22.1 | -21.3 |

Engines in the data file that the models do not run:

- F110-GE-100 (mixed-flow turbofan, afterburning): turbine temperature not found; sources disagree on dry thrust by 10%
- F404-GE-402 (mixed-flow turbofan, afterburning): turbine temperature not found
- F118-GE-100 (mixed-flow turbofan, dry): bypass ratio and turbine temperature not found
- RM8B (mixed-flow turbofan, afterburning): airflow and turbine temperature not found
- Adour Mk 871 (mixed-flow turbofan, dry): turbine temperature not found
- TF30-P-3 (mixed-flow turbofan, afterburning): the turbine temperature we found (1,144 K) looks too low to trust
- CFM56-3 (separate-flow turbofan): separate exhaust nozzles; our models mix the two streams
- J57-19W (turbojet): a turbojet has no bypass flow; our models need a fan

## C. F107-WR-400 in detail

Reference: Kurzke and Halliwell, Propulsion and Power (Springer, 2018), section 4.3, Tables 4.3-1 and 4.3-3, Fig. 4.3-5, https://doi.org/10.1007/978-3-319-75979-1. Our models get this engine's own component efficiencies and losses; the core compressor efficiency is solved to give the reference exit temperature. The reference cycle is a model its authors matched to engine data, not a measurement at every station.

| Design point | Reference | Basic | Error % | pyCycle | Error % |
| --- | --- | --- | --- | --- | --- |
| Thrust, kN | 2.840 | 2.802 | -1.3 | 2.802 | -1.3 |
| SFC, g/(kN s) | 18.74 | 21.24 | +13.4 | 16.94 | -9.6 |
| Bypass ratio | 0.980 | 1.275 | +30.2 | 1.128 | +15.1 |
| Nozzle throat area, m2 | 0.02155 | 0.02109 | -2.2 | 0.02047 | -5.0 |

Stations: flow kg/s, Tt K, Pt kPa. An asterisk marks a value that is an input to our models. Stations 25 and 45 are left out: the real engine has a booster on the LP spool and our models do not.

| Station | Reference W / Tt / Pt | Basic W / Tt / Pt | pyCycle W / Tt / Pt |
| --- | --- | --- | --- |
| 13 Fan exit, bypass | 3.054 / 366* / 203.5* | 3.458 / 367* / 203.5* | 3.271 / 366* / 203.5* |
| 16 Bypass at mixer | 3.085 / 370 / 191.3* | 3.458 / 367 / 191.3* | 3.271 / 366 / 191.3* |
| 3 Compressor exit | 3.116 / 673* / 1273.3* | 2.712 / 673* / 1273.2* | 2.899 / 673* / 1273.2* |
| 4 Burner exit | 3.123 / 1283* / 1209.6* | 2.757 / 1283* / 1209.6* | 2.932 / 1283* / 1209.6* |
| 5 LP turbine exit (EGT) | 3.123 / 883 / 199.3 | 2.757 / 893 / 196.1 | 2.932 / 878 / 196.1 |
| 64 Mixer exit | 6.208 / 638 / 193.0 | 6.216 / 627 / 188.7 | 6.203 / 618 / 189.5 |
| 8 Nozzle throat | 6.208 / 638 / 191.0 | 6.216 / 627 / 186.8 | 6.203 / 618 / 187.6 |

Flight and throttle points, pyCycle off-design, engine fixed by the design point above. Published values are average-new-engine data read off a chart (about 1% reading accuracy). The model is throttled to the published thrust; 'full' marks points where it ran at its maximum turbine temperature instead.

| Condition | Published thrust, kN | Published SFC | pyCycle thrust | pyCycle SFC | SFC error % | Tt4, K |
| --- | --- | --- | --- | --- | --- | --- |
| Sea level, static | 2.84 | 18.7 | 2.80 (full) | 16.8 | -9.9 | 1283 |
| Sea level, static | 2.55 | 17.9 | 2.55 | 16.6 | -7.2 | 1240 |
| Sea level, static | 2.18 | 17.3 | 2.18 | 16.2 | -6.2 | 1172 |
| Sea level, Mach 0.7 | 2.08 | 27.7 | 2.06 (full) | 25.6 | -7.6 | 1283 |
| Sea level, Mach 0.7 | 1.87 | 27.7 | 1.87 | 25.9 | -6.7 | 1248 |
| Sea level, Mach 0.7 | 1.56 | 28.2 | 1.56 | 26.7 | -5.3 | 1197 |
| 5,000 ft, Mach 0.7 | 1.90 | 27.0 | 1.90 | 25.0 | -7.5 | 1283 |
| 5,000 ft, Mach 0.7 | 1.72 | 26.8 | 1.72 | 25.1 | -6.2 | 1247 |
| 5,000 ft, Mach 0.7 | 1.43 | 27.2 | 1.43 | 25.8 | -5.3 | 1188 |
| 15,000 ft, Mach 0.7 | 1.50 | 26.3 | 1.50 | 23.6 | -10.2 | 1250 |
| 15,000 ft, Mach 0.7 | 1.36 | 26.0 | 1.36 | 23.6 | -9.2 | 1214 |
| 15,000 ft, Mach 0.7 | 1.14 | 25.9 | 1.14 | 24.0 | -7.3 | 1155 |

## D. F404-GE-400 thrust in flight

Reference: NASA report 19900002425, measurement effects on calculated in-flight thrust, F404-GE-400, Tables 2 and 3, https://ntrs.nasa.gov/citations/19900002425. Net thrust from GE's engine simulation, which is based on ground and altitude-cell tests; not flight measurements. Mass flow-temperature method. pyCycle off-design, engine fixed by its sea-level design point with default component efficiencies.

| Altitude, ft | Mach | Power | Reference thrust, lbf | pyCycle | Error % | Reference SFC | pyCycle | Error % |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10,000 | 0.4 | Full dry | 7,318 | 8,447 | +15.4 | — | 0.826 | |
| 10,000 | 0.4 | Maximum afterburner | 11,664 | 13,436 | +15.2 | — | 1.609 | |
| 10,000 | 0.8 | Full dry | 7,928 | 8,585 | +8.3 | — | 0.921 | |
| 10,000 | 0.8 | Maximum afterburner | 13,892 | 14,776 | +6.4 | — | 1.704 | |
| 30,000 | 0.9 | Full dry | 4,547 | 5,395 | +18.7 | 1.009 | 0.906 | -10.2 |
| 30,000 | 0.9 | Maximum afterburner | 8,022 | 9,285 | +15.7 | — | 1.613 | |
| 30,000 | 1.2 | Full dry | 5,478 | 6,045 | +10.4 | — | 0.951 | |
| 30,000 | 1.2 | Maximum afterburner | 10,477 | 11,074 | +5.7 | 1.886 | 1.643 | -12.9 |
| 40,000 | 0.8 | Full dry | 2,675 | not solved | | | | |
| 40,000 | 0.8 | Maximum afterburner | 4,654 | not solved | | | | |
| 40,000 | 1.6 | Full dry | 4,252 | 4,727 | +11.2 | — | 1.005 | |
| 40,000 | 1.6 | Maximum afterburner | 9,012 | 9,402 | +4.3 | — | 1.659 | |

Run time 766 s.
