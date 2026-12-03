"""いちばん簡単な MCP サーバーのサンプル

道具（tool）を3つ持つ:
  hello        … あいさつを返す（動作確認用）
  add          … 2つの数を足す（引数の型の例）
  search_notes … notes.json のメモをキーワードで探す（データを読む道具の例）

起動方法:
  python server.py          # stdio 方式（Claude Code などがこのファイルを直接起動する）
  python server.py --http   # HTTP 方式（http://127.0.0.1:8000/mcp で待ち受ける）

※ mcp 2.x の書き方。1.x では
   from mcp.server.fastmcp import FastMCP / mcp = FastMCP("hello-sample")
"""
import json
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer

HERE = Path(__file__).parent          # このファイルのあるフォルダ（起動場所に左右されない）
NOTES = HERE / "notes.json"

# ① サーバー本体を作る。instructions は AI に渡される「使い方の説明」
mcp = MCPServer(
    name="hello-sample",
    instructions="練習用のサーバーです。メモについて聞かれたら search_notes を使ってください。",
)


# ② @mcp.tool() を付けた関数が「AI が呼べる道具」になる
@mcp.tool()
def hello(name: str) -> str:
    """あいさつを返す。動作確認に使う。

    name: あいさつする相手の名前。
    """
    return f"こんにちは、{name}さん！MCP サーバーから返事しています。"


@mcp.tool()
def add(a: float, b: float) -> float:
    """2つの数を足した結果を返す。"""
    return a + b


@mcp.tool()
def search_notes(keyword: str = "") -> str:
    """メモ（notes.json）をキーワードで探す。keyword を空にすると全件を返す。

    keyword: 探したい言葉（題名か本文に含まれるもの）。
    """
    notes = json.loads(NOTES.read_text(encoding="utf8"))
    hits = [n for n in notes if keyword in n["title"] or keyword in n["body"]]
    if not hits:
        return f"「{keyword}」を含むメモはありません。"   # 無いときは無いと文章で返す
    return "\n".join(f"- {n['date']} 『{n['title']}』 {n['body']}" for n in hits)


# ③ 起動。stdio 方式では print() が通信を壊すので、メッセージは stderr に出す
if __name__ == "__main__":
    if "--http" in sys.argv:
        print("HTTP で起動: http://127.0.0.1:8000/mcp （Ctrl+C で終了）", file=sys.stderr)
        mcp.run(transport="streamable-http", port=8000)
    else:
        mcp.run()  # stdio
