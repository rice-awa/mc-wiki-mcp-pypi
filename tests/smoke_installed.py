"""Smoke-test the installed wheel, without contacting the Wiki backend."""
import asyncio
from importlib.metadata import version
from pathlib import Path
import socket
import os
import subprocess
import sys
import tempfile
import time

import anyio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client

PROGRAM = Path(sys.executable).with_name("mc-wiki-fetch-mcp")
BACKEND = "http://127.0.0.1:1"
TOOLS = {"search_wiki", "get_page", "check_page_exists", "check_health", "list_namespaces"}


async def check_session(read, write):
    async with ClientSession(read, write) as session:
        await session.initialize()
        listed = await session.list_tools()
        assert {tool.name for tool in listed.tools} == TOOLS


async def check_stdio(cwd):
    server = StdioServerParameters(
        command=str(PROGRAM),
        args=["--transport", "stdio", "--api-url", BACKEND],
        cwd=cwd,
    )
    with anyio.fail_after(20):
        async with stdio_client(server) as (read, write):
            await check_session(read, write)


async def check_http(cwd):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    with tempfile.TemporaryFile(mode="w+b") as log:
        process = subprocess.Popen(
            [str(PROGRAM), "--transport", "http", "--api-url", BACKEND,
             "--host", "127.0.0.1", "--port", str(port)],
            cwd=cwd, stdout=log, stderr=log,
        )
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                        break
                except OSError:
                    await asyncio.sleep(0.1)
            else:
                log.seek(0)
                raise AssertionError(log.read().decode(errors="replace"))

            with anyio.fail_after(20):
                async with streamablehttp_client(f"http://127.0.0.1:{port}/mcp") as (read, write, _):
                    await check_session(read, write)
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main():
    # This smoke only talks to the loopback fixture, never a proxy.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(name, None)
    package_version = version("mc-wiki-fetch-mcp")
    sdk_version = version("mcp")
    assert sdk_version.split(".")[0] == "1", sdk_version
    with tempfile.TemporaryDirectory() as cwd:
        actual = subprocess.check_output([str(PROGRAM), "--version"], cwd=cwd, text=True, timeout=20).strip()
        assert actual == f"mc-wiki-fetch-mcp {package_version}", actual
        asyncio.run(check_stdio(cwd))
        asyncio.run(check_http(cwd))
    print(f"mc-wiki-fetch-mcp {package_version}, MCP SDK {sdk_version}: stdio + HTTP smoke passed")


if __name__ == "__main__":
    main()
