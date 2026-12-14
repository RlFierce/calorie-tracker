"""给界面用的 JSON 通道：餐照识别、试算热量、确认落库、按日回看。

为什么要这一层：`estimate.py` 返回的是 dataclass，界面要的是能塞进 JSON 的东西；
而「确认」这个动作必须做到**同一份条目算两次得同一个数**——所以试算与落库
共用这里同一个 `estimate_payload`，界面显示多少，落库就按同一套参数算多少。

三条不许：
- 不许把热量写进库（只有 `save_payload` 写原料，热量每次现算）；
- 不许在这里补克数、补条目（缺就是缺，由 `portion.py` 与人之口决定）；
- 不许静默改油量（`oil_g` 为 None 就是"没改过"，按各菜做法推）。
"""

from __future__ import annotations

from . import estimate as est_mod
from . import store, vision
from .foods import table as food_table


def item_dict(it: est_mod.ItemEstimate) -> dict:
    return {
        "name": it.name,
        "dish": it.dish,
        "portion": it.portion,
        "cook": it.cook,
        "grams": it.grams,
        "grams_source": "user" if it.how == "user-grams" else "table",
        "food": it.food.name if it.food else None,
        "food_code": it.food.code if it.food else None,
        "kcal_food": it.kcal_food,
        "kcal_oil": it.kcal_oil,
        "kcal": it.kcal,
        "matched": it.matched,
        "conf": it.conf,
        "note": it.note,
    }


def estimate_payload(items: list[dict], oil_g: float | None = None,
                     *, table=None) -> dict:
    table = table or food_table()
    meal = est_mod.estimate(items, table, oil_g=oil_g)
    return {
        "ok": True,
        "oil_g": oil_g,
        "total_kcal": meal.total_kcal,
        "food_kcal": meal.total_food_kcal,
        "oil_kcal": meal.total_oil_kcal,
        "items": [item_dict(i) for i in meal.items],
        "unmatched": [item_dict(i) for i in meal.unmatched],
        "warnings": list(meal.warnings),
    }


def save_payload(items: list[dict], *, eaten_at: str, meal: str = "",
                 source: str = "", photo: str = "", request_id: str = "",
                 oil_g: float | None = None, table=None,
                 conn=None) -> dict:
    """落库只写原料；回给界面的是同一套参数算出来的热量，供对账。"""
    table = table or food_table()
    est = est_mod.estimate(items, table, oil_g=oil_g)
    meal_id = store.save_meal(
        est.items, eaten_at=eaten_at, meal=meal, source=source, photo=photo,
        request_id=request_id, oil_g=oil_g, conn=conn,
    )
    return {
        "ok": True,
        "meal_id": meal_id,
        "total_kcal": est.total_kcal,
        "oil_g": oil_g,
        "oil_kcal": est.total_oil_kcal,
        "unmatched": [u.name for u in est.unmatched],
    }


def recognize_payload(path: str) -> dict:
    rec = vision.recognize(path)
    return {
        "ok": bool(rec.get("readable") and rec.get("items")),
        "readable": bool(rec.get("readable")),
        "meal": rec.get("meal") or "",
        "model": rec.get("model") or "",
        "items": rec.get("items") or [],
    }


def day_payload(day: str, *, table=None, conn=None) -> dict:
    """按日回看：库里只有原料，热量现算——这正是"只存原料"能站住的地方。"""
    table = table or food_table()
    own = conn is None
    conn = conn or store.connect()
    try:
        out = []
        for head in store.meals_on(day, conn=conn):
            _, rows = store.load_meal(head["id"], conn=conn)
            est = est_mod.estimate(rows, table, oil_g=head.get("oil_g"))
            out.append({
                "meal_id": head["id"],
                "eaten_at": head["eaten_at"],
                "meal": head["meal"],
                "source": head["source"],
                "oil_g": head.get("oil_g"),
                "total_kcal": est.total_kcal,
                "items": [{"name": i.name, "portion": i.portion,
                           "cook": i.cook, "kcal": i.kcal}
                          for i in est.items],
            })
        return {"ok": True, "day": day, "meals": out,
                "total_kcal": round(sum(m["total_kcal"] for m in out), 0)}
    finally:
        if own:
            conn.close()
