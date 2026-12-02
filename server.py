"""MCPサーバー（検索の道具）

Claude Code から stdio 方式で起動される。

▶ ハンズオン Step 2 で実装する
"""


def search_hub(query: str, since: str = "", person: str = "", limit: int = 8) -> str:
    """過去の会話・会食・チャットを検索する。人・会社・過去の経緯に触れる前に必ず使う。
    query: 探したい内容。since: この日付以降に絞る(YYYY-MM-DD)。person: 相手の名前で絞る。"""
    # TODO(Step 2): FTS5 と ベクトル検索 を RRF で合成
    raise NotImplementedError


def get_person(name: str) -> str:
    """人物の基本情報と、直近の会話5件の見出しを返す。会食やMTGの前の準備に使う。"""
    # TODO(Step 3)
    raise NotImplementedError


def get_timeline(start: str, end: str) -> str:
    """期間内の会話の一覧（日付・題名・相手）を返す。週次の振り返りに使う。"""
    # TODO(Step 2)
    raise NotImplementedError


if __name__ == "__main__":
    # TODO(Step 2): FastMCP に3つの道具を登録して mcp.run()
    raise NotImplementedError
