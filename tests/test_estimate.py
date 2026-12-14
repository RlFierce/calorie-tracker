import pytest

from ct import estimate as est_mod
from ct.foods import table


@pytest.fixture(scope="module")
def t():
    return table()


def test_rice_150g(t):
    m = est_mod.estimate([{"name": "米饭", "portion": "normal", "cook": "蒸"}], t)
    assert m.total_kcal == 174, "116 kcal/100g × 150g"
    assert m.total_oil_kcal == 0, "蒸不该加油"


def test_oil_counted_once_per_dish(t):
    """西红柿炒蛋拆成两条，油只有一次。"""
    items = [
        {"dish": "西红柿炒蛋", "name": "西红柿", "portion": "normal", "cook": "炒"},
        {"dish": "西红柿炒蛋", "name": "鸡蛋", "portion": "normal", "cook": "炒"},
    ]
    m = est_mod.estimate(items, t)
    assert m.total_oil_kcal == 72, "8g 油 × 9 kcal/g，只该算一次"
    assert sum(1 for i in m.items if i.kcal_oil > 0) == 1, "油挂在一个条目上即可"


def test_ungrouped_items_warn_about_double_oil(t):
    items = [
        {"name": "西红柿", "portion": "normal", "cook": "炒"},
        {"name": "鸡蛋", "portion": "normal", "cook": "炒"},
    ]
    m = est_mod.estimate(items, t)
    assert m.total_oil_kcal == 144, "没有 dish 只能各算一次"
    assert any("没标属于哪道菜" in w for w in m.warnings)


def test_portion_factor(t):
    less = est_mod.estimate([{"name": "米饭", "portion": "less", "cook": "蒸"}], t)
    more = est_mod.estimate([{"name": "米饭", "portion": "more", "cook": "蒸"}], t)
    assert less.items[0].grams == 90
    assert more.items[0].grams == 225


def test_user_grams_win_over_portion(t):
    m = est_mod.estimate([{"name": "米饭", "portion": "more", "grams": 100, "cook": "蒸"}], t)
    assert m.items[0].grams == 100
    assert m.items[0].how == "user-grams"
    assert m.total_kcal == 116


def test_unmatched_not_counted(t):
    m = est_mod.estimate(
        [{"name": "米饭", "cook": "蒸"}, {"name": "可乐", "portion": "normal"}], t
    )
    assert m.total_kcal == 174
    assert len(m.unmatched) == 1
    assert m.unmatched[0].name == "可乐"
    assert any("没算进去" in w for w in m.warnings)


def test_imputed_oil_flagged_in_note(t):
    m = est_mod.estimate([{"dish": "炒青菜", "name": "花生油", "portion": "normal", "cook": ""}], t)
    assert m.items[0].food.imputed
    assert "按油脂标准值补" in m.items[0].note


def test_low_confidence_warns(t):
    m = est_mod.estimate([{"name": "米饭", "conf": 0.3, "cook": "蒸"}], t)
    assert any("置信度低于 0.5" in w for w in m.warnings)


def test_noodle_measured_as_cooked(t):
    table = t
    """一碗炒面 300g 是熟面。按生面条 301 kcal 直接乘，一份炒面会算成 900 大卡。"""
    from ct import portion

    m = table.lookup("面条")
    grams = portion.grams_for(m.food, "more")
    assert grams <= 110, f"300g 熟面应折成约 105g 生面，得到 {grams}"
    est = est_mod.estimate([{"name": "面条", "portion": "more", "cook": "炒"}], table)
    assert est.total_kcal < 400


def test_garnish_is_small_portion(t):
    table = t
    """炒蛋里的葱花按「一盘蔬菜 120g」算，比鸡蛋还重。"""
    from ct import portion

    for name, cap in (("葱", 15), ("姜", 10), ("蒜", 15), ("洋葱", 130)):
        m = table.lookup(name)
        assert m.food is not None, name
        assert portion.grams_for(m.food, "normal") <= cap, f"{name} 基准过大"
