"""Official MCP SDK host for the fixed local DEC stdio server."""

import asyncio
import os
import secrets
import sys
from contextlib import asynccontextmanager, contextmanager

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from dec.core.security import Forbidden, authorize, digest, injection
from dec.repositories.store import dumps, now
from dec.tools.registry import POLICIES, TOOLS


@contextmanager
def capability(service, user, p, agent):
    authorize(service.db, user, p, "read" if agent in ("knowledge", "probe") else "write")
    if not service.settings.mcp_enabled or agent not in POLICIES:
        raise Forbidden("MCP unavailable")
    token = secrets.token_urlsafe(32)
    with service.db.connect() as c:
        c.execute("DELETE FROM tool_grants WHERE expires<=?", (now(),))
        c.execute(
            "INSERT INTO tool_grants VALUES(?,?,?,?,?)",
            (digest(token), user, p, agent, now() + service.settings.agent_seconds + 20),
        )
    try:
        yield token
    finally:
        with service.db.connect() as c:
            c.execute("DELETE FROM tool_grants WHERE token=?", (digest(token),))


class Host:
    def __init__(self, session, tools):
        self.session = session
        self.tools = tools

    async def invoke(self, name, arguments):
        if name not in self.tools:
            raise Forbidden("Tool unavailable")
        spec = TOOLS[name]
        args = spec.arguments.model_validate(arguments)
        async with asyncio.timeout(spec.timeout):
            reply = await self.session.call_tool(name, args.model_dump())
        if reply.isError or reply.structuredContent is None:
            raise ValueError("Tool failed")
        result = spec.output.model_validate(reply.structuredContent)
        if injection(dumps(result.model_dump())):
            raise ValueError("Unsafe tool result")
        return result


@asynccontextmanager
async def connect(url, token):
    env = {"DEC_API_URL": url, "DEC_MCP_TOKEN": token, "PYTHONUTF8": "1"}
    params = StdioServerParameters(command=sys.executable, args=["-m", "dec.mcp_server"], env=env)
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        async with asyncio.timeout(20):
            await session.initialize()
            tools = (await session.list_tools()).tools
            names = {
                t.name
                for t in tools
                if t.name in TOOLS
                and t.inputSchema == TOOLS[t.name].arguments.model_json_schema()
                and t.outputSchema == TOOLS[t.name].output.model_json_schema()
            }
            if not names:
                raise ValueError("No matching contracts")
        yield Host(session, names)


async def probe(service, user, p):
    with capability(service, user, p, "probe") as token:
        async with connect(service.settings.api_url, token) as host:
            await host.invoke("list_documents", {"project_id": p, "limit": 1})
            return sorted(host.tools)


async def main():
    token = os.getenv("DEC_MCP_TOKEN")
    if not token:
        raise SystemExit("Set DEC_MCP_TOKEN to a current local session token")
    async with connect(os.getenv("DEC_API_URL", "http://127.0.0.1:8080"), token) as host:
        await host.invoke("list_projects", {})
        print("MCP stdio list_projects succeeded. Discovered tools:", len(host.tools))


if __name__ == "__main__":
    asyncio.run(main())
