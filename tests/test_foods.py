import pytest

from ct.foods import FoodTable, purchase_category, split_name, table


def test_table_loads_full_dataset():
    t = table()
    assert len(t) == 1677
    assert len(t.by_code) == 1677, "foodCode 应当唯一"


def test_split_name_extracts_aliases():
    assert split_name("小白菜［青菜］") == ("小白菜", ("青菜",))
    assert split_name("圆白菜，卷心菜") == ("圆白菜", ("卷心菜",))
    core, aliases = split_name("马铃薯［土豆、洋芋］")
    assert core == "马铃薯"
    assert set(aliases) == {"土豆", "洋芋"}


def test_split_name_drops_version_notes():
    """「代表值」是版本说明，不是叫法，不能当别名进索引。"""
    _, aliases = split_name("猪肉（代表值，fat30g）")
    assert "代表值" not in aliases


def test_alias_hits():
    t = table()
    m = t.lookup("青菜")
    assert m.food is not None
    assert m.food.core == "小白菜"
    assert m.how in ("alias", "pinned")


def test_pinned_disambiguates():
    """「西红柿」有两个同名条目，算法会挑错，靠 PINNED 钉住。"""
    t = table()
    m = t.lookup("西红柿")
    assert m.food.core == "番茄"
    assert m.how == "pinned"


def test_pick_prefers_fresh_over_canned():
    t = table()
    m = t.lookup("菠菜")
    assert m.food is not None
    assert "脱水" not in m.food.name, "同名时不该选脱水那条"
    assert m.ambiguous, "另有同名条目，应当标出来"
    assert "同名" in m.note


def test_oil_energy_is_filled_and_flagged():
    """成分表 19 条植物油能量整列为空，按标准值补并标记。"""
    t = table()
    m = t.lookup("花生油")
    assert m.food.energy_kcal == 899.0
    assert m.food.imputed is True


def test_unknown_food_returns_none():
    t = table()
    m = t.lookup("可乐")
    assert m.food is None, "成分表不含碳酸饮料，不该硬凑一条"


def test_fuzzy_matches_common_cut():
    t = table()
    m = t.lookup("鸡胸肉")
    assert m.food is not None
    assert "鸡胸" in m.food.name
    assert m.how == "fuzzy"


@pytest.mark.parametrize(
    "name,expected",
    [
        ("菠菜", "绿叶菜"),
        ("小白菜", "绿叶菜"),
        ("土豆", "其他鲜蔬"),
        ("番茄", "其他鲜蔬"),
        ("米饭", "主食粮油"),
        ("鸡蛋", "蛋奶豆"),
        ("猪肉", "肉禽"),
        ("苹果", "水果"),
        ("花生油", "干货调味"),
    ],
)
def test_purchase_category(name, expected):
    t = table()
    m = t.lookup(name)
    assert m.food is not None
    assert purchase_category(m.food) == expected


def test_load_from_custom_path_shrinks(tmp_path):
    """小样本也能加载——测试不该依赖 1677 行全表。"""
    p = tmp_path / "mini.csv"
    p.write_text(
        "category,foodCode,foodName,englishName,edible,energyKCal,protein,fat,CHO,dietaryFiber\n"
        "谷类及其制品-稻米,011001,米饭（蒸）,rice,100,116,2.6,0.3,25.9,0.3\n",
        encoding="utf-8",
    )
    t = FoodTable.load(p)
    assert len(t) == 1
    assert t.lookup("米饭").food.energy_kcal == 116
