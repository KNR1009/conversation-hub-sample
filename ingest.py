"""取り込み（整形 → 分割 → 索引登録）

使い方: python ingest.py inbox/

▶ ハンズオン Step 1 で実装する（文字起こし）
▶ Step 3 で名刺CSVの変換関数を足す
"""
import sqlite3


def connect(path: str = "hub.db") -> sqlite3.Connection:
    """DBに接続し、sqlite-vec を読み込み、schema.sql を適用する。"""
    # TODO(Step 1)
    raise NotImplementedError


def split(text: str, size: int = 600, overlap: int = 100) -> list[str]:
    """本文を検索の単位（断片）に分割する。"""
    # TODO(Step 1)
    raise NotImplementedError


def add(db, source, ext_id, title, happened, people, companies, path, body) -> None:
    """会話1件を conversations / chunks / chunks_fts / chunks_vec に登録する。
    取り込み済み（source, ext_id が重複）の場合は何もしない。"""
    # TODO(Step 1)
    raise NotImplementedError


# ---- 入力元ごとの変換関数 ----

def load_plaud(path):
    """inbox/plaud/ のPLAUD録音JSON（文字起こし＋AI要約）1ファイルを読み込む。"""
    # TODO(Step 1)
    raise NotImplementedError


def load_transcript(path):
    """inbox/transcripts/ の文字起こし1ファイルを読み込む。"""
    # TODO(Step 1)
    raise NotImplementedError


def load_cards(path):
    """inbox/cards/ の名刺CSVを people に登録する。"""
    # TODO(Step 3)
    raise NotImplementedError


if __name__ == "__main__":
    # TODO(Step 1): 引数のフォルダを走査し、入力元ごとの関数で取り込む
    raise NotImplementedError
