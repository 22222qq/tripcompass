# -*- coding: utf-8 -*-
"""
====================================================================
行程罗盘 —— Flask Web 层（参赛版）
====================================================================
页面路由：
  GET  /                     对话式入口（粘贴聊天/收藏文本 + 表单兜底）
  GET  /spots                景点知识库浏览
  POST /plan                 生成行程（表单/意图解析结果均可）
  GET  /trip/<token>         行程页（?edit=1 为可编辑，默认只读分享）
  GET  /trip/<token>/calendar.ics  导出日历
  POST /trip/<token>/apply   采纳/保留替代方案、模拟变化
  POST /ask                  对当前行程追问
接口：
  POST /api/intent           聊天文本 → 结构化出行需求
  POST /api/fairy            首页小精灵对话（仅依据知识库）
  POST /api/prefs            保存长期偏好（需显式同意）
  POST /memory/clear         清除本机偏好记忆
====================================================================
"""
import os
import re
import sys
import threading
import uuid
import webbrowser
from datetime import date, datetime, timedelta
from functools import wraps
from urllib.parse import quote

from flask import (Flask, Response, flash, g, jsonify, redirect,
                   render_template, request, send_from_directory, session, url_for)

import config
import store
from agent import (SHANXI_CITIES, WEEK_CN, KnowledgeBase, answer_question,
                   apply_spot_change, booking_summary, build_alerts, build_brief,
                   build_brief_ics, build_bookings, build_demo_alert, build_ics,
                   clean_name, collab_summary, collab_upsert, fairy_chat,
                   generate_plans, parse_trip_intent, settle, shanxi_spots)
from guide_data import FOODS, MAP_THEMES, PLAN_CITIES, PRODUCTS, ROUTE_LINES
from tripcompass import ratelimit
from tripcompass.collab import DATE_SPAN
from tripcompass.orders import (KINDS as ORDER_KINDS, MAX_ORDERS, STATUS as ORDER_STATUS,
                                clean_row as clean_order, normalize as normalize_orders,
                                order_summary)
from tripcompass.vision import read_image

app = Flask(__name__)
app.secret_key = os.environ.get("TC_SECRET_KEY", "travel-compass-2026")

# 追问用：行程素材的服务端临时缓存（内存字典，自动淘汰）
PLAN_CACHE = {}
PLAN_CACHE_MAX = 100


def stash_material(result):
    """把行程素材压缩后存入内存，供/ask追问；返回plan_id"""
    pid = uuid.uuid4().hex
    material = dict(
        dest=result["meta"]["dest"],
        dates=result["dates"],
        weather=result["weather"],
        plans=[dict(
            name=p["name"], total=p["estimate"]["total"],
            days=[dict(day=i + 1, spots=[
                dict(name=s["name"], ticket=s["ticket_desc"], hours=s["duration_hours"],
                     type=s["spot_type"], food=(s["food"] or "")[:150],
                     transport=s["transport"], hotel=(s["hotel"] or "")[:120],
                     history=(s["history"] or "")[:150])
                for s in d["spots"]]) for i, d in enumerate(p["days"])])
            for p in result["plans"]])
    PLAN_CACHE[pid] = material
    if len(PLAN_CACHE) > PLAN_CACHE_MAX:
        for old in list(PLAN_CACHE)[:20]:
            PLAN_CACHE.pop(old, None)
    return pid


# ---------------- 浏览器匿名ID（仅用于本机偏好记忆，不含身份信息） ----------------
@app.before_request
def _identify():
    uid = request.cookies.get("tc_uid", "")
    ok = len(uid) == 32 and all(c in "0123456789abcdef" for c in uid)
    g.new_uid = None
    if not ok:
        uid = uuid.uuid4().hex
        g.new_uid = uid
    g.uid = uid


@app.after_request
def _persist_uid(resp):
    if getattr(g, "new_uid", None):
        resp.set_cookie("tc_uid", g.new_uid, max_age=31536000,
                        httponly=True, samesite="Lax", secure=request.is_secure)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return resp


def _is_owner(result, token):
    """是否有权修改这份行程：以存档里的 owner 为准。
    旧存档没有 owner 时，只有本浏览器生成过的那个 token 才视为主人。"""
    owner = result.get("owner")
    if owner:
        return owner == g.uid
    return bool(token) and session.get("token") == token


def _collab_dates(result):
    """协商窗口：出发日前后各 7 天，共 15 个候选日期。
    固定窗口而不是「随便选」，是因为同行人真正要协商的是「提前还是推后出发」，
    不是重新选一个目的地。"""
    try:
        start = datetime.strptime(result["meta"]["start_date"], "%Y-%m-%d").date()
    except (KeyError, ValueError):
        return []
    return [(start + timedelta(days=i)).isoformat() for i in range(-DATE_SPAN, DATE_SPAN + 1)]


def _date_labels(dates):
    """候选日期的中文标签，放在服务端算，模板里就不用做日期格式化。"""
    labels = {}
    for iso in dates or []:
        try:
            dt = datetime.strptime(iso, "%Y-%m-%d")
        except (TypeError, ValueError):
            continue
        labels[iso] = f"{dt.month}月{dt.day}日 {WEEK_CN[dt.weekday()]}"
    return labels


def _people(result):
    try:
        return max(1, min(int(result["meta"].get("people") or 1), 20))
    except (TypeError, ValueError):
        return 1


def _collab_view(result, token):
    """协同状态：同行人参与情况 + 每个方案的票数。只读汇总，
    是否改期/改方案仍由主人决定——AI 不能替一群人拍板。"""
    data = store.load_collab(token)
    allowed = _collab_dates(result)
    names = {p["key"]: p["name"] for p in result["plans"]}
    return collab_summary(data.get("members"), allowed, names), data


# ---------------- 接口限流 ----------------
def _client_ip():
    """取客户端 IP。只有显式声明部署在反向代理后面时才信任 X-Forwarded-For，
    否则任何客户端都能伪造这个头来绕过限流。"""
    ip = request.remote_addr or "0.0.0.0"
    if config.TRUST_PROXY:
        xff = request.headers.get("X-Forwarded-For", "")
        if xff:
            ip = xff.split(",")[0].strip() or ip
    return ip


def rate_limited(kind, form=False):
    """给会消耗大模型额度 / CPU 的接口加限流。
    接口类返回 429 + Retry-After；表单类（/plan）回到规划页并提示。
    限制逻辑在 tripcompass/ratelimit.py，此处只负责取维度与出响应。"""
    def deco(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not config.RATE_LIMIT_ENABLED:
                return view(*args, **kwargs)
            verdict = ratelimit.hit(kind, _client_ip(), getattr(g, "uid", ""))
            if verdict.ok:
                return view(*args, **kwargs)
            tip = f"操作有点频繁，请等 {verdict.retry_after} 秒再试。"
            if form:
                flash(tip, "error")
                return redirect(url_for("planner"))
            resp = jsonify(ok=False, error=tip, retry_after=verdict.retry_after)
            resp.status_code = 429
            resp.headers["Retry-After"] = str(verdict.retry_after)
            return resp
        return wrapper
    return deco


@app.route("/")
def index():
    # 首页：整屏海报，不承载表单；规划入口在 /planner
    return render_template("index.html", active="index")


@app.route("/planner")
def planner():
    return render_template("planner.html", cities=list(SHANXI_CITIES), active="planner",
                           memory=store.get_prefs(g.uid),
                           tomorrow=(date.today() + timedelta(days=1)).isoformat(),
                           origin=(request.args.get("origin") or "").strip()[:12],
                           dest=(request.args.get("dest") or "").strip()[:12],
                           days=request.args.get("days", type=int),
                           budget=request.args.get("budget", type=int))


@app.route("/food")
def food():
    order = {c: i for i, c in enumerate(SHANXI_CITIES)}
    cities = sorted({f["city"] for f in FOODS}, key=lambda c: order.get(c, 99))
    city_counts = {c: sum(1 for f in FOODS if f["city"] == c) for c in cities}
    return render_template("food.html", foods=FOODS, cities=cities,
                           city_counts=city_counts, active="food",
                           map_meta=MAP_THEMES["food"])


@app.route("/products")
def products():
    order = {c: i for i, c in enumerate(SHANXI_CITIES)}
    cities = sorted({p["city"] for p in PRODUCTS}, key=lambda c: order.get(c, 99))
    city_counts = {c: sum(1 for p in PRODUCTS if p["city"] == c) for c in cities}
    return render_template("products.html", products=PRODUCTS, cities=cities,
                           city_counts=city_counts, active="products",
                           map_meta=MAP_THEMES["product"])


@app.route("/routes")
def routes():
    towns = []
    for r in shanxi_spots(KnowledgeBase().all_spots()):
        name = r["name"]
        if r.get("spot_type") == "古镇" or "古城" in name or "大院" in name:
            t = dict(r)
            t["city_short"] = re.sub(r"[（(].*?[)）]", "", r.get("city") or "")
            towns.append(t)
    towns.sort(key=lambda x: (0 if x["name"] == "平遥古城" else 1,
                              x["city_short"], x["name"]))
    return render_template("routes.html", towns=towns, route_lines=ROUTE_LINES,
                           plan_cities=PLAN_CITIES,
                           tomorrow=(date.today() + timedelta(days=1)).isoformat(),
                           active="routes")


@app.route("/spots")
def spots():
    # 只展示山西景点，外省数据保留在离线库中作为后续扩展
    all_rows = shanxi_spots(KnowledgeBase().all_spots())
    # 默认按景区评分从高到低（与页面文案一致），评分相同按名称
    all_rows.sort(key=lambda r: (-float(r.get("rating") or 0), r["name"]))
    q = (request.args.get("q") or "").strip()[:40]
    rows = all_rows
    if q:
        keywords = [k.lower() for k in re.split(r"[\s,，、/]+", q) if k]
        # 景点名/城市命中权重最高，简介里的顺带提及排在后面
        fields = (("name", 5), ("city", 4), ("heritage_tag", 3), ("spot_type", 2), ("best_season", 1),
                  ("ticket_desc", 1), ("history", 1), ("food", 1), ("heritage_info", 1),
                  ("heritage_desc", 1),
                  ("transport", 1), ("hotel", 1))

        def hits(r):
            total = 0
            for name, weight in fields:
                blob = str(r.get(name) or "").lower()
                total += weight * sum(1 for k in keywords if k in blob)
            return total

        scored = [(hits(r), i, r) for i, r in enumerate(all_rows)]
        rows = [r for s, _, r in sorted(scored, key=lambda x: (-x[0], x[1])) if s > 0]
        direct = sum(1 for r in rows
                     if any(k in str(r.get("city") or "").lower()
                            or k in str(r.get("name") or "").lower() for k in keywords))
        note = ("前 %d 条为城市/景点名直接命中，其余是简介中提到该词的景点" % direct
                if 0 < direct < len(rows) else "")
    else:
        note = ""
    city_counts = {c: 0 for c in SHANXI_CITIES}
    for r in all_rows:
        city = re.sub(r"[（(].*?[)）]", "", r.get("city") or "")
        if city in city_counts:
            city_counts[city] += 1
    return render_template("spots.html", rows=rows, total=len(all_rows),
                           q=q, note=note, active="spots",
                           cities=list(SHANXI_CITIES), city_counts=city_counts,
                           map_meta=MAP_THEMES["spot"])


@app.route("/api/intent", methods=["POST"])
@rate_limited("intent")
def api_intent():
    data = request.get_json(silent=True) or request.form
    text = (data.get("text") or "").strip()
    if len(text) < 4:
        return jsonify(ok=False, error="再多贴几句吧，比如「下周末想去大同玩两天，预算800」")
    intent = parse_trip_intent(text)
    return jsonify(ok=True, intent=intent)


@app.route("/api/fairy", methods=["POST"])
@rate_limited("fairy")
def api_fairy():
    data = request.get_json(silent=True) or request.form
    reply, source = fairy_chat(data.get("message", ""))
    return jsonify(reply=reply, source=source)


@app.route("/api/inspiration", methods=["POST"])
@rate_limited("vision")
def api_inspiration():
    """截图灵感：从攻略图/聊天截图中提取城市、天数、预算、偏好。
    只做读图与提取，字段留空就留空，最终仍由用户确认后生成。
    未配 Key 或识别失败时，明确返回原因并提示改用文字。"""
    upload = request.files.get("image")
    if not upload or not upload.filename:
        return jsonify(ok=False, error="没有收到图片，请重新选择一张截图。")
    parsed, err = read_image(upload.read(), (upload.mimetype or "").lower())
    if err:
        return jsonify(ok=False, error=err)
    if not parsed.get("travel"):
        return jsonify(ok=False, error="这张图里没有读出旅行信息（可能不相关或太模糊），"
                                       "换一张攻略/聊天截图，或直接用文字描述。")
    if not any((parsed["dest"], parsed["days"], parsed["budget"], parsed["prefs"])):
        return jsonify(ok=False, error="这张图里没读出具体的城市/天数/预算，换一张或直接用文字描述。")
    return jsonify(ok=True, intent=parsed)


@app.route("/plan", methods=["POST"])
@rate_limited("plan", form=True)
def plan():
    origin = request.form.get("origin", "").strip()
    dest = request.form.get("dest", "").strip()
    start_date = request.form.get("start_date", "").strip()
    days = request.form.get("days", "3", type=int)
    budget = request.form.get("budget", 2000, type=int)
    people = max(1, min(request.form.get("people", 1, type=int) or 1, 10))
    prefs = request.form.getlist("prefs")
    nl_requirement = request.form.get("nl_requirement", "").strip()

    if not origin or not dest:
        flash("请填写出发城市和目的地城市", "error")
        return redirect(url_for("planner"))
    if not start_date:
        start_date = (date.today() + timedelta(days=1)).isoformat()
    try:
        datetime.strptime(start_date, "%Y-%m-%d")
    except ValueError:
        flash("出发日期格式不正确，请重新选择", "error")
        return redirect(url_for("planner"))
    if days < 1 or days > 7:
        flash("出行天数需在1~7天之间", "error")
        return redirect(url_for("planner"))
    if budget <= 0:
        flash("总预算需大于0", "error")
        return redirect(url_for("planner"))

    # 长期偏好：只有用户本次勾选“沿用”才参与，且随时可清除
    memory = None
    if request.form.get("use_memory") == "1":
        saved = store.get_prefs(g.uid)
        if saved:
            memory = saved

    result = generate_plans(origin, dest, start_date, days, budget, prefs,
                            nl_requirement, memory=memory)
    if result.get("error"):
        flash(result["error"], "error")
        return redirect(url_for("planner"))

    token = store.new_token()
    result["owner"] = g.uid          # 只有创建者能编辑，分享链接默认只读
    result["meta"]["people"] = people   # 人数只影响合计与分摊，不改人均预算口径
    result.setdefault("expenses", [])
    store.save_plan(token, result)
    session["plan_id"] = stash_material(result)
    session["token"] = token         # 兼容旧存档：同浏览器可认领自己生成的行程

    # 用户主动勾选“记住这次偏好”才保存，属于显式同意
    if request.form.get("remember") == "1":
        companions = [x for x in request.form.get("companions", "").split(",") if x]
        store.save_prefs(g.uid, dict(
            prefs=result["meta"].get("prefs") or [],
            pace=result["meta"].get("pace") or "适中",
            companions=companions[:3],
            summary=f"{origin}→{dest}"))
        flash("已记住本次偏好，下次规划会自动带上；只存本机，可在首页一键清除。", "ok")

    return redirect(url_for("trip", token=token, edit=1))


@app.route("/trip/<token>")
def trip(token):
    result = store.load_plan(token)
    if not result:
        flash("该行程不存在或已过期，请重新生成。", "error")
        return redirect(url_for("index"))
    editable = _is_owner(result, token) and request.args.get("edit") == "1"
    bookings = [dict(rows=build_bookings(p, result.get("bookings")))
                for p in result["plans"]]
    for b in bookings:
        b["summary"] = booking_summary(b["rows"])
    csum, _ = _collab_view(result, token)
    order_rows = normalize_orders(result.get("orders"))
    return render_template("result.html", result=result, active="plan", token=token,
                           editable=editable, tdt_key=config.TDT_KEY,
                           people=_people(result),
                           split=settle(_people(result), result.get("expenses")),
                           bookings=bookings, collab=csum,
                           orders=order_rows,
                           order_sum=order_summary(order_rows, _people(result)),
                           order_kinds=ORDER_KINDS, order_statuses=ORDER_STATUS,
                           order_max=MAX_ORDERS,
                           share_url=url_for("trip", token=token, _external=True),
                           collab_url=url_for("trip_collab", token=token, _external=True))


@app.route("/trip/<token>/brief")
def trip_brief(token):
    """出发播报页：手机打开即看「今天该去哪、天气怎样、要办什么」。
    与结果页共用同一份存档，不重新规划，也不改任何数据。"""
    result = store.load_plan(token)
    if not result:
        flash("该行程不存在或已过期，请重新生成。", "error")
        return redirect(url_for("index"))
    pi = request.args.get("plan", 0, type=int)
    pi = max(0, min(pi, len(result["plans"]) - 1))
    brief = build_brief(result, pi)
    return render_template("brief.html", result=result, brief=brief, token=token,
                           plan_index=pi, active="plan")


@app.route("/trip/<token>/brief.ics")
def trip_brief_calendar(token):
    """把出发播报写进日历（每天 07:30 提前 5 分钟提醒）。
    这是唯一不需要用户授权推送、又能真的在手机上响的通道。"""
    result = store.load_plan(token)
    if not result:
        return redirect(url_for("index"))
    pi = request.args.get("plan", 0, type=int)
    pi = max(0, min(pi, len(result["plans"]) - 1))
    ics = build_brief_ics(result, token, pi)
    resp = Response(ics, mimetype="text/calendar; charset=utf-8")
    resp.headers["Content-Disposition"] = (
        "attachment; filename=trip-brief.ics; filename*=UTF-8''" + quote("行程播报-每日提醒.ics"))
    return resp


@app.route("/trip/<token>/calendar.ics")
def trip_calendar(token):
    result = store.load_plan(token)
    if not result:
        return redirect(url_for("index"))
    pi = request.args.get("plan", 0, type=int)
    pi = max(0, min(pi, len(result["plans"]) - 1))
    ics = build_ics(result, pi, token)
    filename = f"行程罗盘-{result['meta']['dest']}-{result['meta']['days']}天.ics"
    resp = Response(ics, mimetype="text/calendar; charset=utf-8")
    resp.headers["Content-Disposition"] = (
        "attachment; filename=trip-compass.ics; filename*=UTF-8''" + quote(filename))
    return resp


@app.route("/trip/<token>/apply", methods=["POST"])
def trip_apply(token):
    result = store.load_plan(token)
    if not result:
        flash("该行程不存在或已过期，请重新生成。", "error")
        return redirect(url_for("index"))
    if not _is_owner(result, token):
        flash("这是只读分享链接，只有行程主人可以修改。", "error")
        return redirect(url_for("trip", token=token))
    pi = request.form.get("plan_index", 0, type=int)
    if not (0 <= pi < len(result["plans"])):
        flash("方案序号无效", "error")
        return redirect(url_for("trip", token=token, edit=1))
    plan = result["plans"][pi]
    action = request.form.get("action", "")
    all_spots = KnowledgeBase().find_spots(result["meta"]["dest"])

    # 演示用：模拟出发前天气突变，验证主动提醒闭环
    if action == "simulate":
        if not any(a["id"] == "sim-rain" for a in plan.get("alerts", [])):
            alert = build_demo_alert(plan, result, all_spots)
            if alert:
                plan.setdefault("alerts", []).insert(0, alert)
                result["meta"]["alert_total"] = sum(len(p.get("alerts", [])) for p in result["plans"])
                store.save_plan(token, result)
        return redirect(url_for("trip", token=token, edit=1))

    alert_id = request.form.get("alert_id", "")
    alert = next((a for a in plan.get("alerts", []) if a["id"] == alert_id), None)
    if not alert:
        flash("该提醒已处理或不存在。", "error")
        return redirect(url_for("trip", token=token, edit=1))

    if action == "keep":
        result.setdefault("dismissed", []).append(alert_id)
        plan["alerts"] = [a for a in plan["alerts"] if a["id"] != alert_id]
        result.setdefault("changes", []).append(dict(
            time=datetime.now().strftime("%m-%d %H:%M"),
            text=f"{alert['title']}：已确认保留原计划"))
        result["meta"]["alert_total"] = sum(len(p.get("alerts", [])) for p in result["plans"])
        store.save_plan(token, result)
        flash("已保留原计划，系统不再重复提示。", "ok")
        return redirect(url_for("trip", token=token, edit=1))

    oi = request.form.get("option_index", -1, type=int)
    opts = alert.get("options") or []
    if oi < 0 or oi >= len(opts) or not opts[oi].get("spot"):
        flash("请选择有效的替代景点。", "error")
        return redirect(url_for("trip", token=token, edit=1))
    opt = opts[oi]
    target = opt.get("target") or (alert.get("affected") or [""])[0]
    apply_spot_change(result, pi, alert["day"] - 1, target, opt["spot"])
    # 替换后按“当天是否仍有风险景点”重算，而不是按 id 过滤：
    # 同一天的新提醒 id 与旧提醒相同（都是 w1），按 id 过滤会把剩余风险一起丢掉。
    plan["alerts"] = build_alerts(plan, result, all_spots, result.get("dismissed"))
    result["meta"]["alert_total"] = sum(len(p.get("alerts", [])) for p in result["plans"])
    store.save_plan(token, result)
    flash(f"已按你的确认替换：{target} → {opt['name']}，路线、预算与出行清单已重算。", "ok")
    return redirect(url_for("trip", token=token, edit=1))


@app.route("/trip/<token>/expense", methods=["POST"])
def trip_expense(token):
    """垫付记账：只记已经花出去的钱，不替用户预分账。
    结算在 tripcompass/split.py 里算，这里只负责增减记录。"""
    result = store.load_plan(token)
    if not result:
        flash("该行程不存在或已过期，请重新生成。", "error")
        return redirect(url_for("index"))
    if not _is_owner(result, token):
        flash("这是只读分享链接，记账只有行程主人可以做。", "error")
        return redirect(url_for("trip", token=token))

    rows = list(result.get("expenses") or [])
    if request.form.get("action") == "del":
        rid = request.form.get("id", "")
        result["expenses"] = [e for e in rows if e.get("id") != rid]
        store.save_plan(token, result)
        flash("已删除这笔垫付记录。", "ok")
        return redirect(url_for("trip", token=token, edit=1))

    who = (request.form.get("who") or "").strip()[:12]
    what = (request.form.get("what") or "").strip()[:20]
    amount = request.form.get("amount", 0, type=float)
    if not who or not amount or amount <= 0:
        flash("请填写「谁垫付」「垫了什么」和大于 0 的金额。", "error")
        return redirect(url_for("trip", token=token, edit=1))
    if len(rows) >= 30:
        flash("垫付记录最多 30 条，先把已报销的删掉吧。", "error")
        return redirect(url_for("trip", token=token, edit=1))
    rows.append(dict(id=uuid.uuid4().hex[:8], who=who, what=what or "未说明",
                     amount=round(amount, 2),
                     at=datetime.now().strftime("%m-%d %H:%M")))
    result["expenses"] = rows
    store.save_plan(token, result)
    flash(f"已记录：{who} 垫付 ¥{amount:.0f}（{what or '未说明'}），结算已更新。", "ok")
    return redirect(url_for("trip", token=token, edit=1))


@app.route("/trip/<token>/booking", methods=["POST"])
def trip_booking(token):
    """预约状态回填。不做票务直连，只把「约没约」记下来，
    让播报和变更提醒能读到真实状态，而不是每天重复喊「记得预约」。"""
    result = store.load_plan(token)
    if not result:
        flash("该行程不存在或已过期，请重新生成。", "error")
        return redirect(url_for("index"))
    if not _is_owner(result, token):
        flash("这是只读分享链接，预约状态只有行程主人可以改。", "error")
        return redirect(url_for("trip", token=token))
    name = (request.form.get("name") or "").strip()[:40]
    state = request.form.get("state", "")
    if not name or state not in ("todo", "booked", "free"):
        flash("预约状态无效。", "error")
        return redirect(url_for("trip", token=token, edit=1))
    bookings = dict(result.get("bookings") or {})
    bookings[name] = dict(state=state, at=datetime.now().strftime("%m-%d %H:%M"))
    result["bookings"] = bookings
    store.save_plan(token, result)
    label = {"todo": "待预约", "booked": "已预约", "free": "无需预约"}[state]
    flash(f"「{name}」已标记为{label}。", "ok")
    return redirect(url_for("trip", token=token, edit=1))


@app.route("/trip/<token>/orders", methods=["POST"])
def trip_orders(token):
    """订单台账：用户在别处订完票/房，回来记一笔，出发前好核对凭证。
    不接购票接口、不做支付与退订，只保存用户自己填的信息。"""
    result = store.load_plan(token)
    if not result:
        flash("该行程不存在或已过期，请重新生成。", "error")
        return redirect(url_for("index"))
    if not _is_owner(result, token):
        flash("这是只读分享链接，订单只有行程主人可以记录。", "error")
        return redirect(url_for("trip", token=token))

    rows = normalize_orders(result.get("orders"))
    action = request.form.get("action") or "add"

    if action == "del":
        oid = request.form.get("id", "")
        result["orders"] = [r for r in rows if r["id"] != oid]
        store.save_plan(token, result)
        flash("已删除这条订单记录。", "ok")
        return redirect(url_for("trip", token=token, edit=1))

    if action == "status":
        oid = request.form.get("id", "")
        new_status = request.form.get("status", "")
        if new_status not in ORDER_STATUS:
            flash("订单状态无效。", "error")
            return redirect(url_for("trip", token=token, edit=1))
        for r in rows:
            if r["id"] == oid:
                r["status"] = new_status
                r["status_text"] = ORDER_STATUS[new_status]
        result["orders"] = rows
        store.save_plan(token, result)
        flash(f"已标记为{ORDER_STATUS[new_status]}。", "ok")
        return redirect(url_for("trip", token=token, edit=1))

    if len(rows) >= MAX_ORDERS:
        flash(f"订单最多记 {MAX_ORDERS} 笔，先删掉已退的。", "error")
        return redirect(url_for("trip", token=token, edit=1))

    row = clean_order(dict(
        id=uuid.uuid4().hex[:8],
        kind=request.form.get("kind"),
        name=request.form.get("name"),
        when=request.form.get("when"),
        code=request.form.get("code"),
        amount=request.form.get("amount", 0, type=float),
        status=request.form.get("status") or "booked",
        at=datetime.now().strftime("%m-%d %H:%M")))
    if not row:
        flash("请至少填写订单名称。", "error")
        return redirect(url_for("trip", token=token, edit=1))
    rows.append(row)
    result["orders"] = rows
    store.save_plan(token, result)
    flash(f"已记录：{row['kind_text']}「{row['name']}」¥{row['amount']:.0f}", "ok")
    return redirect(url_for("trip", token=token, edit=1))


@app.route("/trip/<token>/collab", methods=["GET", "POST"])
def trip_collab(token):
    """同行人协商页：填昵称 → 勾能出发的日期 → 投一个方案。
    这里刻意没有「直接改行程」的入口：收集意见与做决定是两件事。"""
    result = store.load_plan(token)
    if not result:
        flash("该行程不存在或已过期，请重新生成。", "error")
        return redirect(url_for("index"))
    allowed = _collab_dates(result)
    data = store.load_collab(token)
    names = {p["key"]: p["name"] for p in result["plans"]}

    if request.method == "POST":
        raw_name = clean_name(request.form.get("name"))
        existing = data.get("members") or {}
        if not raw_name:
            flash("请先填一个昵称（最多 12 个字）。", "error")
        elif raw_name not in existing and len(existing) >= 20:
            flash("参与人数已达上限（20 人），请让行程主人新建一个分享链接。", "error")
        else:
            members = collab_upsert(existing, raw_name, request.form.getlist("dates"),
                                    request.form.get("vote"), allowed,
                                    datetime.now().strftime("%m-%d %H:%M"))
            store.save_collab(token, dict(data, members=members))
            flash("已提交：你的可出行日期和投票都记下了，行程主人能看到汇总。", "ok")
        return redirect(url_for("trip_collab", token=token))

    csum = collab_summary(data.get("members"), allowed, names)
    return render_template("collab.html", result=result, token=token, active="plan",
                           dates=allowed, date_labels=_date_labels(allowed),
                           summary=csum, plans=result["plans"],
                           updated_at=data.get("updated_at") or "",)


@app.route("/manifest.webmanifest")
def webmanifest():
    resp = send_from_directory(config.BASE_DIR, "static/manifest.webmanifest",
                               mimetype="application/manifest+json")
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


@app.route("/sw.js")
def service_worker():
    """Service Worker 必须从站点根路径提供，否则它的作用域被限制在 /static/ 下，
    无法接管页面导航请求。"""
    resp = send_from_directory(config.BASE_DIR, "static/sw.js",
                               mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/offline")
def offline():
    return render_template("offline.html", active="")


@app.route("/ask", methods=["POST"])
@rate_limited("ask")
def ask():
    """对当前行程追问：入参JSON {question}，返回 {answer, source}"""
    pid = session.get("plan_id")
    material = PLAN_CACHE.get(pid) if pid else None
    if not material:
        return jsonify(answer="行程已过期，请重新生成方案后再提问。", source="提示"), 200
    data = request.get_json(silent=True) or {}
    answer, source = answer_question(data.get("question", ""), material)
    return jsonify(answer=answer, source=source)


@app.route("/api/prefs", methods=["POST"])
def api_prefs():
    data = request.get_json(silent=True) or request.form
    if data.get("consent") not in (True, 1, "1", "true", "on"):
        return jsonify(ok=False, error="需要你明确同意后才能保存偏好"), 400
    prefs = [p for p in (data.get("prefs") or []) if p in ("人文", "山水", "古镇")][:3]
    store.save_prefs(g.uid, dict(
        prefs=prefs, pace=data.get("pace") or "适中",
        companions=data.get("companions") or [], consent=True))
    return jsonify(ok=True, saved=store.get_prefs(g.uid))


@app.route("/memory/clear", methods=["POST"])
def memory_clear():
    store.delete_prefs(g.uid)
    flash("已清除本机保存的偏好记忆。", "ok")
    return redirect(url_for("planner"))


if __name__ == "__main__":
    print("=" * 60)
    print("行程罗盘启动中...")
    print(f"  本机访问:   http://127.0.0.1:{config.PORT}")
    print(f"  局域网访问: http://<本机IP>:{config.PORT}（手机连同一WiFi）")
    print(f"  数据库: {'已配置密码,MySQL优先' if config.DB_ENABLED else '未配置密码,使用本地CSV离线库'}")
    print(f"  大模型: {config.LLM_MODEL if config.LLM_API_KEY else '未配置Key,全部规则降级（功能仍完整可用）'}")
    print(f"  高德Key: {'已配置' if config.AMAP_KEY else '未配置,使用内置坐标缓存'}")
    print(f"  接口限流: {'已开启' if config.RATE_LIMIT_ENABLED else '已关闭(TC_RATE_LIMIT=0)'}")
    print("  关闭本窗口即停止服务" if "--open" in sys.argv else "  按 Ctrl+C 停止服务")
    print("=" * 60, flush=True)
    if "--open" in sys.argv:
        url = f"http://127.0.0.1:{config.PORT}/"
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    try:
        from waitress import serve
        serve(app, host=config.HOST, port=config.PORT, threads=8)
    except ImportError:
        print("未安装 waitress（pip install waitress），回退到Flask内置服务器...")
        app.run(host=config.HOST, port=config.PORT, debug=False, threaded=True)
