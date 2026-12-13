from ct import estimate as est_mod
from ct import store
from ct.foods import table


def test_grams_only_saved_when_user_said(tmp_path):
    """档位折算的克数不落库——基准一改就该重算，存下来就成了过期的「事实」。"""
    db = tmp_path / "t.db"
    conn = store.connect(db)
    t = table()
    m = est_mod.estimate(
        [
            {"name": "米饭", "portion": "normal", "cook": "蒸"},
            {"name": "鸡蛋", "grams": 120, "cook": "煮"},
        ],
        t,
    )
    mid = store.save_meal(m.items, eaten_at="2026-12-13", meal="午餐", conn=conn)
    head, items = store.load_meal(mid, conn=conn)
    assert head["meal"] == "午餐"
    by_name = {i["name"]: i for i in items}
    assert by_name["米饭"]["grams"] is None, "档位折算值不该落库"
    assert by_name["鸡蛋"]["grams"] == 120, "人明说的克数是事实"
    assert by_name["米饭"]["food_code"], "应带上 foodCode 便于回溯"


def test_items_have_no_kcal_column(tmp_path):
    """热量是视图，库里不该有这一列。"""
    conn = store.connect(tmp_path / "t2.db")
    cols = [r[1] for r in conn.execute("PRAGMA table_info(meal_items)")]
    assert not any("kcal" in c for c in cols)


def test_meals_on_day(tmp_path):
    conn = store.connect(tmp_path / "t3.db")
    t = table()
    m = est_mod.estimate([{"name": "米饭", "cook": "蒸"}], t)
    store.save_meal(m.items, eaten_at="2026-12-13", conn=conn)
    store.save_meal(m.items, eaten_at="2026-12-14", conn=conn)
    assert len(store.meals_on("2026-12-13", conn=conn)) == 1
