# mcp-hello：いちばん簡単な MCP サーバーのサンプル

MCP サーバーを「作る → 立ち上げる → 呼び出す」までを、5分で試せる練習用フォルダです。
本体のハブ（../../server.py）と同じ作り方を、最小限の形にしています。

## ファイル

| ファイル | 役割 |
|---|---|
| `server.py` | MCP サーバー本体。道具（tool）を3つ持つ |
| `notes.json` | `search_notes` が読む練習用のメモ（架空のデータ） |
| `client_test.py` | サーバーにつないで道具を呼ぶテスト用クライアント（Claude Code の代わり） |

道具は3つです。

| 道具 | 内容 |
|---|---|
| `hello(name)` | あいさつを返す（動作確認用） |
| `add(a, b)` | 2つの数を足す（引数の型の例） |
| `search_notes(keyword)` | notes.json をキーワードで探す（データを読む道具の例） |

## 準備

ハブ本体の仮想環境（`.venv`）に `mcp` が入っているので、それを使います。
以下は、このフォルダ（`samples/mcp-hello`）で実行します。

```bash
cd samples/mcp-hello
```

（別の場所で一から試す場合は `python -m venv .venv && .venv/bin/pip install "mcp[cli]"`）

## 試し方1：stdio 方式（Claude Code と同じつなぎ方）

クライアントが server.py を自分で起動し、標準入出力でやり取りします。

```bash
../../.venv/bin/python client_test.py
```

結果の例:

```
接続先: hello-sample
道具: ['hello', 'add', 'search_notes']

▶ hello({'name': '伊東'})
こんにちは、伊東さん！MCP サーバーから返事しています。

▶ add({'a': 2, 'b': 3})
5.0

▶ search_notes({'keyword': 'MCP'})
- 2026-11-10 『勉強会の準備』 MCP のハンズオンを30分で行う。会場はオンライン。
```

※ `python server.py` を単体で起動すると、入力待ちで止まったように見えます（正常です。Ctrl+C で終了）。
stdio 方式のサーバーは「呼ばれて起動するもの」なので、普段は自分で起動しません。

## 試し方2：HTTP 方式（ネット越しにつなぐ形の練習）

サーバーを先に起動して待ち受けさせ、URL でつなぎます。ChatGPT など、PC の外の AI からつなぐときはこの形になります。

ターミナル1（サーバーを起動したままにする）:

```bash
../../.venv/bin/python server.py --http
```

ターミナル2（クライアントでつなぐ）:

```bash
../../.venv/bin/python client_test.py --http
```

終わったらターミナル1で Ctrl+C。
※ この状態は自分の PC の中（127.0.0.1）だけで待ち受けています。外部に公開するには、トンネルやクラウドへの配置と、認証が別途必要です。

## 試し方3：Claude Code から使う

1. サーバーを登録します（`-s local` は「自分だけ・このフォルダだけ」の登録。.mcp.json は作られません）。

   ```bash
   claude mcp add hello-sample -s local -- "$(cd ../.. && pwd)/.venv/bin/python" "$(pwd)/server.py"
   ```

2. 登録できたか確かめます。

   ```bash
   claude mcp get hello-sample
   ```

3. Claude Code を開き直し、「hello-sample の search_notes で勉強会のメモを探して」などと聞きます。
   Claude が自分で道具を選んで呼び、結果をもとに答えます。

4. 練習が終わったら登録を外します。

   ```bash
   claude mcp remove hello-sample -s local
   ```

## 自分の道具を足してみる

`server.py` に関数を1つ書き、`@mcp.tool()` を付けるだけです。

```python
@mcp.tool()
def count_chars(text: str) -> int:
    """文章の文字数を数える。"""
    return len(text)
```

ポイント:

- **docstring は AI への説明書**。「いつ使うか」「引数の書き方」を具体的に書く
- **型ヒント（`text: str`）が入力の形**になる。初期値を書いた引数は省略可能になる
- **戻り値は AI が読む文章**。見つからないときも「ありません」と文章で返す
- **stdio 方式では `print()` を使わない**（通信路が壊れる）。必要なら `file=sys.stderr`
- **ファイルの場所は `Path(__file__).parent` 基準**で組み立てる

## mcp のバージョンについて

このサンプルは `mcp` 2.x 向けです。1.x では import とサーバーの作り方だけが違います。

```python
# 1.x の場合
from mcp.server.fastmcp import FastMCP
mcp = FastMCP("hello-sample")
```
