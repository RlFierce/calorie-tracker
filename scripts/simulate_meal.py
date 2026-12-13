"""模拟：从「录入与解析」的契约事件开始，走到卡路里登记的结果。

本机没有模型密钥，所以**识别这一步的数据是人工按视觉 prompt 的规则填的**
（`PHOTOS` 里那几段），标了 `vision="manual"`。
从 `contract.build_event()` 往后全部是真代码：契约校验、字段来源、路由判断、
成分表匹配、份量折算、烹调油分摊、热量计算。

跑法：
    cd ~/Developer/calorie-tracker
    .venv/bin/python scripts/simulate_meal.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, "/Users/renlei/WorkBuddy/2026-12-08-16-48-16/family-hub")

from app.inbox import contract  # noqa: E402

from ct import estimate as est_mod  # noqa: E402
from ct import foods  # noqa: E402

DAY = "2026-12-13"

# —— 以下是我按 vision.py 的 prompt 规则看 4 张照片产出的条目 ——
# 结构与真模型输出完全一致：dish / name / portion / cook / conf / note。
# 全程不给克数、不给热量，这是 prompt 明令禁止的。
PHOTOS = [
    {
        "id": "图1 餐桌·蟹+粥+凉拌白菜+花卷",
        "file": "5d59bac8ad5ee75731a9fa4f4ec801d3.jpg",
        "vision": "manual",
        "meal": "晚餐",
        "dishes": [
            {"dish": "蒸蟹", "items": [
                {"name": "大闸蟹", "portion": "normal", "cook": "蒸", "conf": 0.95,
                 "note": "一只，绑绳；可食部约一半"}]},
            {"dish": "小米粥", "items": [
                {"name": "小米粥", "portion": "more", "cook": "煮", "conf": 0.55,
                 "note": "稀粥，一大碗，米粒少；看不清是小米还是杂粮"}]},
            {"dish": "凉拌白菜", "items": [
                {"name": "大白菜", "portion": "more", "cook": "凉拌", "conf": 0.85,
                 "note": "白菜帮切条，上面有蒜末和酱料"}]},
            {"dish": "花卷", "items": [
                {"name": "花卷", "portion": "normal", "cook": "蒸", "conf": 0.8,
                 "note": "藤筐里 2—3 个"}]},
        ],
    },
    {
        "id": "图2 餐垫·清蒸鱼+豆芽+青豆炒蛋+玉米汤+紫米饭",
        "file": "67d09b5f8594ca705e88fc5158bdd80b.jpg",
        "vision": "manual",
        "meal": "午餐",
        "dishes": [
            {"dish": "清蒸鱼", "items": [
                {"name": "鲈鱼", "portion": "normal", "cook": "蒸", "conf": 0.7,
                 "note": "白色鱼段带皮，酱油姜丝；看不出鱼种，鳗鱼也有可能"}]},
            {"dish": "炒豆芽", "items": [
                {"name": "绿豆芽", "portion": "more", "cook": "炒", "conf": 0.95, "note": ""}]},
            {"dish": "青豆炒蛋", "items": [
                {"name": "毛豆", "portion": "normal", "cook": "炒", "conf": 0.9, "note": ""},
                {"name": "鸡蛋", "portion": "normal", "cook": "炒", "conf": 0.95, "note": ""}]},
            {"dish": "玉米排骨汤", "items": [
                {"name": "玉米", "portion": "normal", "cook": "煮", "conf": 0.9, "note": "一段"}]},
            {"dish": "杂粮饭", "items": [
                {"name": "黑米", "portion": "normal", "cook": "蒸", "conf": 0.5,
                 "note": "紫褐色，像黑米或紫米混白米；分不清具体配比"}]},
        ],
    },
    {
        "id": "图3 盒装榴莲肉",
        "file": "d422a5e8c7f4e6311e841b8da700eb16.jpg",
        "vision": "manual",
        "meal": "加餐",
        "dishes": [
            {"dish": "榴莲", "items": [
                {"name": "榴莲", "portion": "more", "cook": "生", "conf": 0.95,
                 "note": "整盒约 3—4 块果肉，包装写着干尧榴莲"}]},
        ],
    },
    {
        "id": "图4 铁锅炖（排骨血肠宽粉豆角土豆+贴饼子）",
        "file": "cdbf279459d0790e0c95592a9eba82cc.jpg",
        "vision": "manual",
        "meal": "晚餐",
        "dishes": [
            {"dish": "铁锅炖", "items": [
                {"name": "猪肉", "portion": "more", "cook": "炖", "conf": 0.8, "note": "肉块，看不出部位"},
                {"name": "血肠", "portion": "normal", "cook": "炖", "conf": 0.75, "note": "黑褐色圆片"},
                {"name": "粉条", "portion": "normal", "cook": "炖", "conf": 0.85, "note": "宽粉，泡发后"},
                {"name": "土豆", "portion": "normal", "cook": "炖", "conf": 0.85, "note": ""},
                {"name": "豆角", "portion": "normal", "cook": "炖", "conf": 0.7, "note": "青色豆荚"}],
            },
            {"dish": "贴饼子", "items": [
                {"name": "玉米饼", "portion": "normal", "cook": "烤", "conf": 0.7,
                 "note": "玉米面贴锅，黄色"}]},
        ],
    },
]


def run_one(p: dict, table) -> dict:
    # dish 是 dishes 层的信息，要塞进每个条目——否则同菜多条会各算一次油
    items_in = [dict(it, dish=d["dish"]) for d in p["dishes"] for it in d["items"]]

    # ① 契约层：结构校验 + 归一。结构错这里就抛 ContractError，不进后面。
    envelope = contract.build_event(
        "meal",
        {"items": items_in},
        source="image",
        occurred_at=DAY,
        fields_from={"items": "model"},
        confidence=None,
        raw_ref=p["file"],
    )
    flags = contract.review_flags(envelope)

    # ② 路由层：meal 无条件给卡路里登记；物资热度是条件触发，本脚本不涉及
    targets = ["卡路里登记"]

    # ③ 卡路里登记：匹配 + 折算 + 计算
    est = est_mod.estimate(envelope["payload"]["items"], table)

    return {"photo": p, "envelope": envelope, "flags": flags, "targets": targets, "est": est}


def main() -> int:
    table = foods.table()
    results = [run_one(p, table) for p in PHOTOS]

    for r in results:
        p, env, est = r["photo"], r["envelope"], r["est"]
        print("=" * 78)
        print(f"{p['id']}　（识别：人工模拟，非模型）")
        print(f"  契约 {env['contract']} | kind={env['kind']} | source={env['source']} | "
              f"occurred_at={env['occurred_at']} | needs_confirm={env['needs_confirm']}")
        print(f"  字段来源：{json.dumps(env['fields_from'], ensure_ascii=False)}")
        print(f"  分发目标：{'、'.join(r['targets'])}")
        if r["flags"]:
            for f in r["flags"]:
                print(f"  ⚠ {f}")
        print(est_mod.format_meal(est))
        print()

    print("=" * 78)
    total = sum(r["est"].total_kcal for r in results)
    matched = sum(r["est"].matched_count for r in results)
    unmatched = sum(len(r["est"].unmatched) for r in results)
    print(f"四张合计 ≈ {total:.0f} 大卡；条目 {matched} 条算进去、{unmatched} 条没算进去")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
