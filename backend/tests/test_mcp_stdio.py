"""Exercise the same stdio boundary as an external harness."""

import asyncio
import logging
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def test_stdio_discovery_and_dispatch_keep_stdout_protocol_only(caplog):
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        cwd=str(Path(__file__).resolve().parents[1]),
        env={"MCP_REQUIRE_API_KEY": "true", "DATABASE_URL": "sqlite:///:memory:"},
    )
    with caplog.at_level(logging.ERROR, logger="mcp.client.stdio"):
        async with (
            asyncio.timeout(30),
            stdio_client(server) as streams,
            ClientSession(*streams) as session,
        ):
            await session.initialize()
            names = {tool.name for tool in (await session.list_tools()).tools}
            assert {
                "search_knowledge",
                "ask_contexto",
                "list_projects",
                "list_documents",
                "get_document_content",
                "ingest_text",
            } <= names
            result = await session.call_tool(
                "ask_contexto", {"tenant_id": 1, "query": " "}
            )
            assert "query must not be empty" in result.content[0].text
    assert not [
        r
        for r in caplog.records
        if r.name == "mcp.client.stdio" and r.levelno >= logging.ERROR
    ]
