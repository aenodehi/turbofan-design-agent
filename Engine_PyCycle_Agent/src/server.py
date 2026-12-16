import warnings

# pyCycle's solvers print many RuntimeWarning/SolverWarning lines while they
# search (e.g. sqrt of a negative trial value). They are not errors: a point
# that does not converge is reported in the tool result. Keep the log readable.
warnings.filterwarnings("ignore", category=RuntimeWarning)
from openmdao.utils.om_warnings import SolverWarning  # noqa: E402

SolverWarning.filter = "ignore"     # OpenMDAO re-applies this class default when it resets filters
warnings.filterwarnings("ignore", category=SolverWarning)

import argparse

from fastmcp import FastMCP

from .config.settings import settings
from .routers.tools import register_tools

mcp = FastMCP(name=settings.server_name)

register_tools(mcp)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--transport", default="stdio")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default=None,
                        help="bind address; default MCP_HOST, else 0.0.0.0 inside Docker, else 127.0.0.1")
    args = parser.parse_args()

    if args.transport == "streamable-http":
        import os
        host = args.host or os.environ.get("MCP_HOST") or ("0.0.0.0" if os.path.exists("/.dockerenv") else "127.0.0.1")
        mcp.run(transport="streamable-http", host=host, port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
