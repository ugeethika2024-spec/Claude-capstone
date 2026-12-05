"""MCP gateway used by the LangGraph agent. Default transport is in-process (same registered tool functions
the FastMCP servers expose); `stdio` spawns the real MCP server subprocess. Tracks latency/failures for SRE+RCA."""
from __future__ import annotations
import asyncio, sys, time, threading, collections
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FTimeout
from importlib import import_module

SERVERS = {"mcp-clinical-terminology": "healthrag.mcp_servers.clinical_terminology",
           "mcp-azure-cosmos-graph": "healthrag.mcp_servers.cosmos_graph",
           "mcp-telemetry-store": "healthrag.mcp_servers.telemetry_store"}


class MCPGateway:
    def __init__(self, transport: str = "inproc", timeout_s: float = 5.0):
        self.transport, self.timeout_s = transport, timeout_s
        self.calls: collections.deque = collections.deque(maxlen=500)   # (ts, server, tool, ms, ok, err)
        self.chaos_delay_s = 0.0
        self._pool = ThreadPoolExecutor(max_workers=16)
        self._lock = threading.Lock()

    def call(self, server: str, tool: str, **args):
        t0 = time.perf_counter()
        ok, err = True, ""
        try:
            if self.transport == "stdio":
                return asyncio.run(asyncio.wait_for(self._stdio(server, tool, args), self.timeout_s))
            fn = import_module(SERVERS[server]).TOOLS[tool]

            def run():
                if self.chaos_delay_s:
                    time.sleep(self.chaos_delay_s)
                return fn(**args)
            return self._pool.submit(run).result(timeout=self.timeout_s)
        except (FTimeout, asyncio.TimeoutError):
            ok, err = False, "timeout"
            raise TimeoutError(f"{server}.{tool} timed out after {self.timeout_s}s")
        except Exception as e:
            ok, err = False, f"{type(e).__name__}: {e}"
            raise
        finally:
            with self._lock:
                self.calls.append((time.time(), server, tool, (time.perf_counter() - t0) * 1000, ok, err))

    async def _stdio(self, server, tool, args):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params = StdioServerParameters(command=sys.executable, args=["-m", SERVERS[server]],
                                       env={"PYTHONPATH": str(__import__("pathlib").Path(__file__).resolve().parents[1]),
                                            "PATH": __import__("os").environ.get("PATH", "")})
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = await s.call_tool(tool, args)
                import json
                return json.loads(res.content[0].text) if res.content else None

    def recent_failures(self, window_s=60) -> list[tuple]:
        cutoff = time.time() - window_s
        with self._lock:
            return [c for c in self.calls if c[0] >= cutoff and not c[4]]


GATEWAY = MCPGateway()
