"""Write src/app/ref_states.json.gz: the converged reference state of every
design-point problem the server uses (CEA and tabular, thrust- and
airflow-sized, dry and afterburning).

Each server process starts its solver from these states instead of from
guesses, so it converges on any machine. Re-run after changing the cycle
model or pinned package versions:

    python tools/make_ref_states.py
"""
import gzip
import json
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
warnings.filterwarnings("ignore")
from src.app import model as M  # noqa: E402

M._ref_states = {}          # build from guesses, not from an older file
out = {}
for key in [(True, False, "CEA"), (True, True, "CEA"), (False, False, "CEA"), (False, True, "CEA"),
            (False, False, "TABULAR"), (True, False, "TABULAR")]:
    slot = M._slot(*key)
    p = slot.problem
    p.model._outputs.asarray()[:] = slot.state
    out[M.slot_key_str(key)] = {"outputs": M.dump_outputs(p), "eff": slot.eff}
    print("saved", M.slot_key_str(key), len(out[M.slot_key_str(key)]["outputs"]), "outputs")
with gzip.open(M.REF_STATES_FILE, "wt") as f:
    json.dump(out, f)
print("wrote", M.REF_STATES_FILE, M.REF_STATES_FILE.stat().st_size // 1024, "KB")
