"""Claude Code の実行ログを集める（応用編）

~/.claude/projects/<プロジェクト>/<セッションID>.jsonl を読み、
「自分の依頼」と「Claude の返答」の本文だけを抜き出して、1セッション1ファイルの JSON にする。
ツールの出力（ファイルの中身・コマンドの結果など）は捨てる。全体の 9割以上がこれで、検索の邪魔になるため。

使い方:
  python collect_ailog.py            # inbox/ailog/ に書き出す（書き出し済みで変化のないものは飛ばす）
  python collect_ailog.py --dry-run  # 件数と文字数だけ表示（何も書かない）

その後 python ingest.py inbox/ で取り込む。

▶ 応用編 ③
"""
import json
import os
import re
import sys
from pathlib import Path

from dotenv import dotenv_values

HERE = Path(__file__).parent
LOG_ROOT = Path(os.getenv("HUB_AILOG_ROOT", Path.home() / ".claude" / "projects"))
OUT = HERE / "inbox" / "ailog"
EXCLUDE = [s for s in os.getenv("HUB_AILOG_EXCLUDE", "").split(",") if s]  # 除外するプロジェクト名の一部
MAX_MSG = 2000   # 1発言あたりの上限文字数（長い返答は先頭だけ残す）
HUB_TOOL_PREFIX = "mcp__hub__"   # ハブの道具の名前（.mcp.json のサーバー名 hub）

# 人の依頼ではない、機械が差し込むメッセージの書き出し
NOT_HUMAN = ("Base directory for this skill", "<task-notification>", "Another Claude session",
             "This session is being continued", "Continue from where you left",
             "[Request interrupted", "[Image: source:", "Caveat:", "<local-command-")

# 伏せ字にする文字列（API キー・トークン・パスワードらしきもの）
SECRET_PATTERNS = [
    r"\b(?:sk|pk|rk)-[A-Za-z0-9_\-]{16,}",           # OpenAI / Anthropic など
    r"\bpa-[A-Za-z0-9_\-]{16,}",                       # Voyage AI
    r"\b(?:ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{16,}",  # GitHub
    r"\bxox[abposr]-[A-Za-z0-9\-]{10,}",               # Slack
    r"\bAKIA[0-9A-Z]{16}\b",                            # AWS
    r"\bAIza[0-9A-Za-z_\-]{30,}",                       # Google
    r"(?i)bearer\s+[A-Za-z0-9._\-]{20,}",
    r"(?i)(?:password|passwd|secret|token|api[_-]?key)\s*[:=]\s*\S{6,}",
]


def _random_like(m: re.Match) -> str:
    """32文字以上で、大文字・小文字・数字がそれぞれ2つ以上混ざる文字列は鍵とみなして伏せる。
    （ファイルパスやプロジェクト名のような、小文字中心の長い文字列は残す）"""
    s = m.group(0)
    mixed = (sum(c.isupper() for c in s) >= 2 and sum(c.islower() for c in s) >= 2
             and sum(c.isdigit() for c in s) >= 2)
    return "［伏せ字］" if mixed else s


def _known_secrets() -> list[str]:
    """.env に書いてある値そのものも伏せ字の対象にする。"""
    vals = dotenv_values(HERE / ".env").values()
    return [v for v in vals if v and len(v) >= 12]


def scrub(text: str, known: list[str]) -> str:
    for v in known:
        text = text.replace(v, "［伏せ字］")
    for p in SECRET_PATTERNS:
        text = re.sub(p, "［伏せ字］", text)
    return re.sub(r"[A-Za-z0-9_\-]{32,}", _random_like, text)


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(x.get("text", "") for x in content if x.get("type") == "text")
    return ""


def _clean(text: str) -> str:
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S)
    text = re.sub(r"<command-(?:message|args)>.*?</command-(?:message|args)>", "", text, flags=re.S)
    text = re.sub(r"<command-name>(.*?)</command-name>", r"\1", text, flags=re.S)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:MAX_MSG] + ("…（以下略）" if len(text) > MAX_MSG else "")


def _uses_hub(message: dict) -> bool:
    """返答の中でハブの道具（mcp__hub__search_hub など）を呼んだか。"""
    content = message.get("content")
    return isinstance(content, list) and any(
        isinstance(x, dict) and x.get("type") == "tool_use" and x.get("name", "").startswith(HUB_TOOL_PREFIX)
        for x in content)


def read_session(path: Path) -> dict | None:
    """1セッションの .jsonl を、依頼と返答の並びにまとめる。人の依頼が1つも無ければ None。

    ハブの道具を使って答えたやり取り（依頼＋返答のひとまとまり）は丸ごと除く。
    その返答はハブの記録の写しなので、取り込むと元の記録より上に出てしまうため（構築編 B-5）。"""
    turns, title, ai_title, cwd, first, last = [], "", "", "", "", ""
    exchange, hub_used, dropped = [], False, 0

    def flush():
        nonlocal exchange, hub_used, dropped
        if hub_used:
            dropped += 1
        else:
            turns.extend(exchange)
        exchange, hub_used = [], False

    for line in path.open(encoding="utf8", errors="ignore"):
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = d.get("type")
        if t == "custom-title":
            title = d.get("customTitle") or title
        elif t == "ai-title":
            ai_title = d.get("aiTitle") or ai_title
        if t not in ("user", "assistant") or d.get("isSidechain"):
            continue
        if d.get("isMeta") or d.get("isCompactSummary") or d.get("isVisibleInTranscriptOnly"):
            continue
        ts = d.get("timestamp", "")
        cwd = cwd or d.get("cwd", "")
        message = d.get("message") or {}
        if t == "assistant" and _uses_hub(message):
            hub_used = True
        text = _clean(_text_of(message.get("content")))
        if not text:
            continue
        if t == "user":
            origin = (d.get("origin") or {}).get("kind")
            if (origin and origin != "human") or text.startswith(NOT_HUMAN):
                continue
            flush()          # 新しい依頼が来たら、前のやり取りを確定する
            who = "依頼"
        else:
            who = "Claude"
        first, last = first or ts, ts or last
        exchange.append((ts, who, text))
    flush()
    if not any(w == "依頼" for _, w, _ in turns):
        return None if not dropped else dict(empty=True, dropped=dropped)
    return dict(title=title or ai_title, cwd=cwd, first=first, last=last, turns=turns, dropped=dropped)


def _local(ts: str) -> str:
    """UTC の時刻（...Z）を日本時間の YYYY-MM-DDTHH:MM にする。"""
    from datetime import datetime, timedelta, timezone
    try:
        t = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone(timedelta(hours=9)))
        return t.strftime("%Y-%m-%dT%H:%M")
    except ValueError:
        return ts[:16]


def main(dry: bool) -> None:
    known = _known_secrets()
    files = sorted(LOG_ROOT.glob("*/*.jsonl"))
    total_in = total_out = n = 0
    for f in files:
        if any(x in f.parent.name for x in EXCLUDE):
            print(f"除外  {f.parent.name}")
            continue
        s = read_session(f)
        if not s:
            continue
        out = OUT / f"{f.stem}.json"
        if s.get("empty"):
            # ハブへの質問だけのセッション。中身を空にして書き出す（ingest.py が索引から外す）
            print(f"除外 ハブへの質問だけのセッション（{s['dropped']}件のやり取り） {f.stem[:8]}")
            if not dry and out.exists():
                old = json.loads(out.read_text(encoding="utf8"))
                old.update(body="", excluded="ハブの道具を使ったやり取りのみ")
                out.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf8")
            continue
        project = Path(s["cwd"]).name or f.parent.name
        body = "\n\n".join(f"[{_local(ts)[11:]}] {who}: {text}" for ts, who, text in s["turns"])
        body = scrub(body, known)
        first_req = next(text for _, w, text in s["turns"] if w == "依頼")
        title = s["title"] or first_req.splitlines()[0][:40]
        rec = dict(kind="ailog", source="claude-code", ext_id=f.stem, title=f"{project}｜{title}",
                   happened=_local(s["first"]), last=_local(s["last"]), project=project,
                   people=[], companies=[], body=body)
        total_in += f.stat().st_size
        total_out += len(body)
        n += 1
        status = "新規"
        if out.exists():
            old = json.loads(out.read_text(encoding="utf8"))
            status = "変化なし" if old.get("body") == body else "更新"
        note = f"（ハブへの質問 {s['dropped']}件を除外）" if s["dropped"] else ""
        print(f"{status:4s} {rec['happened'][:10]} {len(s['turns']):4d}発言 {len(body):7,d}字  {rec['title'][:60]}{note}")
        if not dry and status != "変化なし":
            OUT.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf8")
    print(f"合計 {n} セッション / 元のログ {total_in / 1e6:.1f}MB → 本文 {total_out:,}字"
          f"{'（dry-run）' if dry else ''}")


if __name__ == "__main__":
    main("--dry-run" in sys.argv)
