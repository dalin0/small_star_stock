"""SQLite 访问层。"""
import os
import sqlite3

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE, "data", "small_star.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS stocks (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  market TEXT,
  sector TEXT,
  is_st INTEGER DEFAULT 0,
  price REAL DEFAULT 0,
  prev_close REAL DEFAULT 0,
  pct REAL DEFAULT 0,
  volume REAL DEFAULT 0,
  amount REAL DEFAULT 0,
  turnover REAL DEFAULT 0,
  pe REAL DEFAULT 0,
  pb REAL DEFAULT 0,
  market_cap REAL DEFAULT 0,
  float_cap REAL DEFAULT 0,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS pool (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  pool_type TEXT NOT NULL,
  trade_date TEXT NOT NULL,
  code TEXT NOT NULL,
  rank INTEGER,
  gain REAL,
  turnover REAL,
  pullback REAL,
  box30 REAL,
  box60 REAL,
  trigger TEXT,
  priority REAL,
  seal_time TEXT,
  open_times INTEGER DEFAULT 0,
  vol_ratio REAL,
  extra TEXT
);
CREATE INDEX IF NOT EXISTS idx_pool_type_date ON pool(pool_type, trade_date);

CREATE TABLE IF NOT EXISTS positions (
  code TEXT PRIMARY KEY,
  volume INTEGER DEFAULT 0,
  available INTEGER DEFAULT 0,
  cost REAL DEFAULT 0,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS blacklist (
  code TEXT PRIMARY KEY,
  name TEXT,
  reason TEXT,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS strategies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT,
  side TEXT,
  description TEXT,
  content TEXT,
  enabled INTEGER DEFAULT 1,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS ladder (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  trade_date TEXT,
  code TEXT,
  name TEXT,
  board_count INTEGER,
  sector TEXT,
  seal_time TEXT,
  open_times INTEGER DEFAULT 0,
  gain REAL,
  fund REAL DEFAULT 0,
  amount REAL DEFAULT 0,
  is_leader INTEGER DEFAULT 0,
  turnover REAL DEFAULT 0,
  price REAL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  trade_date TEXT,
  code TEXT,
  name TEXT,
  side TEXT,
  price REAL,
  volume INTEGER,
  amount REAL,
  pnl REAL,
  note TEXT
);

CREATE TABLE IF NOT EXISTS equity (
  trade_date TEXT PRIMARY KEY,
  total_asset REAL,
  cash REAL,
  market_value REAL,
  pnl REAL
);

CREATE TABLE IF NOT EXISTS klines (
  code TEXT,
  period TEXT,
  time TEXT,
  open REAL,
  high REAL,
  low REAL,
  close REAL,
  volume REAL,
  amount REAL,
  turnover REAL,
  PRIMARY KEY (code, period, time)
);

CREATE TABLE IF NOT EXISTS ticks (
  code TEXT,
  trade_date TEXT,
  time TEXT,
  price REAL,
  volume REAL,
  amount REAL,
  PRIMARY KEY (code, trade_date, time)
);

CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE IF NOT EXISTS review_notes (
  date TEXT PRIMARY KEY,
  content TEXT,
  updated_at TEXT
);
"""


def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA journal_mode=WAL")     # 读写并发：批量补数据时页面不卡
        conn.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
    return conn


def init_db():
    with connect() as c:
        c.executescript(SCHEMA)
        for col, typ in (("fund", "REAL DEFAULT 0"), ("amount", "REAL DEFAULT 0"),
                         ("is_leader", "INTEGER DEFAULT 0"), ("turnover", "REAL DEFAULT 0"),
                         ("price", "REAL DEFAULT 0")):
            try:
                c.execute("ALTER TABLE ladder ADD COLUMN %s %s" % (col, typ))
            except Exception:
                pass


def rows(sql, params=()):
    c = connect()
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    finally:
        c.close()


def one(sql, params=()):
    r = rows(sql, params)
    return r[0] if r else None


def run(sql, params=()):
    c = connect()
    try:
        cur = c.execute(sql, params)
        c.commit()
        return cur.lastrowid
    finally:
        c.close()


def executemany(sql, seq):
    c = connect()
    try:
        c.executemany(sql, seq)
        c.commit()
    finally:
        c.close()
