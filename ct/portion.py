"""份量与做法：把「一碗 / 一个 / 一份」和「炒 / 炸」折算成可算的克数。

四条口径：

- **不猜克数，只认档位。** 人给 `less/normal/more` 三档，折算成本文件里的基准量。
  基准量是**估算基准**，不是事实；人明说了克数就用人给的，别拿基准覆盖。
- **生重 ≠ 熟重。** 成分表里「黑米 341 kcal」「粉条 338 kcal」都是**生/干重**。
  一碗紫米饭约 150g 熟饭，只要 50g 生米；直接拿 150g 生米去乘，热量高三倍。
  所以这类条目要先乘一个干→熟的折算系数。
- **一份不是一盘。** 花卷按「个」、粥按「碗」、蟹按「只」，都用一级分类的 150g 去套会错得离谱。
  高频主食与单件食物单独给基准。
- **烹调油单独算，并单独列出来。** 一盘炒青菜本身约 18 kcal，油却可能带来 70—130 kcal。
  不把油算进去，热量会低到没有参考价值；把油偷偷算进去，人就不知道这个数是哪来的。
"""

from __future__ import annotations

# 一份（normal）的基准克数，按一级分类——兜底用
BASE_GRAMS = {
    "谷类及其制品": 150,
    "薯类淀粉及其制品": 150,
    "畜肉类及其制品": 100,
    "禽肉类及其制品": 100,
    "鱼虾蟹贝类": 100,
    "蛋类及其制品": 50,       # 一个蛋
    "乳类及其制品": 250,      # 一杯
    "干豆类及其制品": 50,
    "蔬菜类及其制品": 120,    # 一盘
    "菌藻类": 100,
    "水果类及其制品": 150,    # 一个中等大小
    "坚果种子类": 25,         # 一小把
    "植物油": 10,             # 一勺
    "动物油脂类": 10,
    "其他类": 100,
}

# 按食物名（core 里的关键词）给基准，优先于分类。长的键先匹配。
BASE_GRAMS_BY_NAME = {
    # 主食按个 / 碗，不按「一盘」
    "馒头": 100,
    "花卷": 80,
    "包子": 100,
    "饺子": 200,
    "馄饨": 200,
    "烧饼": 80,
    "烙饼": 100,
    "油条": 60,
    "面包": 60,
    "粥": 350,        # 一大碗稀粥
    "米饭": 150,
    "面条": 200,      # 一碗熟面
    "米线": 200,
    "粉": 200,        # 粉条 / 米粉，泡发后
    # 单件食物
    "蟹": 60,         # 一只蟹的可食部约 60g
    "鸡翅": 60,
    "鸡腿": 120,
    "虾": 100,
    "香蕉": 120,
    "苹果": 180,
    "橙": 150,
    "梨": 200,
    "鸡蛋": 50,
    "鸭蛋": 60,
    "皮蛋": 60,
    "牛奶": 250,
    "酸奶": 150,
    "豆浆": 250,
}

# 二级里差异大到必须覆盖的
BASE_GRAMS_BY_SUB = {
    "乳类及其制品-奶粉": 25,    # 冲一杯的粉量
    "乳类及其制品-奶酪": 20,
    "乳类及其制品-奶油": 15,
    "蛋类及其制品-鹌鹑蛋": 25,
}

PORTION_FACTOR = {"less": 0.6, "normal": 1.0, "more": 1.5}

# —— 生/干 → 熟/泡发 的折算系数（键是 core 名）——
# 成分表这些条目是按生重或干重给的能量，一乘 150g 就等于生吃半斤米。
DRY_TO_COOKED = {
    "黑米": 0.35, "紫米": 0.35, "糯米": 0.35, "大米": 0.35, "粳米": 0.35,
    "籼米": 0.35, "小米": 0.35, "黄米": 0.35, "高粱米": 0.35, "薏米": 0.35,
    "燕麦片": 0.4, "面粉": 0.4, "玉米面": 0.4, "挂面": 0.35,
    "粉条": 0.35, "粉丝": 0.35, "宽粉": 0.35, "米粉": 0.35,
    "木耳": 0.1, "银耳": 0.08, "黄花菜": 0.15, "香菇": 0.15, "海带": 0.2,
}
# 名字里带这些字的，说明是熟制品或鲜品，不再折（「香菇（鲜）」不该按干香菇折）
_COOKED_HINTS = ("煮", "蒸", "熟", "饭", "粥", "汤", "泡发", "鲜")

# 做法 → 每份额外的烹调油（克）。这是**假设**，不是测量值，结果里必须可见。
OIL_GRAMS = {
    "炒": 8,
    "爆炒": 10,
    "煎": 10,
    "炸": 15,
    "红烧": 12,
    "炖": 5,
    "焖": 8,
    "烤": 3,
    "蒸": 0,
    "煮": 0,
    "烫": 0,
    "凉拌": 5,
    "生": 0,
    "": 0,
}

OIL_KCAL_PER_GRAM = 9.0  # 植物油约 899 kcal/100g


def base_grams(category: str, subcategory: str = "", core: str = "") -> int:
    """先按食物名找（花卷 80g），再按二级（奶粉 25g），最后按一级兜底。"""
    best_key, best_len = "", 0
    for key in BASE_GRAMS_BY_NAME:
        if key in core and len(key) > best_len:
            best_key, best_len = key, len(key)
    if best_key:
        return BASE_GRAMS_BY_NAME[best_key]
    key = f"{category}-{subcategory}" if subcategory else ""
    if key in BASE_GRAMS_BY_SUB:
        return BASE_GRAMS_BY_SUB[key]
    return BASE_GRAMS.get(category, 100)


def dry_factor(food) -> float:
    """生米 / 干粉条 → 熟的折算系数。已经是熟制品的不折。"""
    if food is None:
        return 1.0
    f = DRY_TO_COOKED.get(food.core)
    if not f:
        return 1.0
    if any(h in food.name for h in _COOKED_HINTS):
        return 1.0
    return f


def grams_for(food, portion: str = "normal") -> int:
    """档位 → 克数。`food` 为空（没匹配上）时按 100g 估，仅展示用，不进总量。"""
    factor = PORTION_FACTOR.get(portion or "normal", 1.0)
    if food is None:
        base = 100
        dry = 1.0
    else:
        base = base_grams(food.category, food.subcategory, food.core)
        dry = dry_factor(food)
    return int(round(base * factor * dry))


def oil_grams(cook: str) -> float:
    return float(OIL_GRAMS.get((cook or "").strip(), 0.0))
