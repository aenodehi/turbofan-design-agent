"""data/engines.json is complete and every number has a source."""
import json
from pathlib import Path

DATA = json.loads((Path(__file__).resolve().parents[1] / "data" / "engines.json").read_text(encoding="utf-8"))
ENGINES = DATA["engines"]
# loose physical limits, to catch wrong units
LIMITS = {"opr": (5, 60), "bpr": (0.1, 12), "airflow": (5, 3000), "Tt4_R": (1800, 4000), "EGT_R": (1000, 2600),
          "thrust_dry": (300, 120000), "thrust_ab": (1000, 60000), "sfc_dry": (0.3, 1.2), "sfc_ab": (1.4, 2.8),
          "fan_pr": (1.3, 6), "weight_lb": (50, 20000), "length_in": (20, 300), "max_mach": (0.5, 3)}


def test_names_are_unique():
    names = [e["name"] for e in ENGINES]
    assert len(names) == len(set(names))


def test_every_value_has_a_status_and_source():
    for e in ENGINES:
        for key, v in e["design"].items():
            where = f"{e['name']} {key}"
            assert v["status"] in DATA["status_legend"], where
            if v["status"] == "estimate":
                assert v["note"], where
            else:
                assert v["source"] in DATA["sources"], where
            assert v.get("also", v["source"] or None) in {None, *DATA["sources"]}, where


def test_values_are_in_range():
    for e in ENGINES:
        for key, v in e["design"].items():
            lo, hi = LIMITS.get(key, (0, float("inf")))
            assert lo <= v["value"] <= hi, f"{e['name']} {key} = {v['value']}"
        d = {k: v["value"] for k, v in e["design"].items()}
        if "thrust_ab" in d and "thrust_dry" in d:
            assert d["thrust_ab"] > d["thrust_dry"], e["name"]


def test_engines_to_run_have_the_needed_inputs():
    for e in ENGINES:
        if e["run"]:
            assert {"opr", "bpr", "airflow", "Tt4_R", "max_mach"} <= set(e["design"]), e["name"]
            assert {"thrust_dry", "thrust_ab"} & set(e["design"]), e["name"]
            assert e["type"].startswith("Mixed-flow"), e["name"]
        else:
            assert e["not_run_reason"], e["name"]


def test_sources_have_links():
    for key, s in DATA["sources"].items():
        assert s["title"] and s["url"].startswith("https://"), key
