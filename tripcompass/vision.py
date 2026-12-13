# -*- coding: utf-8 -*-
"""截图灵感识别：把「收藏的攻略截图 / 聊天记录截图」变成可用的行程参数。

赛题里明确提到「从聊天、收藏、截图等内容中整理出游灵感」，
纯文本入口只能覆盖前两种，图片必须走多模态模型。

边界（与全项目一致）：
  1. 模型只做「读图 + 提取」，不生成景点、不编造数字；
  2. 输出全部经白名单与范围校验，越界一律丢弃；
  3. 没有配 Key、图片过大、接口超时，都返回明确原因，前端据此提示，
     绝不静默编一个假结果。
"""

import base64
import io
import json
import os
import re

import requests

from config import LLM_API_KEY, LLM_BASE_URL

from .constants import ALLOWED_TYPES, SHANXI_CITIES

VISION_MODEL = os.environ.get("LLM_VISION_MODEL", "glm-4v-flash")

# 单张图上限：智谱视觉接口对 base64 体积敏感，4MB 原图编码后会接近 5.3MB
MAX_BYTES = 4 * 1024 * 1024
ALLOWED_MIME = ("image/jpeg", "image/png", "image/webp")
# 太小的图基本都是图标/占位图，真实手机截图远大于这个尺寸
MIN_SIDE = 120
# 灰度极差低于此值视为纯色图，没有可识别内容
MIN_CONTRAST = 12


def sanity_check(data):
    """在调用模型之前先判断「这张图有没有东西可看」。

    实测 glm-4v-flash 对 1x1 纯色图也会编出一个完整行程，
    提示词约束不住。这里用确定性的图像统计先挡一道，避免把幻觉当结果。
    """
    try:
        from PIL import Image
    except ImportError:
        return None      # 没装 Pillow 就跳过这层，不影响主流程
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
        w, h = im.size
        if min(w, h) < MIN_SIDE:
            return f"图片只有 {w}×{h}，太小了，请上传真实的截屏或照片。"
        gray = im.convert("L").resize((32, 32))
        px = list(gray.getdata())
        if max(px) - min(px) < MIN_CONTRAST:
            return "图片几乎是纯色，没有可识别的内容，请换一张攻略或聊天截图。"
    except Exception:
        return "这张图无法解析，请换成 JPG / PNG / WebP 格式的截图。"
    return None

_PROMPT = """你在帮用户从一张旅行相关的截图里提取行程参数。
只依据图片中真实出现的信息，不要推测、不要补充图片里没有的内容。
看不清、不确定、图里没有写的字段，一律填空值（"" / 0 / []），绝对不要猜。

第一步：判断这张图是否真的包含旅行信息（景点介绍、攻略、行程安排、或聊天里在讨论出行）。
如果与旅行无关、或是一张空白/纯色/无法辨认的图，严格只输出：
{"travel": false}

第二步：如果确实与旅行相关，严格输出下面这个 JSON，不要输出任何解释文字或代码块标记：
{
  "travel": true,
  "dest": "图片涉及的山西城市名，只能是这11个之一：太原、大同、朔州、忻州、阳泉、吕梁、晋中、长治、晋城、临汾、运城；看不出就填 \"\"",
  "places": ["图片里明确提到的景点或店名，最多5个"],
  "days": 建议游玩天数（1-7的整数，看不出就填 0）,
  "budget": 人均预算（人民币整数，看不出就填 0）,
  "prefs": ["从这些里选：人文、山水、古镇、美食、亲子；看不出就空数组"],
  "note": "用一句话概括这张图在讲什么，20字以内"
}"""


def _extract_json(text):
    """模型偶尔会包一层 ```json 或加前言，这里做容错提取。"""
    if not text:
        return None
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    brace = re.search(r"\{.*\}", text, re.S)
    if brace:
        text = brace.group(0)
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def _clamp(value, low, high, default=0):
    try:
        n = int(float(value))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, n))


def sanitize(raw):
    """把模型输出压成项目能用的字段，越界一律丢弃。

    另外处理「模型看到无关图片也硬编一个行程」的幻觉：
    只要模型自己判断 travel=false，或抽出的字段全是空的，都视为未识别。
    """
    raw = raw or {}
    if raw.get("travel") is False:
        return dict(travel=False, dest="", places=[], days=0, budget=0, prefs=[], note="")

    dest = str(raw.get("dest") or "").strip()
    dest = dest if dest in SHANXI_CITIES else ""

    prefs = []
    for p in raw.get("prefs") or []:
        p = str(p).strip()
        if p in ALLOWED_TYPES and p not in prefs:
            prefs.append(p)

    places = []
    for p in raw.get("places") or []:
        p = str(p).strip()[:20]
        if p and p not in places:
            places.append(p)
        if len(places) >= 5:
            break

    return dict(
        travel=bool(dest or places or prefs),
        dest=dest,
        places=places,
        days=_clamp(raw.get("days"), 1, 7),
        budget=_clamp(raw.get("budget"), 100, 50000),
        prefs=prefs[:3],
        note=str(raw.get("note") or "").strip()[:40],
    )


def read_image(data, mime):
    """调视觉模型读图。返回 (parsed, error)。error 非空时 parsed 为 None。"""
    if not LLM_API_KEY:
        return None, "未配置大模型 Key，无法识别图片；请改用文字描述或手动填表。"
    if not data:
        return None, "没有收到图片内容。"
    if len(data) > MAX_BYTES:
        return None, f"图片超过 {MAX_BYTES // 1024 // 1024}MB，请压缩后重试。"
    if mime not in ALLOWED_MIME:
        return None, "只支持 JPG / PNG / WebP 图片。"

    bad = sanity_check(data)
    if bad:
        return None, bad

    b64 = base64.b64encode(data).decode("ascii")
    payload = {
        "model": VISION_MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                {"type": "text", "text": _PROMPT},
            ],
        }],
        "temperature": 0.1,
    }
    try:
        resp = requests.post(
            LLM_BASE_URL.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {LLM_API_KEY}",
                     "Content-Type": "application/json"},
            json=payload, timeout=25)
        if resp.status_code != 200:
            return None, f"识别服务返回 {resp.status_code}，稍后再试或改用文字描述。"
        text = (resp.json().get("choices") or [{}])[0].get("message", {}).get("content", "")
    except requests.Timeout:
        return None, "识别超时（超过 25 秒），请换一张更小的图或直接用文字描述。"
    except Exception as exc:
        return None, f"识别失败：{type(exc).__name__}"

    parsed = _extract_json(text)
    if not parsed:
        return None, "没能从这张图里读出可用信息，换一张更清晰的截图试试。"
    return sanitize(parsed), None
