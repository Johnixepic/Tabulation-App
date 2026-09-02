"""Convenience entrypoint for the branding MCP server.

Run:  python -m mcp_server.run
"""
from mcp_server.branding_mcp import server

if __name__ == "__main__":
    server.run()
