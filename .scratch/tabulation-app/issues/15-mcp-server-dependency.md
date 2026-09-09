# Ticket #15 — Document MCP server dependency

## Context
The `mcp_server/` module exposes branding tools to AI agents but requires the
`fastmcp` package which is not installed in the default Python environment.
This must be documented so staff know to install it before use.

## Acceptance criteria
- [ ] README documents the `pip install fastmcp` step clearly
- [ ] README documents how to run: `python -m mcp_server.run`
- [ ] README notes that the MCP server runs alongside Django on the same machine
- [ ] README warns not to expose the MCP server to the public internet

## Implementation notes
Add a section to `README.md`:
```markdown
## MCP Branding Server (optional)

The app ships with an optional MCP server that lets an AI agent customize
branding (pageant name, palette colors, logo) without touching the Django admin.

Install the dependency:
```bash
pip install fastmcp
```

Run alongside Django:
```bash
python -m mcp_server.run
```

Security: this process has full database access. Keep it on a trusted LAN and
do NOT expose it to the public internet.
```

## Files to touch
- `README.md`
