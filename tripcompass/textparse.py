# -*- coding: utf-8 -*-
"""自然语言解析：城市、日期、天数、预算、偏好、节奏、同行人。"""

import re
from datetime import datetime, timedelta

from .constants import (CITY_COORDS, CN_NUM, PREF_WORDS, SHANXI_CITIES, WEEK_TEXT)
from .kb import KnowledgeBase
from . import llm as llm_mod


_KNOW_CITIES = []


def city_names():
    """知识库覆盖的城市 + 内置坐标城市，按长度倒序便于最长匹配"""
    global _KNOW_CITIES
    if not _KNOW_CITIES:
        names = set(CITY_COORDS)
        try:
            for c in KnowledgeBase().get_cities():
                c = str(c).split("(")[0].split("（")[0].strip()
                if c:
                    names.add(c)
        except Exception:
            pass
        _KNOW_CITIES = sorted(names, key=len, reverse=True)
    return _KNOW_CITIES


_ALIAS_CITIES = {}


def city_aliases():
    """县级市/景点别名 → 地级市，如 平遥→晋中(平遥)、浑源→大同(浑源)、五台山→忻州(五台)"""
    global _ALIAS_CITIES
    if _ALIAS_CITIES:
        return _ALIAS_CITIES
    alias = {}
    try:
        for row in KnowledgeBase().all_spots():
            city = str(row.get("city") or "")
            base = city.split("(")[0].split("（")[0].strip()
            if base not in SHANXI_CITIES:
                continue
            # 城市字段里的县名，如 晋中(平遥) → 平遥
            for county in re.findall(r"[（(]([^）)]{2,6})[）)]", city):
                alias.setdefault(county.strip(), base)
            # 景点名去掉通用后缀，如 平遥古城 → 平遥、云冈石窟 → 云冈
            name = str(row.get("name") or "").strip()
            if 2 <= len(name) <= 8:
                alias.setdefault(name, base)
            core = re.sub(r"(古城|古镇|景区|风景名胜区|博物院|博物馆|大院|石窟|瀑布|旅游区|国家森林公园)$",
                          "", name)
            if core != name and 2 <= len(core) <= 6:
                alias.setdefault(core, base)
    except Exception:
        pass
    # 高频目的地兜底（不依赖数据库/CSV 是否可用）
    for k, v in {"平遥": "晋中", "祁县": "晋中", "介休": "晋中", "浑源": "大同",
                 "五台": "忻州", "五台山": "忻州", "应县": "朔州", "吉县": "临汾",
                 "洪洞": "临汾", "碛口": "吕梁", "壶关": "长治", "阳城": "晋城"}.items():
        alias.setdefault(k, v)
    _ALIAS_CITIES = alias
    return alias


def _match_city(fragment):
    frag = (fragment or "").strip()
    if not frag:
        return ""
    for c in city_names():
        if c in frag:
            return c
    # 地级市名未出现时，按县名/景点别名还原，如「去平遥」→ 晋中
    for a in sorted(city_aliases(), key=len, reverse=True):
        if a in frag:
            return city_aliases()[a]
    return ""


def _cn2int(text):
    text = (text or "").strip()
    if text.isdigit():
        return int(text)
    if text in CN_NUM:
        return CN_NUM[text]
    m = re.fullmatch(r"([一二两三四五六七八九])?十([一二三四五六七八九])?", text)
    if m:
        tens = CN_NUM.get(m.group(1), 1) if m.group(1) else 1
        ones = CN_NUM.get(m.group(2), 0) if m.group(2) else 0
        return tens * 10 + ones
    return None


def parse_date_text(text, today=None):
    """从口语里推断出发日期：支持 11月22日 / 12-05 / 下周六大后天 等"""
    today = today or datetime.now().date()
    m = re.search(r"(20\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})", text)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date().isoformat()
        except ValueError:
            return ""
    mo = d = None
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", text)
    if m:
        mo, d = int(m.group(1)), int(m.group(2))
    else:
        m = re.search(r"(?<![\d:])(\d{1,2})\s*[/]\s*(\d{1,2})(?![\d:])", text)
        if m:
            mo, d = int(m.group(1)), int(m.group(2))
    if mo:
        try:
            dt = datetime(today.year, mo, d).date()
            if dt < today - timedelta(days=1):
                dt = datetime(today.year + 1, mo, d).date()
            return dt.isoformat()
        except ValueError:
            return ""
    for kw, delta in (("大后天", 3), ("后天", 2), ("明天", 1),
                      ("今天", 0), ("今日", 0), ("当天", 0)):
        if kw in text:
            return (today + timedelta(days=delta)).isoformat()
    m = re.search(r"(下下|下|本|这)?\s*周末", text)
    if m:
        monday = today - timedelta(days=today.weekday())
        prefix = m.group(1) or ""
        if prefix == "下":
            monday += timedelta(days=7)
        elif prefix == "下下":
            monday += timedelta(days=14)
        d0 = monday + timedelta(days=5)
        if d0 < today:
            d0 += timedelta(days=7)
        return d0.isoformat()
    m = re.search(r"(下下|下|本|这)?\s*(?:周|星期|礼拜)\s*([一二三四五六日天])", text)
    if m:
        prefix, wd = (m.group(1) or ""), WEEK_TEXT[m.group(2)]
        monday = today - timedelta(days=today.weekday())
        if prefix == "下下":
            monday += timedelta(days=14)
        elif prefix == "下":
            monday += timedelta(days=7)
        elif prefix in ("本", "这"):
            pass
        else:  # 无限定 → 最近的该星期几（含今天）
            return (today + timedelta(days=(wd - today.weekday()) % 7)).isoformat()
        d0 = monday + timedelta(days=wd)
        if d0 < today:
            d0 += timedelta(days=7)
        return d0.isoformat()
    return ""


def parse_days_text(text):
    m = re.search(r"(\d{1,2})\s*天", text)
    if m:
        return max(1, min(7, int(m.group(1))))
    m = re.search(r"([一二两三四五六七八九十]{1,3})\s*天", text)
    if m:
        v = _cn2int(m.group(1))
        if v:
            return max(1, min(7, v))
    if re.search(r"两天一夜|二天一夜|周末|双休", text):
        return 2
    if re.search(r"一日游|当天往返|一日往返", text):
        return 1
    return None


def _cn_number(s):
    """中文数字 → 整数，支持「一千」「一千五」「三千五」「一万二」这类口语写法。"""
    s = (s or "").replace("元", "").replace("块", "")
    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    units = {"十": 10, "百": 100, "千": 1000, "万": 10000}
    total = 0
    num = None
    last_unit = None
    for ch in s:
        if ch in digits:
            num = digits[ch]
        elif ch in units:
            u = units[ch]
            n = 1 if num is None else num
            if u == 10000:
                total = (total + n) * 10000
            else:
                total += n * u
            num = None
            last_unit = u
    if num is not None:
        # 尾数省略单位：「一千五」= 1000 + 5*100
        total += num * (last_unit // 10) if (last_unit and last_unit >= 100) else num
    return total


def parse_budget_text(text):
    m = re.search(r"(?:预算|人均|大概|大约|不超过|控制在|花费)\s*([\d,]{3,6})\s*(?:元|块)?", text)
    if not m:
        m = re.search(r"([\d,]{3,6})\s*(?:元|块)(?:/人|每人|人均)?", text)
    if m:
        try:
            v = int(m.group(1).replace(",", ""))
        except ValueError:
            return None
        return v if 200 <= v <= 50000 else None
    # 中文数字预算：「预算一千」「预算一千五」
    m = re.search(r"(?:预算|人均|不超过|控制在|花费|大概|大约)\s*([一二三四五六七八九十两]+[万千百][一二三四五六七八九十两]?)", text)
    if m:
        v = _cn_number(m.group(1))
        return v if 200 <= v <= 50000 else None
    return None


def parse_origin_dest(text):
    origin = ""
    m = re.search(r"从\s*([\u4e00-\u9fa5]{2,8}?)\s*(?:出发|过去|飞|坐车|开车|走|去|到|往)", text)
    if m:
        origin = _match_city(m.group(1))
    if not origin:
        m = re.search(r"(?:我(?:在|人在)|人在|坐标|身在)\s*([\u4e00-\u9fa5]{2,8})", text)
        if m:
            origin = _match_city(m.group(1))
    if not origin:
        m = re.search(r"([\u4e00-\u9fa5]{2,6}?)\s*(?:出发|启程)", text)
        if m:
            origin = _match_city(m.group(1))
    if not origin:
        # 「太原去乔家大院」这种省略“从”的写法
        m = re.match(r"\s*([\u4e00-\u9fa5]{2,6}?)\s*(?:去|到|往)", text)
        if m:
            origin = _match_city(m.group(1))
    if not origin:
        # 「太原自驾过去」「太原开车去」这种把交通方式当谓语的写法
        m = re.search(r"([\u4e00-\u9fa5]{2,6}?)\s*(?:自驾|开车|包车|坐车|高铁|动车|飞机)", text)
        if m:
            origin = _match_city(m.group(1))
    dest = ""
    for m in re.finditer(r"(?:去|到|想去|准备去|打算去|目的地[:：]?)\s*([\u4e00-\u9fa5]{2,8})", text):
        c = _match_city(m.group(1))
        if c and c != origin:
            dest = c
            break
    found = [c for c in city_names() if c in text]
    if not dest and found:
        rest = [c for c in found if c != origin]
        if rest:
            dest = rest[0]
    if not dest:
        # 只提县名/景点名的写法，如「去平遥」「想看悬空寺」
        same_city = ""
        for a in sorted(city_aliases(), key=len, reverse=True):
            if a in text:
                c = city_aliases()[a]
                if c != origin:
                    dest = c
                    break
                same_city = same_city or c
        if not dest and same_city:
            dest = same_city   # 同城游，如「从临汾去壶口瀑布」，按本地深度游处理
    if not origin and len(found) >= 2 and dest:
        other = [c for c in found if c != dest]
        if other:
            origin = other[0]
    return origin, dest


def parse_intent_rules(text, today=None):
    """无大模型Key时的兜底意图抽取（纯规则，可解释）"""
    text = text or ""
    today = today or datetime.now().date()
    origin, dest = parse_origin_dest(text)
    # 偏好：先剔除“不想爬山/别太累”这类否定片段，避免把“讨厌爬山”读成“喜欢山水”
    positive = re.sub(r"(?:别|不要|不想|避免|懒得|不去)[^，。！？\n]{0,8}(?:爬山|登山|徒步|古镇|博物馆)", "", text)
    prefs = [k for k, words in PREF_WORDS.items() if any(w in positive for w in words)]
    pace = "适中"
    if any(w in text for w in ("轻松", "悠闲", "别太累", "不要太累", "不想太累", "不太累",
                               "别太赶", "不想太赶", "慢一点", "慢慢逛", "慢慢玩", "不赶时间",
                               "休闲", "躺平",
                               "带老人", "带孩子", "带娃", "带爸妈", "亲子", "老人", "小孩")):
        pace = "轻松"
    elif any(w in text for w in ("紧凑", "特种兵", "尽可能多", "多去几个", "打卡完")):
        pace = "紧凑"
    avoid = []
    if re.search(r"排队|人多|拥挤|预约", text):
        avoid.append("排队")
    if re.search(r"省钱|便宜|穷游|太贵|超预算|预算紧", text):
        avoid.append("费用")
    if re.search(r"(?:别|不要|不想|避免|懒得)[^。！？\n]{0,6}(?:爬山|登山|徒步)", text):
        avoid.append("爬山")
    must = [w for w in ("夜景", "美食", "博物馆", "看海", "古镇", "日出", "温泉", "亲子")
            if w in text]
    companions = [w for w in ("老人", "小孩", "孩子", "情侣", "朋友", "父母", "爸妈", "家人") if w in text]
    # 口语词归一到统一称谓，下游（预算/清单/提示语）只认一套词
    _CANON = {"爸妈": "父母", "孩子": "小孩", "娃": "小孩", "家人": "家人"}
    companions = list(dict.fromkeys(_CANON.get(w, w) for w in companions))
    evidence = [seg.strip() for seg in re.split(r"[。！？\n]", text) if seg.strip()][:3]
    return dict(origin=origin, dest=dest, start_date=parse_date_text(text, today),
                days=parse_days_text(text), budget=parse_budget_text(text),
                prefs=prefs[:3], pace=pace, avoid=avoid[:4], must_have=must[:4],
                companions=companions[:3], evidence=evidence, reason="",
                parsed_by="rules")


def parse_trip_intent(text, today=None):
    """对话式入口主函数：大模型优先，规则兜底；返回可直接回填表单的结构"""
    text = (text or "").strip()[:1500]
    today = today or datetime.now().date()
    ruled = parse_intent_rules(text, today)
    llm = llm_mod.llm_parse_intent(text, today)
    data = dict(ruled)
    if llm:
        # 城市与语义偏好：大模型更懂上下文
        for k in ("origin", "dest"):
            if llm.get(k):
                data[k] = llm[k]
        # 日期/天数/预算：规则解析优先（中文相对日期可复现、可校验），规则缺失才用大模型
        for k in ("start_date", "days", "budget"):
            if not data.get(k) and llm.get(k):
                data[k] = llm[k]
        if llm.get("pace") and data.get("pace") == "适中":
            data["pace"] = llm["pace"]
        for k, cap in (("prefs", 3), ("avoid", 4), ("must_have", 4), ("companions", 3)):
            merged = list(dict.fromkeys(list(data.get(k) or []) + list(llm.get(k) or [])))
            data[k] = merged[:cap]
        if llm.get("evidence"):
            data["evidence"] = llm["evidence"]
        data["parsed_by"] = "llm"
        data["reason"] = llm.get("reason") or ""
    assumed_days = not data.get("days")
    assumed_budget = not data.get("budget")
    data["days"] = data["days"] or 3
    data["budget"] = data["budget"] or 2000
    if not data["reason"]:
        bits = []
        if data["dest"]:
            bits.append("目的地" + data["dest"])
        if data["start_date"]:
            bits.append(data["start_date"] + "出发")
        if data["days"]:
            bits.append(f"{data['days']}天")
        if data["budget"]:
            bits.append(f"预算约{data['budget']}元")
        if data["prefs"]:
            bits.append("偏好" + "、".join(data["prefs"]))
        if data["companions"]:
            bits.append("同行：" + "、".join(data["companions"]))
        data["reason"] = ("从原文中识别到：" + "；".join(bits)) if bits else "原文中没有明确出行信息，请手动补充"
    missing = []
    if not data["dest"]:
        missing.append("目的地城市")
    if not data["start_date"]:
        missing.append("出发日期")
    if not data["origin"]:
        missing.append("出发城市")
    data["missing"] = missing
    data["assumed"] = [name for name, flag in
                       (("天数（默认3天）", assumed_days), ("预算（默认2000元）", assumed_budget)) if flag]
    return data
