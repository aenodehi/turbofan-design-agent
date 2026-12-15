# Engine PyCycle Agent

MCP server for a two-spool mixed-flow afterburning turbofan on NASA pyCycle.
It confirms a design chosen with `Engine_Sizing_Agent`, using the same input
names and defaults. Two tools:

- `run_design_point`: the design point, with chemical-equilibrium gas properties.
- `run_off_design`: the fixed engine matched at every guarantee point on its
  component maps, with requirement checks (about 80 s for 10 points).

```bash
pip install -r requirements.txt          # pyCycle from GitHub at a pinned commit
python -m src.server --transport streamable-http --port 9003
python -m pytest -q tests                # about 3 minutes
```

Docker: `docker build -t pycycle . && docker run -p 9003:9003 pycycle`.

The model, input mapping, cross-check against the basic model and real
engines, and deployment steps are in [../docs/pycycle.md](../docs/pycycle.md).
