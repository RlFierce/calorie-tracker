"""stdin 收一个 JSON、stdout 吐一个 JSON。给网关（family-hub）当肚子用。

不常驻、不开端口：一次调用进程起来算完就退。理由很实在——
两个仓库各自跑各自的测试，谁也不用先起服务；挂了就是这次返回 ok:false，
不会留一个半死不活的进程在后台等人猜。

用法：
    echo '{"op":"estimate","items":[{"name":"米饭","cook":"蒸"}]}' | python -m ct.stdio
"""

from __future__ import annotations

import json
import sys

from . import api, vision

OPS = ("estimate", "save", "recognize", "day", "ping")


def handle(req: dict) -> dict:
    op = (req.get("op") or "").strip()
    if op == "ping":
        return {"ok": True, "pong": True}
    if op not in OPS:
        return {"ok": False, "error": f"未知 op {op!r}，可用：{'/'.join(OPS)}"}

    try:
        if op == "estimate":
            return api.estimate_payload(req.get("items") or [],
                                        req.get("oil_g"))
        if op == "save":
            if not (req.get("eaten_at") or "").strip():
                return {"ok": False, "error": "save 缺少 eaten_at"}
            return api.save_payload(
                req.get("items") or [],
                eaten_at=req["eaten_at"],
                meal=req.get("meal") or "",
                source=req.get("source") or "",
                photo=req.get("photo") or "",
                request_id=req.get("request_id") or "",
                oil_g=req.get("oil_g"),
            )
        if op == "recognize":
            path = (req.get("path") or "").strip()
            if not path:
                return {"ok": False, "error": "recognize 缺少 path"}
            return api.recognize_payload(path)
        return api.day_payload(req.get("day") or "")
    except vision.VisionError as exc:
        return {"ok": False, "error": f"识别失败：{exc}"}
    except Exception as exc:  # 进程边界：任何异常都要变成一句人话，别吐栈
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def main(argv: list[str] | None = None) -> int:
    raw = sys.stdin.read()
    try:
        req = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        print(json.dumps({"ok": False, "error": f"请求不是合法 JSON：{exc}"},
                         ensure_ascii=False))
        return 2
    if not isinstance(req, dict):
        print(json.dumps({"ok": False, "error": "请求必须是对象"}, ensure_ascii=False))
        return 2
    print(json.dumps(handle(req), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
