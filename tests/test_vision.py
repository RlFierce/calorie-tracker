"""餐照识别的备用链：主模型 429 时不该让整张图没认出来。"""
import json

import pytest
from PIL import Image

from ct import vision


class _Resp:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body
        self.text = json.dumps(body, ensure_ascii=False)

    def json(self):
        return self._body


def _ok_body():
    content = json.dumps({
        "readable": True, "meal": "午餐",
        "dishes": [{"dish": "米饭", "items": [
            {"name": "米饭", "portion": "normal", "cook": "蒸", "conf": 0.9}]}],
    }, ensure_ascii=False)
    return {"choices": [{"message": {"content": content}}]}


@pytest.fixture()
def photo(tmp_path):
    p = tmp_path / "meal.jpg"
    Image.new("RGB", (64, 64), (200, 180, 160)).save(p, format="JPEG")
    return p


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example/v4")
    monkeypatch.setenv("LLM_VISION_MODEL", "m-primary")
    monkeypatch.setenv("LLM_VISION_FALLBACKS", "m-backup1, m-backup2")


def test_429_falls_through_to_backup(monkeypatch, photo):
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json["model"])
        if json["model"] == "m-primary":
            return _Resp(429, {"error": {"code": "1305", "message": "该模型当前访问量过大"}})
        return _Resp(200, _ok_body())

    monkeypatch.setattr(vision.requests, "post", fake_post)
    got = vision.recognize(photo)
    assert calls == ["m-primary", "m-backup1"], "主模型 429 后应按备用链顺序换下一个"
    assert got["model"] == "m-backup1"
    assert [i["name"] for i in got["items"]] == ["米饭"]


def test_all_models_fail_reports_each(monkeypatch, photo):
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json["model"])
        return _Resp(429, {"error": {"code": "1305", "message": "该模型当前访问量过大"}})

    monkeypatch.setattr(vision.requests, "post", fake_post)
    with pytest.raises(vision.VisionError) as exc:
        vision.recognize(photo)
    assert calls == ["m-primary", "m-backup1", "m-backup2"]
    msg = str(exc.value)
    assert "m-primary" in msg and "m-backup2" in msg, "失败原因里要能看出哪些模型试过"


def test_models_dedup_and_primary_first(monkeypatch):
    monkeypatch.setenv("LLM_VISION_FALLBACKS", "m-primary,,m-backup1")
    assert vision._models() == ["m-primary", "m-backup1"]


def test_no_key_still_says_so(monkeypatch, photo):
    monkeypatch.delenv("LLM_API_KEY")
    monkeypatch.setattr(vision, "_settings", lambda: ("", "https://llm.example/v4", "m"))
    with pytest.raises(vision.VisionError) as exc:
        vision.recognize(photo)
    assert "LLM_API_KEY" in str(exc.value)

def test_empty_dishes_claims_readable_falls_through(monkeypatch, photo):
    """实测 glm-4.1v-thinking-flash 会回 readable=true + dishes=[]（不是空盘，是没答）。"""
    calls = []

    def empty_body():
        content = json.dumps({"readable": True, "meal": "", "dishes": []})
        return {"choices": [{"message": {"content": content}}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(json["model"])
        if json["model"] == "m-primary":
            return _Resp(429, {"error": {"code": "1305", "message": "该模型当前访问量过大"}})
        if json["model"] == "m-backup1":
            return _Resp(200, empty_body())
        return _Resp(200, _ok_body())

    monkeypatch.setattr(vision.requests, "post", fake_post)
    got = vision.recognize(photo)
    assert calls == ["m-primary", "m-backup1", "m-backup2"]
    assert got["model"] == "m-backup2"
    assert [i["name"] for i in got["items"]] == ["米饭"]
