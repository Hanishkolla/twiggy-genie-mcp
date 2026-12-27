"""Genie and evals use the real MCP SDK client over Streamable HTTP."""

import json
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


class ToolFailure(Exception):
    pass


@asynccontextmanager
async def connect(app, token, url=None):
    transport = None if url else httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        trust_env=False,
        headers={"Authorization": "Bearer " + token},
        timeout=30,
    ) as http:
        async with streamable_http_client(
            url or "http://twiggy.internal/mcp", http_client=http
        ) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


async def call(session, name, args=None):
    r = await session.call_tool(name, args or {})
    if r.isError:
        raise ToolFailure(" ".join(x.text for x in r.content if hasattr(x, "text")))
    if r.structuredContent is not None:
        return r.structuredContent
    return json.loads(r.content[0].text)
