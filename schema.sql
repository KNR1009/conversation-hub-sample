-- Conversation Hub テーブル定義
-- chunks / chunks_fts / chunks_vec は同じ rowid でそろえて登録する

-- 記録1件（会議1回、メール1スレッド、AIとの作業1セッション、登壇資料1本）
-- 名前は Step 1 からの互換のため conversations のまま
CREATE TABLE IF NOT EXISTS conversations(
  id        INTEGER PRIMARY KEY,
  kind      TEXT NOT NULL DEFAULT 'meeting',  -- 種類: meeting / mail / ailog / slide（応用編で追加）
  source    TEXT NOT NULL,      -- plaud / tldv / facebook / messenger / line ...
  ext_id    TEXT,               -- 元データ側のID（重複取り込み防止）
  title     TEXT,
  happened  TEXT NOT NULL,      -- ISO形式の日時 2026-11-24T19:00
  people    TEXT,               -- JSON配列 ["Aさん","Bさん"]
  companies TEXT,               -- JSON配列
  path      TEXT,               -- inbox内の元ファイル
  UNIQUE(source, ext_id)
);

-- 検索の単位（400〜800字の断片）
CREATE TABLE IF NOT EXISTS chunks(
  id      INTEGER PRIMARY KEY,
  conv_id INTEGER NOT NULL REFERENCES conversations(id),
  seq     INTEGER NOT NULL,
  text    TEXT NOT NULL
);

-- キーワード検索（日本語のため trigram）
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts
  USING fts5(text, tokenize='trigram');

-- 意味検索（次元数は使う埋め込みモデルに合わせる。voyage-3.5 の既定は1024）
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec
  USING vec0(embedding float[1024]);

-- 人物（名刺＋会話から作る）
CREATE TABLE IF NOT EXISTS people(
  id       INTEGER PRIMARY KEY,
  name     TEXT UNIQUE,
  aliases  TEXT,                -- 表記ゆれ（JSON配列）
  company  TEXT,
  title    TEXT,
  last_met TEXT,
  memo     TEXT
);

CREATE INDEX IF NOT EXISTS idx_conversations_happened ON conversations(happened);
CREATE INDEX IF NOT EXISTS idx_chunks_conv ON chunks(conv_id);
