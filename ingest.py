"""取り込み（整形 → 分割 → 索引登録）

使い方:
  python ingest.py inbox/            # 取り込み（ベクトル化あり）
  python ingest.py inbox/ --dry-run  # 分割結果の件数だけ確認（DB・APIを使わない）

▶ ハンズオン Step 1（PLAUD・文字起こし）
▶ Step 3 で名刺CSVの変換関数を足す
"""
import json
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import sqlite_vec
from dotenv import load_dotenv

load_dotenv()
HERE = Path(__file__).parent


def connect(path: str | None = None) -> sqlite3.Connection:
    """DBに接続し、sqlite-vec を読み込み、schema.sql を適用する。"""
    db = sqlite3.connect(path or os.getenv("HUB_DB_PATH", "hub.db"))
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    db.executescript((HERE / "schema.sql").read_text(encoding="utf8"))
    return db


def split(text: str, size: int = 600, overlap: int = 100) -> list[str]:
    """本文を検索の単位（断片）に分割する。
    なるべく行（＝発言）の切れ目で切り、前の断片の末尾 overlap 字を次に重ねる。"""
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = text.rfind("\n", start + size // 2, end)  # 後半にある改行で切る
            if cut > start:
                end = cut
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


def add(db, source, ext_id, title, happened, people, companies, path, body,
        summary: str = "", dry_run: bool = False) -> int:
    """会話1件を conversations / chunks / chunks_fts / chunks_vec に登録する。
    取り込み済み（source, ext_id が重複）の場合は何もしない。戻り値は登録した断片数。"""
    head = f"[{happened[:10]} {title}" + (f" / {'・'.join(people)}" if people else "") + "]"
    pieces = [f"{head}\n（要約）\n{c}" for c in split(summary)] + \
             [f"{head}\n{c}" for c in split(body)]
    if dry_run:
        return len(pieces)

    if db.execute("SELECT 1 FROM conversations WHERE source=? AND ext_id=?",
                  (source, ext_id)).fetchone():
        return 0

    import embed
    vecs = embed.embed(pieces, kind="document")  # 先にAPIを呼び、失敗したらDBは触らない

    with db:
        cur = db.execute(
            "INSERT INTO conversations(source, ext_id, title, happened, people, companies, path)"
            " VALUES (?,?,?,?,?,?,?)",
            (source, ext_id, title, happened, json.dumps(people, ensure_ascii=False),
             json.dumps(companies, ensure_ascii=False), str(path)))
        conv_id = cur.lastrowid
        for seq, (text, vec) in enumerate(zip(pieces, vecs)):
            cid = db.execute("INSERT INTO chunks(conv_id, seq, text) VALUES (?,?,?)",
                             (conv_id, seq, text)).lastrowid
            db.execute("INSERT INTO chunks_fts(rowid, text) VALUES (?,?)", (cid, text))
            db.execute("INSERT INTO chunks_vec(rowid, embedding) VALUES (?,?)",
                       (cid, sqlite_vec.serialize_float32(vec)))
    return len(pieces)


# ---- 入力元ごとの変換関数（どれも add() に渡す dict を返す） ----

def _mmss(ms: int) -> str:
    s = ms // 1000
    return f"{s // 60:02d}:{s % 60:02d}"


def load_plaud(path):
    """inbox/plaud/ のPLAUD録音JSON（文字起こし＋AI要約）1ファイルを読み込む。"""
    d = json.loads(Path(path).read_text(encoding="utf8"))
    body = "\n".join(f"[{_mmss(u['start'])}] {u.get('speaker') or '?'}: {u['text']}"
                     for u in d["utterances"])
    return dict(source="plaud", ext_id=d["ext_id"], title=d.get("title") or Path(path).stem,
                happened=d["happened"], people=d.get("people", []),
                companies=d.get("companies", []), path=path, body=body,
                summary=d.get("summary") or "")


def load_transcript(path):
    """inbox/transcripts/ の文字起こし1ファイル（.txt / .md）を読み込む。
    ファイル名の先頭が YYYY-MM-DD ならその日付、なければ更新日時を使う。"""
    p = Path(path)
    m = re.match(r"(\d{4}-\d{2}-\d{2})", p.name)
    happened = m.group(1) if m else datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes")
    return dict(source="transcript", ext_id=p.name, title=p.stem, happened=happened,
                people=[], companies=[], path=path, body=p.read_text(encoding="utf8"))


def load_cards(path):
    """inbox/cards/ の名刺CSVを people に登録する。"""
    # TODO(Step 3)
    raise NotImplementedError


LOADERS = [
    ("plaud", "*.json", load_plaud),
    ("transcripts", "*.txt", load_transcript),
    ("transcripts", "*.md", load_transcript),
]


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    root = Path(args[0] if args else "inbox")
    db = None if dry else connect()
    total = 0
    for sub, pattern, loader in LOADERS:
        for f in sorted((root / sub).glob(pattern)):
            rec = loader(f)
            n = add(db, dry_run=dry, **rec)
            total += n
            print(f"{'skip' if n == 0 else f'{n:4d}断片'}  {rec['happened'][:10]}  {rec['title']}")
    print(f"合計 {total} 断片{'（dry-run）' if dry else ''}")
    if db:
        print("DB: conversations =", db.execute("SELECT count(*) FROM conversations").fetchone()[0],
              "/ chunks =", db.execute("SELECT count(*) FROM chunks").fetchone()[0])
