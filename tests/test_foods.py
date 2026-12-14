import pytest

from ct.foods import FoodTable, purchase_category, split_name, table


def table_fn():
    return table()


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


# —— 2026-12-14 真实模型联调暴露的四种写法 ——

def test_suffix_names_resolve_to_core():
    table = table_fn()
    """模型爱加后缀：「榴莲肉」「白米饭」「香肠片」。表里存的是本体名。"""
    assert table.lookup("榴莲肉").food.name == "榴莲"
    assert table.lookup("香肠片").food.core == "香肠"
    assert table.lookup("白米饭").food.core.startswith("米饭")


def test_alias_points_to_edible_state():
    table = table_fn()
    """「大米」在餐照里指的是米饭，不是生米。按生米 346 算，一碗饭会高三倍。"""
    food = table.lookup("大米").food
    assert food.core.startswith("米饭")
    assert 100 < food.energy_kcal < 130


def test_suggest_handles_generic_word():
    table = table_fn()
    """「鱼」这种泛称查不到，但确认页必须给得出候选，不能返回空让人干瞪眼。"""
    cands = table.suggest("鱼", 8)
    assert cands, "泛称应给出候选清单"
    assert all("鱼" in f.name for f in cands)
    assert not any("干" in f.name for f in cands), "泛称候选不该先给干货"


def test_derived_food_not_matched_to_its_ingredient():
    """「玉米饼」不能落到「玉米」：剥后缀只剥名词后缀，剥完必须精确命中。

    这是把「包含即匹配」改成「后缀白名单」的原因——包含匹配会把
    玉米饼→玉米、血肠→肠、包子→包，认不出来就老实说没认出来。
    """
    t = table_fn()
    assert t.lookup("玉米饼").food is None
    assert t.lookup("血肠").food is None
    assert t.lookup("小笼包").food is None
