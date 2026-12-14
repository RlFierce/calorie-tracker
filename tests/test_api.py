import pytest

from ct import api, stdio, store
from ct.foods import table


@pytest.fixture(scope="module")
def t():
    return table()


def test_estimate_payload_shape(t):
    d = api.estimate_payload(
        [{"dish": "白菜", "name": "大白菜", "portion": "normal", "cook": "凉拌"}],
        table=t,
    )
    assert d["ok"] is True
    assert d["total_kcal"] == 69, "大白菜 120g（20 kcal/100g）+ 凉拌 5g 油"
    it = d["items"][0]
    assert it["grams_source"] == "table", "克数来自档位表，不是人说的"
    assert it["food_code"], "要带 foodCode，便于回溯是哪条成分"
    assert it["kcal"] == it["kcal_food"] + it["kcal_oil"]


def test_oil_override_kept_at_meal_level(t):
    d = api.estimate_payload(
        [{"dish": "白菜", "name": "大白菜", "portion": "normal", "cook": "炒"}],
        oil_g=0, table=t,
    )
    assert d["oil_kcal"] == 0
    assert d["oil_g"] == 0
    assert d["items"][0]["kcal_oil"] == 0
    assert any("你确认的整餐" in w for w in d["warnings"])


def test_unmatched_goes_to_its_own_bucket(t):
    d = api.estimate_payload(
        [{"name": "鱼", "portion": "normal", "cook": "蒸"},
         {"name": "米饭", "portion": "normal", "cook": "蒸"}],
        table=t,
    )
    assert [u["name"] for u in d["unmatched"]] == ["鱼"], "泛称不替人挑，进未计入"
    assert d["total_kcal"] == 174, "只算米饭"


def test_save_payload_persists_oil_g_and_recomputes(tmp_path, t):
    conn = store.connect(tmp_path / "a.db")
    items = [{"dish": "白菜", "name": "大白菜", "portion": "normal", "cook": "炒"}]
    saved = api.save_payload(items, eaten_at="2026-12-14", meal="午餐",
                             source="image", oil_g=24, table=t, conn=conn)
    head, rows = store.load_meal(saved["meal_id"], conn=conn)
    assert head["oil_g"] == 24, "油是人给的输入项，必须落库，否则重算就退回猜"
    assert saved["total_kcal"] == 24 + 216, "大白菜 24 + 油 216"
    assert "kcal" not in rows[0], "库里不许有热量列"

    day = api.day_payload("2026-12-14", table=t, conn=conn)
    assert day["meals"][0]["total_kcal"] == 240, "现算应与落库时一致"
    assert day["meals"][0]["oil_g"] == 24


def test_stdio_rejects_unknown_op_and_pings():
    assert stdio.handle({"op": "ping"})["pong"] is True
    bad = stdio.handle({"op": "cook"})
    assert bad["ok"] is False and "未知" in bad["error"]


def test_stdio_recognize_without_path_is_an_error_not_a_crash():
    r = stdio.handle({"op": "recognize"})
    assert r["ok"] is False and "path" in r["error"]
