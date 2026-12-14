#!/usr/bin/env python
"""真实链路：餐照 → 视觉模型 → 契约 inbox/1 → 卡路里估算。

与 simulate_meal.py 的区别：识别这一步是真的调模型，不再是人工填的条目。
需要 calorie-tracker/.env 里配好 LLM_API_KEY / LLM_BASE_URL。

用法：
    .venv/bin/python scripts/real_run.py                # 跑 data/photos 下所有图
    .venv/bin/python scripts/real_run.py 某张图.jpg
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
# 契约模块在网关仓库里，跨仓库只借用结构与校验，不复制一份规则
sys.path.insert(0, str(Path.home() / "WorkBuddy/2026-12-08-16-48-16/family-hub"))

from app.inbox import contract  # noqa: E402

from ct import estimate, vision  # noqa: E402
from ct.foods import table  # noqa: E402

PHOTO_DIR = HERE.parent / "data" / "photos"


def to_payload(rec: dict) -> dict:
    """模型输出 → 契约 items。模型给不出 dish 时才退回食材名当菜名。"""
    items = []
    for it in rec.get("items", []):
        items.append(
            {
                "dish": it.get("dish") or it.get("name") or "",
                "name": it.get("name") or "",
                "portion": it.get("portion") or "normal",
                "cook": it.get("cook") or "",
                "conf": it.get("conf"),
            }
        )
    return {"items": items}


def run(path: Path, t) -> dict:
    print(f"\n{'='*66}\n{path.name}")
    rec = vision.recognize(path)
    print(f"识别：{len(rec['items'])} 条，model={rec.get('model')}，meal={rec.get('meal') or '未判断'}，readable={rec.get('readable')}")
    for it in rec["items"]:
        note = f"  ｜{it['note']}" if it.get("note") else ""
        print(f"   {it['dish'] or '(无菜名)':12} {it['name']:10} {it['portion']:6} {it['cook'] or '-':4} conf={it['conf']}{note}")

    if not rec.get("readable") or not rec["items"]:
        print("   → 不可读，按契约应转人工，不猜")
        return {"file": path.name, "readable": False}

    payload = to_payload(rec)
    try:
        env = contract.build_event("meal", payload, source="image", fields_from={"items": "model"})
    except contract.ContractError as exc:
        print(f"   ✗ 契约拒绝：{exc.field} — {exc}")
        return {"file": path.name, "contract_error": str(exc)}

    items = env["payload"]["items"]
    flags = contract.review_flags(env)
    if flags:
        print(f"   契约告警 {len(flags)} 条：")
        for f in flags:
            print(f"     · {f}")

    est = estimate.estimate(items, t)
    print(estimate.format_meal(est))
    for it in est.unmatched:
        cands = [f.name for f in t.suggest(it.name, 5)]
        if cands:
            print(f"   ↳ 「{it.name}」要人来选：{('、'.join(cands))}")
    rows = [
        {"dish": i.dish, "name": i.name, "portion": i.portion, "cook": i.cook,
         "food": i.food.name if i.food else None, "grams": i.grams,
         "kcal_food": i.kcal_food, "kcal_oil": i.kcal_oil, "how": i.how, "note": i.note}
        for i in est.items
    ]
    return {"file": path.name, "items": rows, "flags": flags,
            "est_kcal": est.total_kcal, "matched": est.matched_count,
            "unmatched": [i.name for i in est.unmatched]}


def main(argv: list[str]) -> int:
    t = table()
    if argv:
        paths = [Path(a).expanduser() for a in argv]
    else:
        paths = sorted(PHOTO_DIR.glob("*.jpg")) + sorted(PHOTO_DIR.glob("*.jpeg"))
    if not paths:
        print(f"没有找到照片。把图放到 {PHOTO_DIR}/ 再跑。")
        return 2

    results = [run(p, t) for p in paths if p.exists()]
    total = sum(r.get("est_kcal") or 0 for r in results)
    print(f"\n{'='*66}\n汇总：{len(results)} 张，合计 {total:.0f} 大卡（整桌口径，不是人均）")
    out = HERE.parent / "data" / "real_run_last.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print(f"明细已写 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
