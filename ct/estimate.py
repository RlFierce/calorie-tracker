"""一餐 → 热量。只做算术，不做判断。

分层守着手上的规矩（硬约束第 14 条存原料不存结论）：

    条目（原料）  →  匹配成分表  →  克数  →  热量
       ↑ 存这层              ↑ 可重算      ↑ 视图，不落库

所以本模块**不写库**。每次要看热量就现算一遍：折算表改了、成分表换版了，
历史数据自动跟着变。把热量存进库那一刻，它就跟当时的参数绑死，
以后谁也说不清「三月份那个 620 大卡」是按哪版折算法的。

**烹调油按「菜」算，不按「条目」算。** 西红柿炒蛋拆成西红柿 + 鸡蛋两条，
油只有一次。所以条目带 `dish`（属于哪道菜），同组只加一次油，挂在组内第一条上并写明。
不带 `dish` 时退回「一条目一菜」，并明说油可能算重了。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import portion
from .foods import Food, FoodTable


@dataclass
class ItemEstimate:
    name: str
    portion: str
    cook: str
    grams: float | None
    food: Food | None
    kcal_food: float | None
    kcal_oil: float
    how: str
    dish: str = ""
    conf: float | None = None
    note: str = ""

    @property
    def kcal(self) -> float | None:
        if self.kcal_food is None:
            return None
        return self.kcal_food + self.kcal_oil

    @property
    def matched(self) -> bool:
        return self.food is not None


@dataclass
class MealEstimate:
    items: list[ItemEstimate] = field(default_factory=list)
    unmatched: list[ItemEstimate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # 人在确认页改过的整餐油量（克）。有值时不再逐菜加油，油单独挂在这一层：
    # 油是整餐的输入项，硬摊到「粥」头上会让人以为那碗粥 377 大卡。
    oil_g_override: float | None = None

    @property
    def total_kcal(self) -> float:
        return round(sum(i.kcal or 0 for i in self.items)
                     + (self.oil_kcal_override or 0), 0)

    @property
    def total_food_kcal(self) -> float:
        return round(sum(i.kcal_food or 0 for i in self.items), 0)

    @property
    def oil_kcal_override(self) -> float | None:
        if self.oil_g_override is None:
            return None
        return round(self.oil_g_override * portion.OIL_KCAL_PER_GRAM, 1)

    @property
    def total_oil_kcal(self) -> float:
        return round(sum(i.kcal_oil for i in self.items)
                     + (self.oil_kcal_override or 0), 0)

    @property
    def matched_count(self) -> int:
        return len(self.items)


def estimate_item(item: dict, table: FoodTable) -> ItemEstimate:
    name = (item.get("name") or "").strip()
    portion_key = (item.get("portion") or "normal").strip()
    cook = (item.get("cook") or "").strip()
    grams_raw = item.get("grams")
    conf = item.get("conf")

    m = table.lookup(name)
    food = m.food

    grams: float | None
    if grams_raw not in (None, "", 0):
        grams = float(grams_raw)
        how = "user-grams"
    elif food is not None:
        grams = float(portion.grams_for(food, portion_key))
        how = m.how
    else:
        grams = None
        how = "none"

    kcal_food = None
    if food is not None and grams is not None and food.energy_kcal is not None:
        kcal_food = round(food.energy_kcal * grams / 100.0, 1)

    note_bits: list[str] = []
    if food is not None and food.imputed:
        note_bits.append("成分表此条无热量值，按油脂标准值补")
    elif food is not None and food.energy_kcal is None:
        note_bits.append("成分表此条无热量值")
    if m.note:
        note_bits.append(m.note)

    return ItemEstimate(
        name=name,
        portion=portion_key,
        cook=cook,
        grams=grams,
        food=food,
        kcal_food=kcal_food,
        kcal_oil=0.0,
        how=how,
        dish=(item.get("dish") or "").strip(),
        conf=float(conf) if isinstance(conf, (int, float)) else None,
        note="；".join(note_bits),
    )


def _apply_oil(items: list[ItemEstimate]) -> tuple[list[str], int]:
    """同 `dish` 只加一次油；无 `dish` 的各自算。返回 (警告, 分组数)。"""
    warnings: list[str] = []
    groups: dict[str, list[ItemEstimate]] = {}
    for idx, it in enumerate(items):
        key = it.dish or f"\x00{idx}"
        groups.setdefault(key, []).append(it)

    ungrouped = sum(1 for k in groups if k.startswith("\x00"))
    for key, group in groups.items():
        live = [e for e in group if e.grams]
        if not live:
            continue
        oil_g = max(portion.oil_grams(e.cook) for e in live)
        if oil_g <= 0:
            continue
        # 挂到组内热量最大的那条上，展示时容易对应到"这道菜"
        host = max(live, key=lambda e: e.kcal_food or 0)
        host.kcal_oil = round(oil_g * portion.OIL_KCAL_PER_GRAM, 1)
        cook = next((e.cook for e in live if portion.oil_grams(e.cook) == oil_g), "")
        host.note = (host.note + "；" if host.note else "") + f"含本菜烹调油约 {oil_g:.0f}g（{cook or '做法'}）"

    if ungrouped > 1:
        warnings.append(f"{ungrouped} 条没标属于哪道菜，油按每条各算一次，可能重了——同一道菜里的多条应共用一个 dish")
    return warnings, len(groups)


def _apply_total_oil(meal: MealEstimate, oil_g: float) -> None:
    """人在确认页改了整餐油量：不再按各菜做法推，直接用这个数。

    油是唯一的「输入项」而不是结论——做法判不稳（凉拌被说成炒），但油量本身
    是人在看照片时能凭常识给的。所以给人一个改油的口子，热量照旧不可改。

    油挂在餐这一层而不是摊到某条食材上：摊上去界面就会显示「粥 377 大卡」，
    而粥里一滴油都没有，那个数是整桌的。
    """
    meal.oil_g_override = float(oil_g)
    meal.warnings.append(
        f"烹调油按你确认的整餐 {oil_g:.0f}g 计，不按各菜做法推算")


def estimate(items: list[dict], table: FoodTable,
             oil_g: float | None = None) -> MealEstimate:
    out = MealEstimate()
    for it in items:
        if not (it.get("name") or "").strip():
            continue
        est = estimate_item(it, table)
        if est.matched and est.kcal_food is not None:
            out.items.append(est)
        else:
            out.unmatched.append(est)

    if oil_g is None:
        oil_warnings, _ = _apply_oil(out.items)
        out.warnings.extend(oil_warnings)
    else:
        _apply_total_oil(out, oil_g)

    if out.unmatched:
        names = "、".join(u.name for u in out.unmatched)
        out.warnings.append(f"{len(out.unmatched)} 条没算进去（{names}）：未匹配到成分表或该条无热量值，不猜")
    if out.total_oil_kcal > 0 and oil_g is None:
        out.warnings.append(f"总热量含烹调油估算 {out.total_oil_kcal:.0f} 大卡（按做法给固定假设，不是测量值）")
    low = [i for i in out.items if i.conf is not None and i.conf < 0.5]
    if low:
        out.warnings.append(f"{len(low)} 条识别置信度低于 0.5（{'、'.join(i.name for i in low)}），建议核对")
    return out


def format_meal(est: MealEstimate) -> str:
    lines: list[str] = []
    for i in est.items:
        g = f"{i.grams:.0f}g" if i.grams else "—"
        kcal = f"{i.kcal:.0f}" if i.kcal is not None else "—"
        food = i.food.name if i.food else "?"
        dish = f"[{i.dish}] " if i.dish else ""
        lines.append(f"  {dish}{i.name:<8} {g:>6}  {kcal:>5} 大卡   ← {food}（{i.how}）")
        if i.note:
            lines.append(f"      · {i.note}")
    if est.unmatched:
        lines.append("  未计入：")
        for i in est.unmatched:
            why = "未匹配" if i.food is None else "无热量值"
            lines.append(f"    {i.name}（{why}）{('：' + i.note) if i.note else ''}")
    lines.append(f"  合计 约 {est.total_kcal:.0f} 大卡（食材 {est.total_food_kcal:.0f} + 油 {est.total_oil_kcal:.0f}）")
    for w in est.warnings:
        lines.append(f"  ! {w}")
    return "\n".join(lines)
