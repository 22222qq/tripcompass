# -*- coding: utf-8 -*-
"""大模型环节：需求理解、解说词、行程追问、首页小精灵。

共同约束：大模型只做“理解”和“表达”，不产出景点与数字；
每个函数的异常路径都返回 None / 规则兜底，保证无 Key 也能跑。
"""

import json
import re
from datetime import datetime

import requests

from config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL

from .constants import ALLOWED_TYPES, CITY_COORDS, SHANXI_CITIES
from .kb import KnowledgeBase, is_shanxi, shanxi_spots

# 与 textparse 是双向依赖：模块级只导 llm，用到 textparse 时在函数内延迟导入，
# 否则「textparse 导入 llm、llm 导入 textparse」会成环。


def _requirement_by_rules(nl_text):
    """没有大模型 Key 时，把自由文本需求交给规则解析。

    竞品对比时常被问「不配 Key 是不是就只剩表单了」——不是：
    「紧凑一点 / 不想爬山 / 想看古镇」这类显式表达仍然会落到选点上，
    只是识别不了「预算再省点」这种需要语义推断的说法。
    """
    from .textparse import parse_intent_rules   # 延迟导入，避免循环依赖

    empty = dict(prefs=[], pace="适中", avoid=[], must_have=[], daily_hours=None,
                 budget_pct=None, reason="未识别到明确需求，按默认适中节奏编排",
                 llm_parsed=False)
    try:
        r = parse_intent_rules(nl_text)
    except Exception:
        return empty
    pace = r.get("pace") if r.get("pace") in ("轻松", "适中", "紧凑") else "适中"
    out = dict(prefs=list(r.get("prefs") or [])[:3], pace=pace,
               avoid=list(r.get("avoid") or [])[:4],
               must_have=list(r.get("must_have") or [])[:4],
               daily_hours=None, budget_pct=None,
               reason="离线规则解析：未配置大模型，按关键词理解需求", llm_parsed=False)
    if not (out["prefs"] or out["avoid"] or out["must_have"] or pace != "适中"):
        return empty
    return out


def llm_parse_requirement(nl_text):
    """
    把"带老人小孩，想看海，别太累，预算再省点"这类自然语言，
    解析为规则引擎可执行的结构化参数。LLM负责语义理解，规则负责执行，
    所有输出经白名单/范围校验，异常返回None由默认参数兜底。
    """
    default = dict(prefs=[], pace="适中", avoid=[], must_have=[],
                   daily_hours=None, budget_pct=None,
                   reason="未提供个性化需求，按默认适中节奏编排", llm_parsed=False)
    if not nl_text.strip():
        return default
    if not LLM_API_KEY:
        # 没有大模型 Key 时不能把这段需求直接丢掉：退回规则解析，
        # 至少「紧凑/轻松/不想爬山/想看古镇」这类显式表达仍然生效。
        return _requirement_by_rules(nl_text)
    prompt = f"""你是旅游需求解析器。把用户的自然语言出行需求解析为结构化参数。
严格输出JSON，不要输出任何多余内容：
{{"prefs":从["人文","山水","古镇"]中选0-3项,
"pace":"轻松"/"适中"/"紧凑"之一,
"avoid":短关键词数组(可选意图:费用/爬山/排队/古镇/博物馆等,≤4个),
"must_have":短关键词数组(如 海/博物馆/夜景/美食,≤4个),
"daily_hours":4到10的整数或null,
"budget_pct":-40到40的整数(希望省钱为负、宽裕为正)或null,
"reason":"一句话解释依据,≤40字"}}
规则：只依据用户原话推断；"带老人/小孩/不想太累"→pace="轻松"且avoid含"爬山"；
不确定的字段给空数组或null。用户需求：{nl_text[:300]}"""
    try:
        resp = requests.post(LLM_BASE_URL.rstrip("/") + "/chat/completions",
                             headers=dict(Authorization=f"Bearer {LLM_API_KEY}"),
                             json=dict(model=LLM_MODEL, temperature=0.0,
                                       messages=[dict(role="user", content=prompt)]),
                             timeout=30)
        content = resp.json()["choices"][0]["message"]["content"]
        content = re.sub(r"^```(json)?|```$", "", content.strip(), flags=re.M).strip()
        d = json.loads(content)
        # —— 白名单与范围校验 ——
        prefs = [p for p in d.get("prefs", []) if p in ALLOWED_TYPES][:3]
        pace = d.get("pace") if d.get("pace") in ("轻松", "适中", "紧凑") else "适中"
        avoid = [str(x).strip() for x in d.get("avoid", []) if str(x).strip()][:4]
        must = [str(x).strip() for x in d.get("must_have", []) if str(x).strip()][:4]
        dh = d.get("daily_hours")
        dh = max(4, min(10, int(dh))) if isinstance(dh, (int, float)) else None
        bp = d.get("budget_pct")
        bp = max(-40, min(40, int(bp))) if isinstance(bp, (int, float)) else None
        reason = str(d.get("reason", ""))[:60] or "已按个性化需求调整"
        return dict(prefs=prefs, pace=pace, avoid=avoid, must_have=must,
                    daily_hours=dh, budget_pct=bp, reason=reason, llm_parsed=True)
    except Exception:
        default["reason"] = "需求解析服务暂不可用，已按默认参数编排"
        return default


def validate_narrative(plans, plans_material, catalog=None):
    """校验大模型解说词（正向覆盖 + 反向白名单）。

    抽成独立函数是为了可被 eval/ 直接拿去做“注入幻觉”测试：
    构造一段夹带素材外景点的解说词，确认它会被拦下。
    校验不通过抛 AssertionError，由调用方降级为规则模板。
    """
    names = {s["name"] for m in plans_material["plans"] for d in m["days"] for s in d["spots"]}
    if catalog is None:
        try:
            catalog = {r["name"] for r in KnowledgeBase().all_spots() if r.get("name")}
        except Exception:
            catalog = set()
    # 剔除“本素材景点名的子串”造成的误伤（如素材有「平遥古城」，库里有「平遥古城墙」）
    catalog = {n for n in catalog if n not in names and not any(n in u for u in names)}
    assert len(plans) == len(plans_material["plans"]), "方案数量与素材不符"
    for p in plans:
        assert len(p["days"]) == len(plans_material["plans"][0]["days"]), "天数与素材不符"
        for pd in p["days"]:
            assert len(str(pd["narrative"])) <= 200, "解说词超长"
        text = p["summary"] + "".join(d["narrative"] for d in p["days"])
        bad = [n for n in names if n not in text]
        assert len(bad) < len(names) * 0.9, "解说词覆盖的素材景点过少"
        # 反向校验：剔除素材内景点名后，正文不应再出现知识库里的其它景点
        stripped = text
        for n in sorted(names, key=len, reverse=True):
            stripped = stripped.replace(n, "")
        foreign = [n for n in catalog if n not in names and n in stripped]
        assert not foreign, f"解说词出现素材外景点：{foreign[:3]}"
    return True


def llm_narrate(plans_material):
    if not LLM_API_KEY:
        return None
    prompt = f"""你是文旅行程编排助手。以下是经过业务规则校验的真实行程素材(JSON)：
{json.dumps(plans_material, ensure_ascii=False, default=str)}

【铁律】
1. 只能使用素材中出现的景点、门票、时长、美食、酒店信息，严禁新增、修改或编造任何景点与数据；
2. 每个方案写1段总介绍，每天写1段不超过120字的行程解说词；
3. 严禁出现素材中不存在的地名、店名、价格；不确定的内容直接省略；
4. 严格输出JSON：{{"plans":[{{"summary":"...","days":[{{"day":1,"narrative":"..."}}]}}]}}，plans数量为{len(plans_material['plans'])}。"""
    try:
        resp = requests.post(LLM_BASE_URL.rstrip("/") + "/chat/completions",
                             headers=dict(Authorization=f"Bearer {LLM_API_KEY}"),
                             json=dict(model=LLM_MODEL, temperature=0.3,
                                       messages=[dict(role="user", content=prompt)]),
                             timeout=60)
        content = resp.json()["choices"][0]["message"]["content"]
        content = re.sub(r"^```(json)?|```$", "", content.strip(), flags=re.M).strip()
        plans = json.loads(content)["plans"]
        validate_narrative(plans, plans_material)
        return plans
    except Exception:
        return None


def rule_narrative(option, dest, days):
    type_names = "、".join(sorted({s["spot_type"] for s in option["spots_all"]})) or "综合"
    summary = (f"本方案围绕{dest}的{type_names}类景点编排，共安排{len(option['spots_all'])}个景点，"
               f"门票合计{option['estimate']['tickets']}元，预估总花费约{option['estimate']['total']}元/人。")
    day_narratives = []
    for i, d in enumerate(option["days"]):
        if d.get("rest"):
            day_narratives.append("当天不安排景区行程，建议睡个懒觉、自由活动或逛吃当地美食街，为后续行程养精蓄锐。")
            continue
        names = "、".join(s["name"] for s in d["spots"])
        extra = f"，景点间陆路约{d['route_km']}公里" if d.get("route_km") else ""
        day_narratives.append(f"当天依次游览{names}{extra}，各点间建议打车或公共交通转场，合理安排午餐与休息。")
    return dict(summary=summary, days=[dict(day=i + 1, narrative=t) for i, t in enumerate(day_narratives)])


def answer_question(question, material):
    """
    用户对已生成行程追问。大模型只能依据material回答；
    未配置Key或校验失败→规则兜底。返回(回答文本, 来源标记)。
    """
    q = (question or "").strip()[:200]
    if not q:
        return "请输入你的问题～", "提示"
    if not LLM_API_KEY:
        return ("当前未配置大模型Key，暂时只能看到方案中的景点、门票、天气与预算信息；"
                "配置LLM_API_KEY后可回答行程细节追问。"), "规则兜底"
    other_cities = [c for c in CITY_COORDS if c not in material.get("dest", "")][:60]
    prompt = f"""你是行程助手，只能依据下面的行程素材回答用户问题。
【铁律】1.不得推荐素材以外的任何景点/餐厅/酒店；2.素材中没有的信息直接说"行程素材中暂无该信息"；
3.回答不超过200字，分点清晰；4.不要提价格以外的数字编造。
行程素材：
{json.dumps(material, ensure_ascii=False, default=str)[:6000]}
用户问题：{q}"""
    try:
        resp = requests.post(LLM_BASE_URL.rstrip("/") + "/chat/completions",
                             headers=dict(Authorization=f"Bearer {LLM_API_KEY}"),
                             json=dict(model=LLM_MODEL, temperature=0.2,
                                       messages=[dict(role="user", content=prompt)]),
                             timeout=45)
        text = resp.json()["choices"][0]["message"]["content"].strip()
        assert 5 <= len(text) <= 300
        # 防夹带：回答里出现其他城市名则判失败降级
        hit = [c for c in other_cities if c in text and c not in q]
        assert len(hit) <= 1
        return text, f"大模型回答({LLM_MODEL})·仅依据本次行程"
    except Exception:
        return "这个问题暂时无法从本次行程素材中确认，建议以景区官方公示信息为准。", "规则兜底"


def fairy_chat(message):
    """首页小精灵。只依据知识库素材回答，不编造景点、票价与酒店。"""
    q = (message or "").strip()[:200]
    if not q:
        return "我在的～想聊哪个城市，或者准备玩几天？", "提示"

    from .textparse import city_names            # 延迟导入，避免循环依赖

    kb = KnowledgeBase()
    hit = [c for c in city_names() if c in q]
    city = hit[0] if hit else ""
    if city and not is_shanxi(city):
        return (f"我现在专注山西周末短途，暂时不覆盖「{city}」。"
                f"山西可以去：{'、'.join(SHANXI_CITIES)}；"
                "比如大同古建、平遥晋商、壶口瀑布、太行山水。"), "范围提示"
    rows = kb.find_spots(city) if city else shanxi_spots(kb.all_spots())

    def brief(r):
        return f"{r['name']}（{r['spot_type']}·约{r['duration_hours']}小时·{r['ticket_desc']}）"

    if city:
        picks = rows[:6]
        intro = f"「{city}」的知识库里有 {len(rows)} 个景点，比如：" + "、".join(brief(r) for r in picks)
    else:
        toks = [t for t in re.split(r"[\s,，、/]+", q) if len(t) >= 2]
        for w in ("古镇", "山水", "人文", "海岛", "海边", "博物馆", "爬山", "美食", "亲子"):
            if w in q and w not in toks:
                toks.append(w)
        hits = [r for r in rows if any(
            t in (r["name"] + r["city"] + r["spot_type"] + r["history"]) for t in toks)] if toks else []
        if not hits:
            # 整句没有分词命中时，用景点名直接兜底（如「平遥古城门票多少」）
            hits = [r for r in rows if r["name"] in q]
        if not hits:
            hits = [r for r in rows if len(r["name"]) >= 3 and r["name"][:2] in q][:6]
        intro = ("和这个需求相关的景点有：" + "、".join(brief(r) for r in hits[:6])) if hits else ""

    if not LLM_API_KEY:
        if intro:
            return (intro + "。想让我排行程的话，把天数、预算和同行人告诉我；"
                    "也可以去「行程规划」页看主题线路。", "知识库检索(未配置大模型)")
        return ("我目前只熟悉山西知识库里的景点。可以说“大同玩两天”“平遥有哪些古城”，"
                "或者去「行程规划」页按城市自由规划。"), "规则兜底"

    prompt = f"""你是「行程罗盘」首页的小精灵，一位熟悉山西周末短途的旅行顾问。
【规则】1.只介绍下面素材里的景点，不编造素材外的景点、票价与酒店；
2.素材里写明的票价、时长必须直接给出数值，不要说“不确定”；素材确实没有的信息才说“这个我暂时不确定”；
3.不超过160字，语气亲切自然；
4.结尾用一句话引导用户去「行程规划」页看主题线路，或在规划页按城市自由规划；5.不代替用户下单或支付。
用户说：{q}
知识库素材：
{intro or "（没有检索到直接相关的景点）"}"""
    try:
        resp = requests.post(LLM_BASE_URL.rstrip("/") + "/chat/completions",
                             headers=dict(Authorization=f"Bearer {LLM_API_KEY}"),
                             json=dict(model=LLM_MODEL, temperature=0.4,
                                       messages=[dict(role="user", content=prompt)]),
                             timeout=45)
        text = resp.json()["choices"][0]["message"]["content"].strip()
        assert 5 <= len(text) <= 400
        # 防夹带：素材外的城市名出现过多则判失败，走规则兜底
        others = [c for c in CITY_COORDS if c not in q and c not in city][:60]
        assert len([c for c in others if c in text]) <= 1
        return text, f"大模型回答({LLM_MODEL})·已校验知识库"
    except Exception:
        if intro:
            return intro + "。想让我排行程的话，把天数、预算和同行人告诉我。", "规则兜底"
        return "我刚刚走神了，换个说法再问我一次，或者直接用上面的输入框生成行程。", "规则兜底"


def llm_parse_intent(text, today=None):
    """大模型意图理解；输出经白名单/格式校验，失败返回None由规则兜底"""
    from .textparse import _match_city          # 延迟导入，避免循环依赖

    if not LLM_API_KEY or len(text.strip()) < 6:
        return None
    today = today or datetime.now().date()
    prompt = f"""你是出行意图解析器。下面可能是用户粘贴的朋友群聊天记录、收藏的攻略或截图文字。
请从中提取一次出行的需求。严格输出JSON，不要任何多余内容：
{{"origin":"出发城市或空字符串","dest":"目的地城市或空字符串","start_date":"YYYY-MM-DD或空字符串",
"days":1到7的整数或null,"budget":整数(元/人)或null,
"prefs":从["人文","山水","古镇"]中选0-3项,"pace":"轻松"/"适中"/"紧凑",
"avoid":短关键词数组(≤4个,如 排队/费用/爬山),"must_have":短关键词数组(≤4个,如 海/夜景/博物馆/美食),
"companions":["老人","小孩","情侣","朋友"]中出现的项,
"evidence":["原文中支撑判断的短句,1-3条,每条≤30字"],
"reason":"一句话说明你怎么理解这次出行,≤50字"}}
规则：只依据原文，原文没提到的城市和日期必须留空，禁止猜测；今天是{today}。
原文：
{text[:1200]}"""
    try:
        resp = requests.post(LLM_BASE_URL.rstrip("/") + "/chat/completions",
                             headers=dict(Authorization=f"Bearer {LLM_API_KEY}"),
                             json=dict(model=LLM_MODEL, temperature=0.0,
                                       messages=[dict(role="user", content=prompt)]),
                             timeout=30)
        content = resp.json()["choices"][0]["message"]["content"]
        content = re.sub(r"^```(json)?|```$", "", content.strip(), flags=re.M).strip()
        d = json.loads(content)
        sd = str(d.get("start_date") or "")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", sd):
            sd = ""
        else:
            try:
                datetime.strptime(sd, "%Y-%m-%d")
            except ValueError:
                sd = ""
        days = d.get("days")
        days = max(1, min(7, int(days))) if isinstance(days, (int, float)) else None
        budget = d.get("budget")
        budget = int(budget) if isinstance(budget, (int, float)) and 200 <= budget <= 50000 else None
        pace = d.get("pace") if d.get("pace") in ("轻松", "适中", "紧凑") else None
        return dict(
            origin=_match_city(d.get("origin", "")), dest=_match_city(d.get("dest", "")),
            start_date=sd, days=days, budget=budget,
            prefs=[p for p in d.get("prefs", []) if p in ALLOWED_TYPES][:3], pace=pace,
            avoid=[str(x)[:8] for x in d.get("avoid", []) if str(x).strip()][:4],
            must_have=[str(x)[:8] for x in d.get("must_have", []) if str(x).strip()][:4],
            companions=[str(x)[:6] for x in d.get("companions", []) if str(x).strip()][:3],
            evidence=[str(x)[:40] for x in d.get("evidence", []) if str(x).strip()][:3],
            reason=str(d.get("reason", ""))[:60])
    except Exception:
        return None
