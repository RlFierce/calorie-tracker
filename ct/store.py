"""落库：只存原料，不存结论。

`grams` 一列只在**人明说了克数**时才写；档位折算出来的克数不写——
它是按 `portion.py` 的基准算的，基准一改就该重算，存下来就成了过期的"事实"。
同理，热量一列都不设，要看的时候现算。

这不是洁癖。一份三个月前的记录，如果当时存了"620 大卡"，以后没人说得清
那是按哪版折算表、哪版成分表算出来的；只存原料，任何时候都能重算出答案。
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "calorie.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meals(
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  eaten_at    TEXT NOT NULL,             -- YYYY-MM-DD 或 YYYY-MM-DD HH:MM
  meal        TEXT DEFAULT '',           -- 早餐/午餐/晚餐/加餐
  source      TEXT DEFAULT '',           -- photo / text / api
  photo       TEXT DEFAULT '',           -- 原图路径，不存图本身
  request_id  TEXT DEFAULT '',           -- 对应契约信封的 request_id
  oil_g       REAL,                      -- 整餐烹调油：**人改过才非空**，否则按各菜做法推
  created_at  TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS meal_items(
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  meal_id     INTEGER NOT NULL,
  dish        TEXT DEFAULT '',           -- 哪道菜（同菜共用一次烹调油）
  name        TEXT NOT NULL,             -- 食材名，人话
  food_code   TEXT DEFAULT '',           -- 成分表 foodCode，匹配不到就空
  portion     TEXT DEFAULT 'normal',
  cook        TEXT DEFAULT '',
  grams       REAL,                      -- 只有人明说时才填
  conf        REAL,
  note        TEXT DEFAULT '',
  FOREIGN KEY(meal_id) REFERENCES meals(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_meals_eaten ON meals(eaten_at);
"""


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    """库路径可按 `CT_DB` 覆盖：联调/自测时不该往真实记录里写。"""
    p = Path(path) if path else Path(os.getenv("CT_DB") or DB_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """幂等补列。`oil_g` 是后加的：油量是人给的输入项，不存下来重算就丢。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(meals)")}
    if "oil_g" not in cols:
        conn.execute("ALTER TABLE meals ADD COLUMN oil_g REAL")
        conn.commit()


def save_meal(
    items: list,
    *,
    eaten_at: str,
    meal: str = "",
    source: str = "",
    photo: str = "",
    request_id: str = "",
    oil_g: float | None = None,
    conn: sqlite3.Connection | None = None,
) -> int:
    """items 是 `ItemEstimate`；只写原料，不写热量与折算克数。

    `oil_g` 例外地要落库：它不是结论，是人给的输入项（硬约束第 19 条），
    不存下来下次重算就只能退回按做法猜。
    """
    own = conn is None
    conn = conn or connect()
    try:
        cur = conn.execute(
            "INSERT INTO meals(eaten_at, meal, source, photo, request_id, oil_g, created_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (eaten_at, meal, source, photo, request_id, oil_g,
             datetime.now().isoformat(timespec="seconds")),
        )
        meal_id = int(cur.lastrowid)
        for it in items:
            conn.execute(
                """INSERT INTO meal_items(meal_id, dish, name, food_code, portion, cook, grams, conf, note)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    meal_id,
                    getattr(it, "dish", "") or "",
                    it.name,
                    it.food.code if it.food else "",
                    it.portion,
                    it.cook,
                    it.grams if it.how == "user-grams" else None,
                    it.conf,
                    it.note,
                ),
            )
        conn.commit()
        return meal_id
    finally:
        if own:
            conn.close()


def load_meal(meal_id: int, conn: sqlite3.Connection | None = None) -> tuple[dict, list[dict]]:
    own = conn is None
    conn = conn or connect()
    try:
        head = conn.execute("SELECT * FROM meals WHERE id=?", (meal_id,)).fetchone()
        if not head:
            raise KeyError(f"没有第 {meal_id} 餐")
        items = conn.execute("SELECT * FROM meal_items WHERE meal_id=? ORDER BY id", (meal_id,)).fetchall()
        return dict(head), [dict(r) for r in items]
    finally:
        if own:
            conn.close()


def meals_on(day: str, conn: sqlite3.Connection | None = None) -> list[dict]:
    own = conn is None
    conn = conn or connect()
    try:
        rows = conn.execute(
            "SELECT * FROM meals WHERE substr(eaten_at,1,10)=? ORDER BY eaten_at, id", (day,)
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        if own:
            conn.close()
