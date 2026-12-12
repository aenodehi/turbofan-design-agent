# Engine PyCycle Agent

MCP server with one tool, `run_design_point`: a two-spool mixed-flow
afterburning turbofan on NASA pyCycle with chemical-equilibrium gas
properties. It confirms a design chosen with `Engine_Sizing_Agent`, using
the same input names and defaults.

```bash
pip install -r requirements.txt          # pyCycle from GitHub at a pinned commit
python -m src.server --transport streamable-http --port 9003
python -m pytest -q tests                # about 1 minute
```

Docker: `docker build -t pycycle . && docker run -p 9003:9003 pycycle`.

The model, input mapping, cross-check against the basic model and real
engines, and deployment steps are in [../docs/pycycle.md](../docs/pycycle.md).
