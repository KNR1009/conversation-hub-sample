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
import unicodedata
from datetime import datetime
from pathlib import Path

import sqlite_vec
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")   # どのフォルダから起動されてもプロジェクトの .env を読む
HERE = Path(__file__).parent


def connect(path: str | None = None) -> sqlite3.Connection:
    """DBに接続し、sqlite-vec を読み込み、schema.sql を適用する。"""
    p = Path(path or os.getenv("HUB_DB_PATH", "hub.db"))
    if not p.is_absolute():
        p = HERE / p     # 相対パスはプロジェクトのフォルダ基準（別のツールから起動されても同じDBを開く）
    db = sqlite3.connect(p)
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    db.executescript((HERE / "schema.sql").read_text(encoding="utf8"))
    _migrate(db)
    return db


KINDS = ("meeting", "mail", "ailog", "slide")  # 記録の種類（会議・メール・AIログ・登壇資料）


def _migrate(db) -> None:
    """古い hub.db を今の形にそろえる（何度実行しても安全）。
    応用編: conversations に種類の列 kind を足す。既存の記録はすべて会議（meeting）として扱う。"""
    cols = {r[1] for r in db.execute("PRAGMA table_info(conversations)")}
    if "kind" not in cols:
        with db:
            db.execute("ALTER TABLE conversations ADD COLUMN kind TEXT NOT NULL DEFAULT 'meeting'")
    db.execute("CREATE INDEX IF NOT EXISTS idx_conversations_kind ON conversations(kind)")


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


LAST_ACTION = ""


def _remove(db, conv_id: int) -> None:
    """記録1件を索引（4つの表）から外す。原本（inbox）には触らない。"""
    ids = [c for (c,) in db.execute("SELECT id FROM chunks WHERE conv_id=?", (conv_id,))]
    for cid in ids:
        db.execute("DELETE FROM chunks_fts WHERE rowid=?", (cid,))
        db.execute("DELETE FROM chunks_vec WHERE rowid=?", (cid,))
    db.execute("DELETE FROM chunks WHERE conv_id=?", (conv_id,))
    db.execute("DELETE FROM conversations WHERE id=?", (conv_id,))


def add(db, source, ext_id, title, happened, people, companies, path, body,
        summary: str = "", kind: str = "meeting", pages: list[str] | None = None,
        dry_run: bool = False) -> int:
    """記録1件を conversations / chunks / chunks_fts / chunks_vec に登録する。
    kind は記録の種類（KINDS のどれか）。
    pages を渡すと（登壇資料など）、1ページ＝1断片を基本に分ける。見出しに p.番号 を付ける。
    取り込み済み（source, ext_id が重複）で中身が同じなら何もしない。
    中身が変わっていたら（AIログの続きなど）古いものを外して入れ直す。中身が空になったら外すだけ。
    戻り値は登録した断片数。何をしたかは LAST_ACTION（new / skip / replace / remove）に残す。"""
    global LAST_ACTION
    if kind not in KINDS:
        raise ValueError(f"kind は {KINDS} のどれかにしてください: {kind}")
    head = f"[{happened[:10]} {title}" + (f" / {'・'.join(people)}" if people else "") + "]"
    pieces = [f"{head}\n（要約）\n{c}" for c in split(summary)]
    if pages is not None:
        pieces += [f"{head[:-1]} p.{n}]\n{c}"
                   for n, page in enumerate(pages, 1) for c in split(page)]
    else:
        pieces += [f"{head}\n{c}" for c in split(body)]
    if dry_run:
        return len(pieces)

    row = db.execute("SELECT id FROM conversations WHERE source=? AND ext_id=?",
                     (source, ext_id)).fetchone()
    old_id = row[0] if row else None
    if old_id is not None:
        stored = [t for (t,) in db.execute(
            "SELECT text FROM chunks WHERE conv_id=? ORDER BY seq", (old_id,))]
        if stored == pieces:
            LAST_ACTION = "skip"
            return 0
    if not pieces:
        if old_id is not None:
            with db:
                _remove(db, old_id)
        LAST_ACTION = "remove" if old_id is not None else "skip"
        return 0

    import embed
    vecs = embed.embed(pieces, kind="document")  # 先にAPIを呼び、失敗したらDBは触らない

    with db:
        if old_id is not None:
            _remove(db, old_id)                   # 入れ直し（同じ取引の中なので、途中で失敗しても元のまま）
        LAST_ACTION = "replace" if old_id is not None else "new"
        cur = db.execute(
            "INSERT INTO conversations(kind, source, ext_id, title, happened, people, companies, path)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (kind, source, ext_id, title, happened, json.dumps(people, ensure_ascii=False),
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
    return dict(kind="meeting", source="plaud", ext_id=d["ext_id"], title=d.get("title") or Path(path).stem,
                happened=d["happened"], people=d.get("people", []),
                companies=d.get("companies", []), path=path, body=body,
                summary=d.get("summary") or "")


def load_transcript(path):
    """inbox/transcripts/ の文字起こし1ファイル（.txt / .md）を読み込む。
    ファイル名の先頭が YYYY-MM-DD ならその日付、なければ更新日時を使う。"""
    p = Path(path)
    m = re.match(r"(\d{4}-\d{2}-\d{2})", p.name)
    happened = m.group(1) if m else datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes")
    return dict(kind="meeting", source="transcript", ext_id=p.name, title=p.stem, happened=happened,
                people=[], companies=[], path=path, body=p.read_text(encoding="utf8"))


def _clean_page(text: str) -> str:
    """スライド1枚の文字を整える（PDF 特有の不要な空白や字形をそろえる）。"""
    text = unicodedata.normalize("NFKC", text or "")      # ⾃⼰ → 自己 のような字形のゆれをそろえる
    lines = [re.sub(r"[ \t　]+", " ", l).strip() for l in text.splitlines()]
    return "\n".join(l for l in lines if l)


def load_slide(path):
    """登壇資料（PDF / PPTX）1ファイルを読み込む。1ページ（1スライド）ずつ pages に入れる。
    日付は ① ファイル名の YYYYMMDD（例: _20261112）② ファイル内の作成日 ③ 更新日時 の順に使う。
    （ダウンロードしたファイルは更新日時がダウンロードした日になるため ③ は最後の手段）"""
    p = Path(path)
    made = None
    if p.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(p)
        pages = [_clean_page(pg.extract_text()) for pg in reader.pages]
        try:
            made = reader.metadata and reader.metadata.creation_date
        except Exception:  # 作成日の書式が壊れている PDF もある
            made = None
    else:
        from pptx import Presentation
        prs = Presentation(p)
        pages = [_clean_page("\n".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame))
                 for s in prs.slides]
        made = prs.core_properties.created
    m = re.search(r"(20\d{2})[-_]?(\d{2})[-_]?(\d{2})", p.stem)
    if m:
        happened = f"{m[1]}-{m[2]}-{m[3]}"
    elif made:
        happened = made.date().isoformat()
    else:
        happened = datetime.fromtimestamp(p.stat().st_mtime).date().isoformat()
    title = re.sub(r"_?compressed$", "", p.stem)
    return dict(kind="slide", source="slides", ext_id=p.name, title=title, happened=happened,
                people=[], companies=[], path=path, body="", pages=pages)


def load_slide_text(path):
    """登壇資料の文字だけを保存した .md（Google Drive コネクタで読んだもの）を読み込む。
    先頭の --- で囲んだ部分に title / date / url などを書く。ページの区切りは無い。
    スライドで何度も出てくる目次などの同じ段落は、2回目以降を除く。"""
    p = Path(path)
    raw = p.read_text(encoding="utf8")
    meta, body = {}, raw
    if raw.startswith("---\n") and "\n---\n" in raw[4:]:
        head, body = raw[4:].split("\n---\n", 1)
        meta = dict(l.split(": ", 1) for l in head.splitlines() if ": " in l)
    body = re.sub(r"\\([_&#\[\]*~])", r"\1", body)          # マークダウンのエスケープ（\_ など）を外す
    seen, paras = set(), []
    for para in re.split(r"\n\s*\n", body):
        para = _clean_page(para)
        if para and para not in seen:
            seen.add(para)
            paras.append(para)
    title = meta.get("title") or p.stem
    happened = meta.get("date") or datetime.fromtimestamp(p.stat().st_mtime).date().isoformat()
    return dict(kind="slide", source="slides", ext_id=meta.get("drive_id") or p.name, title=title,
                happened=happened, people=[], companies=[], path=meta.get("url") or path,
                body="\n".join(paras))


def load_record(path):
    """collect_*.py が書き出した、そろえた形の JSON（1記録1ファイル）を読み込む。
    中身: kind / source / ext_id / title / happened / people / companies / body（summary は任意）"""
    d = json.loads(Path(path).read_text(encoding="utf8"))
    return dict(kind=d["kind"], source=d["source"], ext_id=d["ext_id"], title=d["title"],
                happened=d["happened"], people=d.get("people", []), companies=d.get("companies", []),
                path=path, body=d["body"], summary=d.get("summary") or "")


# ---- Gmail（応用編 ④）----------------------------------------------------
# inbox/mail/<threadId>.json … Gmail のスレッドをそのまま保存したもの（get_thread の結果）
MY_EMAILS = {e.strip().lower() for e in os.getenv("HUB_MY_EMAILS", "").split(",") if e.strip()}
SKIP_SUBJECT = ("[パスワード通知]", "[Password]")          # 添付のパスワードを知らせる自動メール
SKIP_SENDER = ("postmaster@", "mailer-daemon@", "no-reply@", "noreply@")
QUOTE_LINE = re.compile(   # 行全体がこの形なら、ここから下は返信元の引用
    r"^(On .+wrote:|20\d\d年\d{1,2}月\d{1,2}日.*\d{1,2}:\d{2}.*[:：]|20\d\d/\d{1,2}/\d{1,2}.*\d{1,2}:\d{2}.*[:：])$")
QUOTE_HEAD = re.compile(   # この書き出しの行から下は引用（Outlook 形式など）
    r"^(From:\s|差出人:\s|送信者:\s|-----\s*Original Message|-----\s*元のメッセージ|_{10,})")
BOILERPLATE = [            # 添付ファイル分離サービスなどが自動で差し込む文
    re.compile(r"[^\n]*添付ファイルはシステムにより分離.*?削除してください。", re.S),
    re.compile(r"[^\n]*attachment to this email has been separated.*?forwarding the email\.", re.S),
    re.compile(r"[^\n]*(DownloadCheck|eTransporter)[^\n]*"),   # 分離した添付のダウンロード用URL
    re.compile(r"(?m)^\s*\[image: [^\]]*\]\s*$"),                 # 本文に埋め込まれた画像の名前
]
SEPARATOR = re.compile(r"^\s*([-=＝─━*＊_~〜◆■□]\s*){8,}\s*$")
SIGN_HINT = re.compile(r"(TEL|Tel|tel|電話|〒|Mobile|携帯|https?://|@[\w.-]+\.\w+|株式会社|Co\.,\s*Ltd)")
PASSWORD_LINE = re.compile(r"(?i)(パスワード|パスコード|passcode|password|PW)\s*[:：]\s*\S+")
URL_SECRET = re.compile(r"(?i)([?&](?:pwd|passcode|token|key)=)[^\s&>]+")


def _strip_mail(text: str) -> str:
    """引用（返信元の本文）と署名を落とし、本人が書いた部分だけにする。"""
    text = text.replace("\r\n", "\n")
    for b in BOILERPLATE:
        text = b.sub("", text)
    lines = text.split("\n")
    out = []
    for ln in lines:
        if QUOTE_LINE.match(ln.strip()) or QUOTE_HEAD.match(ln.strip()):
            break                       # ここから下は返信元の引用
        if ln.lstrip().startswith(">"):
            continue
        out.append(ln)
    # 署名: 区切り線（または "-- "）から下が短く、連絡先らしい文字を含むなら切る
    for i, ln in enumerate(out):
        if SEPARATOR.match(ln) or ln.strip() == "--":
            rest = "\n".join(out[i + 1:])
            if len(out) - i <= 25 and SIGN_HINT.search(rest):
                out = out[:i]
                break
    body = "\n".join(out)
    body = PASSWORD_LINE.sub(lambda m: m.group(1) + "：［伏せ字］", body)
    body = URL_SECRET.sub(lambda m: m.group(1) + "［伏せ字］", body)
    return re.sub(r"\n{3,}", "\n\n", body).strip()


def _jst(iso: str) -> str:
    from datetime import timedelta, timezone
    t = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone(timedelta(hours=9)))
    return t.strftime("%Y-%m-%dT%H:%M")


def load_gmail(path):
    """Gmail のスレッド1つ（返信を含む）を1記録にする。"""
    d = json.loads(Path(path).read_text(encoding="utf8"))
    names, people, parts, title, first = {}, [], [], "", ""
    for m in d.get("messages", []):
        for a in m.get("addressDisplayNames", []):
            if a.get("displayName"):
                names[a["emailAddress"].lower()] = a["displayName"]
    for m in sorted(d.get("messages", []), key=lambda m: m.get("date", "")):
        subj, sender = m.get("subject", ""), m.get("sender", "").lower()
        if subj.startswith(SKIP_SUBJECT) or sender.startswith(SKIP_SENDER) or "DRAFT" in m.get("labelIds", []):
            continue
        text = _strip_mail(m.get("plaintextBody") or m.get("snippet") or "")
        if not text:
            continue
        when = _jst(m["date"])
        first = first or when
        title = title or re.sub(r"^((re|fw|fwd)\s*[:：]\s*)+", "", subj, flags=re.I).strip()
        who = names.get(sender, sender.split("@")[0])
        if sender in MY_EMAILS:
            who += "（自分）"
        parts.append(f"[{when.replace('T', ' ')}] {who}: {text}")
        for addr in [sender] + m.get("toRecipients", []) + m.get("ccRecipients", []):
            addr = addr.lower()
            if addr not in MY_EMAILS:
                n = names.get(addr, addr.split("@")[0])
                if n not in people:
                    people.append(n)
    return dict(kind="mail", source="gmail", ext_id=d["id"], title=title or "（件名なし）",
                happened=first or "", people=people, companies=[], path=d.get("viewUrl", str(path)),
                body="\n\n".join(parts))


def load_cards(path):
    """inbox/cards/ の名刺CSVを people に登録する。"""
    # TODO(Step 3)
    raise NotImplementedError


LOADERS = [
    ("plaud", "*.json", load_plaud),
    ("transcripts", "*.txt", load_transcript),
    ("transcripts", "*.md", load_transcript),
    ("slides", "*.pdf", load_slide),
    ("slides", "*.pptx", load_slide),
    ("slides", "*.md", load_slide_text),
    ("ailog", "*.json", load_record),   # collect_ailog.py が書き出す
    ("mail", "*.json", load_gmail),     # Gmail のスレッド（応用編 ④）
]

# 入力元のフォルダを inbox の外に置きたいとき（例: Google ドライブの同期フォルダ）は環境変数で指定する
SOURCE_DIRS = {"slides": os.getenv("HUB_SLIDES_DIR")}


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    root = Path(args[0] if args else "inbox")
    db = None if dry else connect()
    total = 0
    for sub, pattern, loader in LOADERS:
        folder = Path(SOURCE_DIRS.get(sub) or root / sub)
        for f in sorted(folder.glob(pattern)):
            rec = loader(f)
            n = add(db, dry_run=dry, **rec)
            total += n
            if dry:
                label = f"{n:4d}断片"
            else:
                label = {"skip": "skip", "remove": "外した",
                         "replace": f"{n:4d}断片（入れ直し）"}.get(LAST_ACTION, f"{n:4d}断片")
            print(f"{label}  {rec['happened'][:10]}  {rec['title']}")
    print(f"合計 {total} 断片{'（dry-run）' if dry else ''}")
    if db:
        print("DB: conversations =", db.execute("SELECT count(*) FROM conversations").fetchone()[0],
              "/ chunks =", db.execute("SELECT count(*) FROM chunks").fetchone()[0])
