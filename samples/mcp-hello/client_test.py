"""サンプルサーバーにつないで、道具を一覧・実行するテスト用クライアント

  python client_test.py          # stdio 方式: server.py を自分で起動してつなぐ
  python client_test.py --http   # HTTP 方式: 別のターミナルで起動済みのサーバーにつなぐ

Claude Code がやっていることを、手で再現しているイメージ。
"""
import asyncio
import sys
from pathlib import Path

from mcp.client.session import ClientSession

HERE = Path(__file__).parent


async def run(session: ClientSession):
    info = await session.initialize()                       # ① あいさつ（接続の確立）
    print("接続先:", info.server_info.name)

    tools = (await session.list_tools()).tools              # ② 道具の一覧をもらう
    print("道具:", [t.name for t in tools])

    for name, args in [("hello", {"name": "伊東"}),          # ③ 道具を呼ぶ
                       ("add", {"a": 2, "b": 3}),
                       ("search_notes", {"keyword": "MCP"})]:
        res = await session.call_tool(name, args)
        print(f"\n▶ {name}({args})\n{res.content[0].text}")


async def main():
    if "--http" in sys.argv:
        from mcp.client.streamable_http import streamable_http_client
        async with streamable_http_client("http://127.0.0.1:8000/mcp") as (r, w, *_):
            async with ClientSession(r, w) as s:
                await run(s)
    else:
        from mcp.client.stdio import StdioServerParameters, stdio_client
        server = StdioServerParameters(command=sys.executable, args=[str(HERE / "server.py")])
        async with stdio_client(server) as (r, w):
            async with ClientSession(r, w) as s:
                await run(s)


asyncio.run(main())
