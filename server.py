"""MCPサーバー（検索の道具）

Claude Code から stdio 方式で起動される（.mcp.json）。
mcp 2.x では FastMCP は MCPServer という名前になっている。

道具:
  search_hub   … キーワード検索（FTS5 trigram）＋意味検索（sqlite-vec）を RRF で合成
  get_timeline … 期間内の会話の一覧
  get_person   … 人物の直近の会話（人物表は Step 3 で充実させる）

▶ ハンズオン Step 2
"""
import json
import os
import re
from pathlib import Path

import sqlite_vec
from mcp.server.mcpserver import MCPServer

import ingest

HERE = Path(__file__).parent
DB_PATH = os.getenv("HUB_DB_PATH", str(HERE / "hub.db"))
RRF_K = 60          # RRF の定数（順位の差をなだらかにする）
CANDIDATES = 50     # 各検索から何件まで候補を取るか
PER_CONV = 3        # 同じ会話から出す断片の上限（1会議に偏らないように）
SNIPPET = 500       # 1断片あたり返す文字数
MAX_DIST = float(os.getenv("HUB_MAX_DIST")) if os.getenv("HUB_MAX_DIST") else None  # 意味検索の距離の上限

mcp = MCPServer(
    name="hub",
    instructions=(
        "過去の会議・会話の記録（カンバセーションハブ）を検索する道具です。"
        "記録の種類は 会議・メール・AIログ・登壇資料 で、kind で絞り込めます。"
        "会議での発言や決まったことを聞かれたら kind=会議 で探してください。"
        "AIログは Claude との作業の記録で、過去の回答の写しを含むことがあります。"
        "同じ内容が会議・資料・メールにもあるときは、そちら（一次情報）を出所として引用してください。"
        "人物・会社・過去のやり取りに触れる前に search_hub を呼んでください。"
        "結果は日付と出所を付けて引用し、3か月より古い情報は「当時は」と明示してください。"
        "結果が無いときは「記録がありません」と答え、推測で補わないでください。"
    ),
)

_db = None

# 記録の種類（DB の値 → 表示名）。応用編で追加
KIND_JA = {"meeting": "会議", "mail": "メール", "ailog": "AIログ", "slide": "登壇資料"}


def _kind_code(kind: str) -> str:
    """kind 引数を DB の値にそろえる。日本語（会議・メール…）でも英語（meeting…）でも受け付ける。"""
    kind = (kind or "").strip()
    if not kind:
        return ""
    for code, ja in KIND_JA.items():
        if kind in (code, ja):
            return code
    raise ValueError(f"kind は {'・'.join(KIND_JA.values())} のどれかにしてください: {kind}")


def db():
    global _db
    if _db is None:
        _db = ingest.connect(DB_PATH)
    return _db


# ---- 検索の部品 ----

def _terms(query: str) -> list[str]:
    """質問を語に分ける。
    1) 空白・句読点で区切る
    2) 文章のまま聞かれても探せるよう、英数字・カタカナ・漢字のまとまりでさらに切る
       （ひらがなは「の」「を」「で」などの助詞が多いので区切りとして扱う）
       例: 「経理の仕訳をAIで」→ 経理の仕訳をAIで / 経理 / 仕訳 / AI
    1文字の語は一致しすぎるので使わない。"""
    out = []
    for part in re.split(r"[\s、。，．,.!?！？「」『』（）()・/]+", query):
        if not part:
            continue
        out.append(part)
        out += re.findall(r"[A-Za-z0-9＆&\-]+|[ァ-ヶー]+|[一-龥々〆ヵヶ]+", part)
    return [t for t in dict.fromkeys(out) if len(t) >= 2]


def _keyword(query: str, n: int) -> list[int]:
    """キーワード検索。
    候補集め: 3文字以上の語は FTS5（trigram）、2文字の語は LIKE で探す
             （trigram は3文字未満の語に一致しないため。README「つまずきやすい点」）
    順位付け: 質問の語を多く含む断片ほど上。同数なら FTS の順位（bm25）を優先する。"""
    terms = _terms(query)
    if not terms:
        return []
    long_ = [t for t in terms if len(t) >= 3]
    short = [t for t in terms if len(t) < 3]
    pool = n * 4
    ids: list[int] = []
    if long_:
        q = " OR ".join('"' + t.replace('"', '""') + '"' for t in long_)
        ids += [r[0] for r in db().execute(
            "SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT ?",
            (q, pool))]
    for t in short:
        ids += [r[0] for r in db().execute(
            "SELECT id FROM chunks WHERE text LIKE ? LIMIT ?", (f"%{t}%", pool))]
    ids = list(dict.fromkeys(ids))  # 重複を除いて順序を保つ
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    text = {cid: t.lower() for cid, t in db().execute(
        f"SELECT id, text FROM chunks WHERE id IN ({marks})", ids)}
    low = [t.lower() for t in terms]
    order = {cid: i for i, cid in enumerate(ids)}
    ids.sort(key=lambda c: (-sum(t in text[c] for t in low), order[c]))
    return ids[:n]


def _vector(query: str, n: int) -> dict[int, float]:
    """意味検索。質問をベクトルにして、距離が近い断片から順に {断片ID: 距離} で返す。
    意味検索は無関係な質問にも「一番近いもの」を必ず返すため、
    HUB_MAX_DIST を決めたら、それより遠いものは捨てる（実データで調整する）。"""
    import embed
    vec = embed.embed([query], kind="query")[0]
    rows = db().execute(
        "SELECT rowid, distance FROM chunks_vec WHERE embedding MATCH ? AND k = ? ORDER BY distance",
        (sqlite_vec.serialize_float32(vec), n)).fetchall()
    return {cid: d for cid, d in rows if MAX_DIST is None or d <= MAX_DIST}


def _rrf(*rankings: list[int]) -> dict[int, float]:
    """RRF（Reciprocal Rank Fusion）: 各検索での順位 r に 1/(60+r) を足し合わせる。"""
    score: dict[int, float] = {}
    for ranking in rankings:
        for r, cid in enumerate(ranking, 1):
            score[cid] = score.get(cid, 0.0) + 1.0 / (RRF_K + r)
    return score


def _body(text: str) -> str:
    """断片の先頭にある見出し行 [YYYY-MM-DD 題名] を外す。"""
    return text.split("\n", 1)[1] if text.startswith("[") and "\n" in text else text


# ---- 道具 ----

@mcp.tool()
def search_hub(query: str, since: str = "", person: str = "", kind: str = "", limit: int = 8) -> str:
    """過去の会議・メール・AIとの作業ログ・登壇資料を検索する。人・会社・過去の経緯に触れる前に必ず使う。

    query: 探したい内容。固有名詞や要点の語を空白で区切ると精度が上がる（例: "採用 エンジニア 費用"）。
    since: この日付以降に絞る（YYYY-MM-DD）。
    person: 相手の名前で絞る（参加者欄か本文に含まれるもの）。
    kind: 記録の種類で絞る（会議・メール・AIログ・登壇資料）。空なら全種類。
          会議の内容を探すなら "会議"。AIログは作業の記録で、過去の回答の写しを含むことがある。
    limit: 返す件数（最大20）。
    """
    limit = max(1, min(int(limit), 20))
    try:
        kind = _kind_code(kind)
    except ValueError as e:
        return str(e)
    pool = CANDIDATES * (4 if since or person or kind else 1)  # 絞り込むときは候補を多めに取る
    kw = _keyword(query, pool)
    note = ""
    try:
        dist = _vector(query, pool)
    except Exception as e:  # APIキー未設定などでも、キーワード検索だけで返す
        dist, note = {}, f"（注意: 意味検索を使えませんでした: {e}。キーワード検索のみの結果です）\n"
    vec = list(dist)
    if not kw and vec:
        note += ("（注意: キーワードでは一致がありません。以下は意味が近い候補だけで、"
                 "関係が薄い可能性があります。内容で判断し、無関係なら「記録がありません」と答えてください）\n")
    score = _rrf(kw, vec)
    if not score:
        return "記録がありません。"

    ids = sorted(score, key=score.get, reverse=True)
    marks = ",".join("?" * len(ids))
    rows = {r[0]: r for r in db().execute(
        f"SELECT c.id, c.seq, c.text, v.id, v.source, v.title, v.happened, v.people, v.path, v.kind"
        f" FROM chunks c JOIN conversations v ON v.id = c.conv_id WHERE c.id IN ({marks})", ids)}

    kw_set, vec_set = set(kw), set(vec)
    out, per_conv = [], {}
    for cid in ids:
        r = rows.get(cid)
        if not r:
            continue
        _, seq, text, conv_id, source, title, happened, people, path, rkind = r
        if kind and rkind != kind:
            continue
        if since and happened[:10] < since:
            continue
        if person and person not in (people or "") and person not in text:
            continue
        if per_conv.get(conv_id, 0) >= PER_CONV:
            continue
        per_conv[conv_id] = per_conv.get(conv_id, 0) + 1
        how = "＋".join(k for k, s in (("キーワード", kw_set), ("意味", vec_set)) if cid in s)
        if cid in dist:
            how += f"・距離 {dist[cid]:.3f}"
        body = _body(text)
        if len(body) > SNIPPET:
            body = body[:SNIPPET] + "…"
        out.append(f"[{len(out) + 1}] {happened[:10]} 『{title}』"
                   f"（種類: {KIND_JA.get(rkind, rkind)} / 出所: {source} / 会話ID {conv_id} / 断片 {seq} / 一致: {how}）\n{body}")
        if len(out) >= limit:
            break
    if not out:
        return note + "記録がありません。"
    return note + "\n\n".join(out)


@mcp.tool()
def get_timeline(start: str, end: str, kind: str = "") -> str:
    """期間内の記録の一覧（日付・種類・題名・相手）を返す。週次の振り返りに使う。

    start, end: YYYY-MM-DD（end の日も含む）。
    kind: 記録の種類で絞る（会議・メール・AIログ・登壇資料）。空なら全種類。
    """
    try:
        kind = _kind_code(kind)
    except ValueError as e:
        return str(e)
    rows = db().execute(
        "SELECT v.id, v.happened, v.title, v.source, v.people, v.kind, count(c.id)"
        " FROM conversations v LEFT JOIN chunks c ON c.conv_id = v.id"
        " WHERE substr(v.happened, 1, 10) BETWEEN ? AND ? AND (? = '' OR v.kind = ?)"
        " GROUP BY v.id ORDER BY v.happened", (start, end, kind, kind)).fetchall()
    if not rows:
        return f"{start}〜{end} の記録がありません。"
    lines = []
    for cid, happened, title, source, people, rkind, n in rows:
        who = "・".join(json.loads(people or "[]")) or "相手未登録"
        lines.append(f"- {happened[:16].replace('T', ' ')} 〔{KIND_JA.get(rkind, rkind)}〕『{title}』 {who}"
                     f"（{source} / 会話ID {cid} / {n}断片）")
    return f"{start}〜{end}: {len(rows)}件\n" + "\n".join(lines)


@mcp.tool()
def get_person(name: str) -> str:
    """人物の基本情報と、直近の会話5件の見出しを返す。会食やMTGの前の準備に使う。

    name: 人物名（姓だけでも可）。
    """
    d = db()
    lines = []
    p = d.execute("SELECT name, company, title, last_met, memo FROM people"
                  " WHERE name = ? OR aliases LIKE ?", (name, f'%"{name}"%')).fetchone()
    if p:
        lines.append(f"{p[0]}（{p[1] or '会社不明'} {p[2] or ''}）最終接触: {p[3] or '不明'}")
        if p[4]:
            lines.append(f"メモ: {p[4]}")
    # 人物表（Step 3 で名刺から作る）が無くても、参加者欄と本文から直近の会話を探す
    convs = d.execute(
        "SELECT v.id, v.happened, v.title FROM conversations v"
        " WHERE v.people LIKE ? OR EXISTS (SELECT 1 FROM chunks c WHERE c.conv_id = v.id AND c.text LIKE ?)"
        " ORDER BY v.happened DESC LIMIT 5", (f"%{name}%", f"%{name}%")).fetchall()
    if not p and not convs:
        return f"「{name}」の記録がありません。"
    if convs:
        lines.append("直近の会話:")
        lines += [f"- {h[:10]} 『{t}』（会話ID {cid}）" for cid, h, t in convs]
    return "\n".join(lines)


if __name__ == "__main__":
    mcp.run()  # 既定は stdio。ChatGPT などからネット越しに使うときは transport="streamable-http"
