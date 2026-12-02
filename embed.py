"""ベクトル化（埋め込み）

このファイルだけ差し替えれば「外部API（方式A）」と「手元モデル（方式B）」を切り替えられる。
環境変数 HUB_EMBED で選ぶ: voyage（既定） / local

▶ ハンズオン Step 1 で実装する
"""


def embed(texts: list[str], kind: str = "document") -> list[list[float]]:
    """文章のリストをベクトルのリストに変換する。

    kind: "document"（取り込み時） か "query"（検索時）
    """
    # TODO(Step 1): HUB_EMBED=local なら Ruri v3、それ以外は Voyage AI で埋め込む
    raise NotImplementedError
