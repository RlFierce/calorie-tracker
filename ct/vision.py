"""餐照 → 食物条目。模型只干一件事：把盘子里的东西说成人话，并说出份量档位。

**它绝对不算热量、不填克数。** 理由写在硬约束第 14 条：模型估的克数是编的，
一旦进了数据就成了"事实"，后面谁也算不清误差从哪来。克数由 `portion.py` 按档位折算，
那是我们自己的表，可以改、可以回算。

**它必须说出"哪几条属于同一道菜"。** 西红柿炒蛋拆成西红柿 + 鸡蛋两条，
油只有一次。没有 `dish`，油按条目算就会翻倍。

模型不给的东西不代表没有：图片糊、看不清、只拍到半盘，都该在 `conf` 上体现，
而不是猜一个看起来合理的值。
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
from pathlib import Path

import requests
from PIL import Image

_PROMPT = """你是家庭餐桌的照片解析器。看这张照片，说出桌上有什么吃的。

# 只做三件事
1. 认出每一道菜/每一样食物，把它拆成**主要食材**。
2. 估计每样食材的份量档位：less（少）/ normal（正常）/ more（多）。
3. 说明做法：蒸 / 煮 / 炒 / 煎 / 炸 / 烤 / 炖 / 凉拌 / 生 / 红烧。

# 绝对不要做的事
- **不要给克数。** 不要说"约 150 克"。份量只用三档。
- **不要算热量。** 不要说多少大卡、多少千焦。
- **不要编看不见的东西。** 只写照片里实际存在的。看不清就给低 conf。

# 拆分规则
- "西红柿炒蛋" → 拆成西红柿 + 鸡蛋两条，同属 dish「西红柿炒蛋」。
- "青椒肉丝" → 青椒 + 猪肉。
- "红烧肉" → 猪肉一条（做法红烧）。
- 包子、饺子、面条、粥、汤这类**看不到里面**的，不拆，name 直接写"包子（猪肉馅）"这种，
  conf 给低一点，并在 note 里说明是整体估计。
- 米饭单独一条，dish 写"米饭"。
- 汤类只记主要可见的固体食材，汤水不算。

# 输出格式：只输出一个 JSON 对象，不要 markdown 围栏，不要任何解释
{
  "readable": true,
  "meal": "午餐",
  "dishes": [
    {
      "dish": "西红柿炒蛋",
      "items": [
        {"name": "西红柿", "portion": "normal", "cook": "炒", "conf": 0.9, "note": ""},
        {"name": "鸡蛋", "portion": "normal", "cook": "炒", "conf": 0.9, "note": ""}
      ]
    }
  ]
}

字段说明：
- readable：照片能不能看清食物。看不清给 false，dishes 给空数组。
- meal：早餐 / 午餐 / 晚餐 / 加餐，看不出来就空字符串。
- name：食材的通用叫法（"西红柿"而不是"番茄"也行，两种都认），
  不要写品牌名，不要写"某人做的"。
- portion：只能是 less / normal / more 三个值之一。
- cook：上面列的做法之一，判断不了就空字符串。
- conf：0 到 1，你对"这条真的在盘子里、且名字没错"的把握。拿不准就给 0.5 以下。
- note：需要人注意的写在这里，比如"整体估计，看不出馅"。
"""


class VisionError(RuntimeError):
    pass


def _settings() -> tuple[str, str, str]:
    key = (os.getenv("LLM_API_KEY") or "").strip()
    base = (os.getenv("LLM_BASE_URL") or "").strip().rstrip("/")
    model = (os.getenv("LLM_VISION_MODEL") or os.getenv("LLM_MODEL") or "").strip()
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if (not key or not base) and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k == "LLM_API_KEY" and not key:
                key = v
            elif k == "LLM_BASE_URL" and not base:
                base = v.rstrip("/")
            elif k in ("LLM_VISION_MODEL", "LLM_MODEL") and not model:
                model = v
    return key, base, model or "glm-4v-flash"


def encode_image(path: str | Path, max_side: int = 1280, quality: int = 85) -> str:
    """缩到长边 1280 再转 base64。原图直传既慢又容易超限。"""
    img = Image.open(path)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    w, h = img.size
    scale = min(1.0, max_side / max(w, h))
    if scale < 1.0:
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise VisionError(f"模型没给 JSON：{text[:200]}")
        return json.loads(m.group(0))


def recognize(path: str | Path, *, timeout: int = 60) -> dict:
    """返回 {"readable","meal","items":[{dish,name,portion,cook,conf,note}]}"""
    key, base, model = _settings()
    if not key or not base:
        raise VisionError("未配置 LLM_API_KEY / LLM_BASE_URL，无法调用视觉模型")

    b64 = encode_image(path)
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _PROMPT},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ],
            }
        ],
        "temperature": 0.2,
    }
    resp = requests.post(
        f"{base}/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json=payload,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise VisionError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    text = data["choices"][0]["message"]["content"]
    raw = _extract_json(text)

    items: list[dict] = []
    for d in raw.get("dishes") or []:
        dish = (d.get("dish") or "").strip()
        for it in d.get("items") or []:
            name = (it.get("name") or "").strip()
            if not name:
                continue
            items.append(
                {
                    "dish": dish,
                    "name": name,
                    "portion": (it.get("portion") or "normal").strip(),
                    "cook": (it.get("cook") or "").strip(),
                    "conf": it.get("conf"),
                    "note": (it.get("note") or "").strip(),
                }
            )
    return {
        "readable": bool(raw.get("readable", True)),
        "meal": (raw.get("meal") or "").strip(),
        "items": items,
        "model": model,
        "raw": raw,
    }
