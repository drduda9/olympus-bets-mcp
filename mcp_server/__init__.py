"""Olympus Bets Analytics — Standalone MCP Server.

Exposes 9 read-only tools over the Model Context Protocol (Streamable HTTP transport)
so that AI agents inside Claude Desktop, Cursor, Windsurf, ChatGPT desktop, and any
other MCP-compatible client can natively query the platform's projections, methodology,
and track record without screen-scraping.

Public surface only — no premium picks, no member data, no write tools.
"""

__version__ = "1.0.0"
