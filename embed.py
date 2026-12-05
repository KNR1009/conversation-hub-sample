"""ベクトル化（埋め込み）

このファイルだけ差し替えれば「外部API（方式A）」と「手元モデル（方式B）」を切り替えられる。
環境変数 HUB_EMBED で選ぶ: voyage（既定） / local

▶ ハンズオン Step 1
"""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")   # どのフォルダから起動されてもプロジェクトの .env を読む

MODE = os.getenv("HUB_EMBED", "voyage")
VOYAGE_MODEL = "voyage-3.5"           # 1024次元（schema.sql の float[1024] と一致）
LOCAL_MODEL = "cl-nagoya/ruri-v3-310m"  # 768次元。使うときは schema.sql を float[768] にして作り直す
BATCH = 64

_client = None
_local = None


def _voyage(texts, kind):
    global _client
    if _client is None:
        import voyageai
        key = os.getenv("VOYAGE_API_KEY")
        if not key:
            raise RuntimeError(".env に VOYAGE_API_KEY を入れてください（方式A）")
        _client = voyageai.Client(api_key=key)
    out = []
    for i in range(0, len(texts), BATCH):
        r = _client.embed(texts[i:i + BATCH], model=VOYAGE_MODEL, input_type=kind)
        out.extend(r.embeddings)
    return out


def _ruri(texts, kind):
    global _local
    if _local is None:
        from sentence_transformers import SentenceTransformer
        _local = SentenceTransformer(LOCAL_MODEL)
    prefix = "検索クエリ: " if kind == "query" else "検索文書: "
    return _local.encode([prefix + t for t in texts], normalize_embeddings=True).tolist()


def embed(texts: list[str], kind: str = "document") -> list[list[float]]:
    """文章のリストをベクトルのリストに変換する。

    kind: "document"（取り込み時） か "query"（検索時）
    """
    if not texts:
        return []
    if MODE == "local":
        return _ruri(texts, kind)
    return _voyage(texts, kind)
