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
    args = parser.parse_args()

    if args.transport == "streamable-http":
        mcp.run(transport="streamable-http", host="127.0.0.1", port=args.port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
