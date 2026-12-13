"""命令行入口。三条路都能走到同一套查表与折算：

    python -m ct.cli photo 午餐.jpg            照片 → 条目 → 热量（不落库）
    python -m ct.cli photo 午餐.jpg --save     同上并落库
    python -m ct.cli meal --entries '[{"name":"米饭","portion":"normal","cook":"蒸"}]'
    python -m ct.cli match 牛奶                单查一个食材，看匹配到哪条

`photo` 需要模型密钥（LLM_API_KEY / LLM_BASE_URL）。没配就只能用 `meal` 手工喂条目。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from . import estimate as est_mod
from . import foods, store, vision


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def cmd_photo(args) -> int:
    try:
        rec = vision.recognize(args.photo)
    except vision.VisionError as e:
        print(f"识别失败：{e}", file=sys.stderr)
        return 2

    if not rec["readable"] or not rec["items"]:
        print("照片看不清或没认出食物。", file=sys.stderr)
        return 1

    print(f"识别：{len(rec['items'])} 条条目（模型 {rec['model']}）")
    table = foods.table()
    meal = est_mod.estimate(rec["items"], table)
    print(est_mod.format_meal(meal))

    if args.save:
        mid = store.save_meal(
            meal.items,
            eaten_at=args.date or _today(),
            meal=rec["meal"] or args.meal or "",
            source="photo",
            photo=str(args.photo),
        )
        print(f"已落库：第 {mid} 餐")
    return 0


def cmd_meal(args) -> int:
    try:
        items = json.loads(args.entries)
    except json.JSONDecodeError as e:
        print(f"entries 不是合法 JSON：{e}", file=sys.stderr)
        return 2
    if isinstance(items, dict):
        items = [items]
    table = foods.table()
    meal = est_mod.estimate(items, table)
    print(est_mod.format_meal(meal))
    if args.save:
        mid = store.save_meal(meal.items, eaten_at=args.date or _today(), meal=args.meal or "", source="text")
        print(f"已落库：第 {mid} 餐")
    return 0


def cmd_match(args) -> int:
    table = foods.table()
    m = table.lookup(args.name)
    if not m.food:
        print(f"未匹配：{args.name}")
        cands = table.suggest(args.name, 5)
        if cands:
            print("候选：" + "、".join(f.name for f in cands))
        return 1
    f = m.food
    print(f"{args.name} → {f.name}")
    print(f"  foodCode {f.code} | {f.category}-{f.subcategory} | 补货品类 {foods.purchase_category(f)}")
    print(f"  能量 {f.energy_kcal} kcal/100g | 蛋白 {f.protein} 脂肪 {f.fat} 碳水 {f.cho}{'（能量为补值）' if f.imputed else ''}")
    print(f"  匹配方式 {m.how} | 候选 {len(m.candidates)} 条")
    if m.note:
        print(f"  · {m.note}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ct", description="卡路里登记 · 最小版")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("photo", help="照片识别并估算")
    sp.add_argument("photo")
    sp.add_argument("--save", action="store_true")
    sp.add_argument("--date")
    sp.add_argument("--meal")
    sp.set_defaults(func=cmd_photo)

    sm = sub.add_parser("meal", help="直接给条目估算")
    sm.add_argument("--entries", required=True)
    sm.add_argument("--save", action="store_true")
    sm.add_argument("--date")
    sm.add_argument("--meal")
    sm.set_defaults(func=cmd_meal)

    sc = sub.add_parser("match", help="单查食材")
    sc.add_argument("name")
    sc.set_defaults(func=cmd_match)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
