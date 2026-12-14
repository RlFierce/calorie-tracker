"""食物主数据：中国食物成分表第 6 版（1677 条）。

这份数据卡路里登记与物资管理**共用**——两边都只读，不写回，也不通过它互相调用。
改口径时只改这一处，另一方不该跟着改代码。

三条必须守住的：

- **匹配的可靠键是 `foodCode`，不是名字。** 「栗子［板栗］」有 5 条、「奶油」2 条、
  「香蕉」3 条。按名字必然撞车，所以撞车时给一个**默认值 + 明示**，不静默挑一个。
- **别名从名字里自动提取，不手写。** 成分表本身就用「正名［别名，别名］」这种写法，
  「小白菜［青菜］」「圆白菜，卷心菜」。手写别名表迟早和这份数据打架。
- **同名多解时按加工程度排序。** 「番茄」有两个：鲜番茄和番茄罐头；「菠菜」有鲜的和脱水的。
  默认取鲜的，但不隐藏另一个——结果里会写「另有 N 条同名」。
"""

from __future__ import annotations

import csv
import difflib
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_CSV = DATA_DIR / "food_composition_full.csv"
ALIAS_FILE = DATA_DIR / "alias.txt"

# 括号里的内容当别名，但有些只是版本说明，不是叫法
_NOT_ALIAS = {"代表值", "均值", "平均"}
_BRACKET = re.compile(r"[（(［\[【]([^）)］\]】]*)[）)］\]】]")
_SPLIT = re.compile(r"[，,、;；]")

# 排序用：加工程度越高越不像「这道菜里那份原料」
_PROCESSED = ("罐头", "脱水", "干", "酱", "腌", "卤", "炸", "烤", "熏", "蜜", "汁", "粉", "淀粉", "糕", "饼", "糖", "提取")
_FRESH = ("鲜", "生")

# 成分表这一版 19 条植物油 / 7 条动物油脂的 energyKCal 整列为空。
# 油的热量是全表最确定的数（纯脂肪 9 kcal/g），空着会让所有炒菜算不出来，
# 而炒菜的油恰恰是热量大头。所以按标准值补，并标记 imputed，结果里必须说出来。
_OIL_FALLBACK = {"植物油": 899.0, "动物油脂类": 897.0}

# 高频词里算法会挑错的那几个。只放「同名多条、且排序规则选不对」的，
# 不放全部别名——别名该由 split_name 自动提，这张表是补丁，不是主数据。
# 模型给本体加的名词后缀（榴莲肉 / 香肠片 / 土豆块），剥掉再精确查一次
_SUFFIX_NOUNS = ("肉", "片", "块", "丝", "丁", "末", "段", "条", "粒", "仁", "碎")

PINNED = {
    "西红柿": "番茄［西红柿］",          # 否则会被「奶柿子［西红柿］」抢走
    "番茄": "番茄［西红柿］",            # 否则会选「番茄（整个，罐头）」
    "香蕉": "香蕉［甘蕉］",              # 否则会选「香蕉（红皮）」
    "牛奶": "鲜牛奶（代表值，全脂）",     # 否则跨 76 条「牛奶粉 / 牛奶巧克力」里乱撞
}


@dataclass(frozen=True)
class Food:
    code: str
    name: str  # 原始全名，含括号
    core: str  # 去掉括号的主名
    aliases: tuple[str, ...]
    category: str  # 一级，如「蔬菜类及其制品」
    subcategory: str  # 二级，如「嫩茎叶花菜类」
    english: str
    edible: float | None  # 可食部 %
    energy_kcal: float | None  # 每 100g 可食部
    protein: float | None
    fat: float | None
    cho: float | None
    fiber: float | None
    imputed: bool = False  # 能量值是补的，不是成分表原值

    @property
    def label(self) -> str:
        return self.subcategory or self.category


def _num(raw: str | None) -> float | None:
    """成分表用「—」表示未测，不是 0。混为一谈会把「未知」算成「没有」。"""
    if raw is None:
        return None
    s = raw.strip().replace("Tr", "0").replace("tr", "0")
    if not s or s in {"—", "－", "-", "…", "..."}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def split_name(raw: str) -> tuple[str, tuple[str, ...]]:
    """「小白菜［青菜］」→ ("小白菜", ("青菜",))；「圆白菜，卷心菜」→ ("圆白菜", ("卷心菜",))"""
    aliases: list[str] = []
    for m in _BRACKET.finditer(raw):
        for a in _SPLIT.split(m.group(1)):
            a = a.strip()
            if a and a not in _NOT_ALIAS:
                aliases.append(a)
    core = _BRACKET.sub("", raw).strip()
    if core and _SPLIT.search(core):
        parts = [p.strip() for p in _SPLIT.split(core) if p.strip()]
        if parts:
            core, extra = parts[0], parts[1:]
            aliases.extend(extra)
    seen: list[str] = []
    for a in aliases:
        if a and a != core and a not in seen:
            seen.append(a)
    return core or raw.strip(), tuple(seen)


# —— 一级分类 → 补货品类（物资管理用；冷冻是储存维度，成分表里没有） ——
CATEGORY_TO_PURCHASE = {
    "蔬菜类及其制品": "其他鲜蔬",
    "菌藻类": "其他鲜蔬",
    "水果类及其制品": "水果",
    "畜肉类及其制品": "肉禽",
    "禽肉类及其制品": "肉禽",
    "鱼虾蟹贝类": "水产",
    "蛋类及其制品": "蛋奶豆",
    "乳类及其制品": "蛋奶豆",
    "干豆类及其制品": "蛋奶豆",
    "谷类及其制品": "主食粮油",
    "薯类淀粉及其制品": "主食粮油",
    "坚果种子类": "干货调味",
    "植物油": "干货调味",
    "动物油脂类": "干货调味",
    "其他类": "干货调味",
}

# 绿叶菜要自己一类：不吃绿叶菜与"蔬菜整体够不够"是两件事，
# 「天天土豆」不该把「从不吃绿叶菜」平均掉。
_LEAFY_SUBCATS = {"嫩茎叶花菜类", "野生蔬菜类"}
_LEAFY_NAMES = {
    "菠菜", "油菜", "小白菜", "大白菜", "娃娃菜", "生菜", "油麦菜", "芹菜", "韭菜",
    "香菜", "茼蒿", "苋菜", "空心菜", "芥蓝", "菜心", "西兰花", "芥菜",
}


def purchase_category(food: Food) -> str:
    """落到 9 个补货品类之一。冷冻类在这里永远出不来，那是入库时的存储标记。

    注意这里判的是**买菜时它在哪个区**，不是营养学归类。土豆、红薯在成分表里归
    「薯类淀粉及其制品」，营养上算主食替代；但你去菜市场是跟青菜一起买的，
    所以补货品类给「其他鲜蔬」。淀粉、粉条那种才是主食粮油。
    """
    if food.category == "蔬菜类及其制品":
        if food.subcategory in _LEAFY_SUBCATS or food.core in _LEAFY_NAMES:
            return "绿叶菜"
        return "其他鲜蔬"
    if food.category == "薯类淀粉及其制品":
        return "其他鲜蔬" if food.subcategory == "薯类" else "主食粮油"
    return CATEGORY_TO_PURCHASE.get(food.category, "干货调味")


def _rank(food: Food) -> int:
    s = 0
    if "代表值" in food.name:
        s += 100
    for w in _FRESH:
        if w in food.name:
            s += 10
    for w in _PROCESSED:
        if w in food.name:
            s -= 30
    return s


@dataclass
class Match:
    food: Food | None
    candidates: list[Food] = field(default_factory=list)
    how: str = "none"  # exact / alias / representative / ranked / substring / fuzzy / none
    query: str = ""
    note: str = ""

    @property
    def ambiguous(self) -> bool:
        return len(self.candidates) > 1

    @property
    def confident(self) -> bool:
        return self.how in ("exact", "alias", "representative", "pinned")


class FoodTable:
    def __init__(self, foods: list[Food], alias: dict[str, str] | None = None):
        self.foods = foods
        self.by_code: dict[str, Food] = {f.code: f for f in foods}
        self._by_name: dict[str, list[Food]] = {}
        for f in foods:
            for key in (f.name, f.core, *f.aliases):
                self._by_name.setdefault(key.strip(), []).append(f)
        self._keys = list(self._by_name)
        self.alias = alias or {}

    def __len__(self) -> int:
        return len(self.foods)

    @classmethod
    def load(cls, path: str | Path | None = None) -> "FoodTable":
        p = Path(path) if path else DEFAULT_CSV
        with open(p, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        foods: list[Food] = []
        for r in rows:
            raw_name = (r.get("foodName") or "").strip()
            if not raw_name:
                continue
            core, aliases = split_name(raw_name)
            cat_full = (r.get("category") or "").strip()
            cat, _, sub = cat_full.partition("-")
            energy = _num(r.get("energyKCal"))
            imputed = False
            if energy is None and cat in _OIL_FALLBACK:
                energy = _OIL_FALLBACK[cat]
                imputed = True
            foods.append(
                Food(
                    code=(r.get("foodCode") or "").strip(),
                    name=raw_name,
                    core=core,
                    aliases=aliases,
                    category=cat,
                    subcategory=sub or cat,
                    english=(r.get("englishName") or "").strip(),
                    edible=_num(r.get("edible")),
                    energy_kcal=energy,
                    protein=_num(r.get("protein")),
                    fat=_num(r.get("fat")),
                    cho=_num(r.get("CHO")),
                    fiber=_num(r.get("dietaryFiber")),
                    imputed=imputed,
                )
            )
        return cls(foods, alias=_load_alias())

    # —— 内部：从命中列表里挑一个默认值 ——
    def _pick(self, hits: list[Food], query: str, how: str) -> Match:
        uniq = list({f.code: f for f in hits}.values())
        if len(uniq) == 1:
            return Match(uniq[0], uniq, how, query)
        ranked = sorted(uniq, key=lambda f: (-_rank(f), f.code))
        best = ranked[0]
        note = f"同名 {len(uniq)} 条，用的是「{best.name}」"
        others = [f for f in ranked[1:] if f.energy_kcal and best.energy_kcal]
        if others and any(abs(f.energy_kcal - best.energy_kcal) / best.energy_kcal > 0.2 for f in others):
            note += "；其他同名条目能量差超过 20%，值得核对"
        return Match(best, ranked, "ranked" if how == "exact" else how, query, note)

    def lookup(self, query: str) -> Match:
        """按名字找。撞车时给默认值 + 明示，不静默挑。"""
        q = (query or "").strip()
        if not q:
            return Match(None, [], "none", q)

        # 0. 高频词的歧义消解表
        pinned_name = PINNED.get(q)
        if pinned_name:
            for f in self._by_name.get(pinned_name, []):
                return Match(f, [f], "pinned", q)

        # 0.5 口语别名表：模型说「大米」「白米饭」，成分表里是「米饭（蒸）」
        target = self.alias.get(q)
        if target:
            hits = [f for k in (target, split_name(target)[0]) for f in self._by_name.get(k, [])]
            hits = list({f.code: f for f in hits}.values())
            if hits:
                m = self._pick(hits, q, "alias")
                m.note = (m.note + "；" if m.note else "") + f"口语名按「{m.food.name}」理解"
                return m

        # 1. 原样 / 去空格
        for key in (q, q.replace(" ", "")):
            if key in self._by_name:
                hits = self._by_name[key]
                rep = [f for f in hits if "代表值" in f.name]
                how = "representative" if len({f.code for f in hits}) > 1 and len(rep) == 1 else (
                    "exact" if all(key in (f.name, f.core) for f in hits) else "alias")
                # 唯一命中、但那条是「脱水 / 罐头 / 粉」这类加工品时不能直接采信：
                # 说「白菜」指的是鲜白菜（20 kcal），成分表里叫「白菜（脱水）」的却是 305 kcal。
                # 差 15 倍，一路错到底。这种情况继续往下走，找更接近原型的条目。
                only = list({f.code: f for f in hits}.values())
                if how == "exact" and len(only) == 1 and _rank(only[0]) < 0:
                    break
                if how == "representative":
                    return Match(rep[0], hits, how, q)
                return self._pick(hits, q, how)

        # 2. 查询串本身可能带括号：「米饭（蒸）」→ 核心「米饭」
        core_q, alias_q = split_name(q)
        if core_q and core_q != q and core_q in self._by_name:
            return self._pick(self._by_name[core_q], q, "alias")

        # 2.5 后缀剥离：模型爱给本体加名词后缀（「榴莲肉」「香肠片」「土豆块」）。
        #     只剥固定几个后缀、剥完必须精确命中——不能「包含即匹配」，
        #     否则「玉米饼」会落到「玉米（鲜）」，那是两样东西。
        if len(q) >= 3:
            for suf in _SUFFIX_NOUNS:
                if q.endswith(suf) and len(q) > len(suf) + 1:
                    hits = self._by_name.get(q[: -len(suf)], [])
                    fresh = [f for f in hits if _rank(f) >= 0]
                    if fresh:
                        m = self._pick(fresh, q, "suffix")
                        m.note = (m.note + "；" if m.note else "") + f"按「{m.food.name}」理解，请核对"
                        return m

        # 3. 子串：「牛奶」→「鲜牛奶」、「鸡胸」→「鸡胸脯肉」。
        #    只在**最短的那批键**里挑——否则「牛奶」会跨 76 条「牛奶粉 / 牛奶巧克力」乱撞。
        subs = [k for k in self._keys if len(q) >= 2 and q in k]
        if subs:
            shortest = min(len(k) for k in subs)
            keep = [k for k in subs if len(k) <= shortest + 1]
            hits = [f for k in keep for f in self._by_name[k]]
            m = self._pick(hits, q, "substring")
            m.note = (m.note + "；" if m.note else "") + "按名字包含关系匹配，请核对"
            return m

        # 4. 相似度兜底：只认 ≥0.75，「鸡胸肉」→「鸡胸脯肉」
        close = difflib.get_close_matches(core_q or q, self._keys, n=5, cutoff=0.82)
        if close:
            hits = [f for k in close for f in self._by_name[k]]
            m = self._pick(hits, q, "fuzzy")
            m.note = f"名字不完全一致，按最接近的「{m.food.name if m.food else ''}」匹配，请核对"
            return m

        return Match(None, [], "none", q)

    def suggest(self, query: str, limit: int = 8) -> list[Food]:
        """给确认页用：查不到时按子串给候选，由人来点。"""
        q = (query or "").strip()
        if not q:
            return []
        hits = [f for f in self.foods if q in f.name]
        if not hits:
            # 反向：「螃蟹」要能列出「河蟹/海蟹」，「榴莲肉」要能列出「榴莲」
            hits = [f for f in self.foods if len(f.core) >= 2 and f.core in q]
        if len(q) <= 1:
            # 单字泛称（「鱼」）：只给人可能真要的——去掉干货、罐头、酱腌，
            # 短名字优先，否则第一条会是「鱼肚（干）」
            hits = [f for f in hits if not any(w in f.name for w in ("干", "罐头", "酱", "腌", "籽", "鳞"))]
            hits.sort(key=lambda f: (len(f.core), f.code))
        return hits[:limit]


@lru_cache(maxsize=1)
def table(path: str | None = None) -> FoodTable:
    return FoodTable.load(path)


def _load_alias(path: str | Path | None = None) -> dict[str, str]:
    """`data/alias.txt`：每行「口语名,成分表名」，# 开头是注释。

    这份表指向**能吃的状态**（大米→米饭）。物资管理那边另有一份指向
    买回来的原料（大米→稻米）——两件事实不同，不共用一张表。
    """
    p = Path(path) if path else ALIAS_FILE
    if not p.exists():
        return {}
    out: dict[str, str] = {}
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or "," not in line:
            continue
        k, _, v = line.partition(",")
        if k.strip() and v.strip():
            out[k.strip()] = v.strip()
    return out
