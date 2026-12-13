# -*- coding: utf-8 -*-
"""出发前后的主动播报：把存档里的行程按「今天」切片，生成一条能直接推送的简报。

三件事刻意不做：
1. 不联网 —— 不复算天气、不调地图、不调大模型。行程生成时已经把天气与风险
   落进存档，这里只做读取与切片，所以能在任何时间点、任何机器上重跑一遍；
2. 不发送 —— 这里只产出文案，发到哪（文件/日历/邮件）由 notify.py 决定，
   以后接短信或企业微信也不用改规划逻辑；
3. 不改行程 —— 播报是只读的。要改行程，仍然是用户在网页上确认后，
   由 /trip/<token>/apply 执行。这样「AI 主动提醒」不会变成「AI 偷偷改计划」。
"""

from datetime import date, datetime, timedelta

from .booking import build_bookings
from .constants import WEEK_CN


def _parse_date(text):
    try:
        return datetime.strptime(str(text or ""), "%Y-%m-%d").date()
    except ValueError:
        return None


def _money(value):
    try:
        return "¥%d" % int(value)
    except (TypeError, ValueError):
        return "¥—"


def _weather_line(w):
    """天气只做描述，不做判断——是否需要换景点由 alerts 决定。"""
    if not w:
        return ""
    icon = w.get("icon") or ""
    text = w.get("text") or ""
    if w.get("tmin") is None or w.get("tmax") is None:
        return ("%s %s" % (icon, text)).strip()
    return ("%s %s %s~%s℃" % (icon, text, w.get("tmin"), w.get("tmax"))).strip()


def build_brief(result, plan_index=0, on=None):
    """生成某一天的播报。

    on: 关注的日期，默认今天。早于出发日 → 行前提醒；行程期内 → 当日播报；
    晚于结束日 → 结束态。返回的 dict 结构固定，方便模板与推送脚本共用。
    """
    meta = (result or {}).get("meta") or {}
    plans = (result or {}).get("plans") or []
    if not plans:
        return dict(phase="unknown", ready=False, text="行程数据不完整，无法生成播报。")

    plan = plans[max(0, min(int(plan_index), len(plans) - 1))]
    days = plan.get("days") or []
    start = _parse_date(meta.get("start_date"))
    on = on or date.today()

    base = dict(dest=meta.get("dest") or "", plan_name=plan.get("name") or "",
                plan_key=plan.get("key") or "", days=len(days),
                total=(plan.get("estimate") or {}).get("total"),
                spots=[], weather=None, alerts=[])

    if not start or not days:
        return dict(base, phase="unknown", ready=False,
                    text="行程日期缺失，无法生成播报，请重新生成方案。")

    offset = (on - start).days
    if offset >= len(days):
        return dict(base, phase="after", ready=False, day_no=0,
                    date_text="", weekday="",
                    text="这次%s行程已经结束，祝你玩得尽兴。" % (base["dest"] or ""))

    if offset < 0:
        # 行前：只说第 1 天，提醒要提前办的事（预约、证件）
        day_no = 0
        phase = "before"
        lead = "明天出发" if offset == -1 else "还有 %d 天出发" % (-offset)
    else:
        day_no = offset
        phase = "during"
        lead = "第 %d 天" % (day_no + 1)

    day = days[day_no] or {}
    spots = day.get("spots") or []
    weather = (result or {}).get("weather") or []
    w = weather[day_no] if day_no < len(weather) else None

    # 提醒：day=0 的是全局提醒（预约/季节/预算），其余按天号匹配
    alerts = [a for a in (plan.get("alerts") or [])
              if a.get("day") in (0, day_no + 1) and a.get("id") != "sim-rain"]

    d0 = start + timedelta(days=day_no)
    date_text = "%d月%d日" % (d0.month, d0.day)
    weekday = WEEK_CN[d0.weekday()]

    lines = []
    if phase == "before":
        lines.append("【行程罗盘·行前提醒】%s · %s %s" % (lead, date_text, weekday))
        lines.append("目的地：%s（方案%s %s）" % (base["dest"], base["plan_key"], base["plan_name"]))
    else:
        lines.append("【行程罗盘·当日播报】%s · %s %s" % (lead, date_text, weekday))
        lines.append("目的地：%s（方案%s %s）" % (base["dest"], base["plan_key"], base["plan_name"]))

    if spots:
        lines.append("今天安排：" + " → ".join(
            "%s（约%s小时）" % (s.get("name", ""), s.get("duration_hours", "?")) for s in spots))
    elif day.get("rest"):
        lines.append("今天不安排景区，自由休整。")

    wl = _weather_line(w)
    if wl:
        lines.append("天气：" + wl)

    for a in alerts[:3]:
        head = a.get("title") or a.get("type_label") or "提醒"
        tip = a.get("impact") or a.get("detail") or ""
        names = [o.get("name") for o in (a.get("options") or []) if o.get("name")]
        line = "提醒：" + head
        if tip:
            line += "；" + tip
        if names:
            line += "；可替换为 " + "、".join(names[:2])
        lines.append(line)

    # 预约状态：只在存档里有记录、且确实存在强预约景点时才有内容。
    # 没有就不出声——不能凭空给用户派一个「去预约」的任务。
    bookings = build_bookings(plan, (result or {}).get("bookings"))
    todo_booking = [b for b in bookings if b["state"] == "todo"]

    if phase == "before":
        lines.append("全程预估：%s/人（含 %s 晚住宿）"
                     % (_money(base["total"]), (plan.get("estimate") or {}).get("nights", "?")))
        lines.append("要办的：带好身份证，需预约的景点今天就把场次约掉。")
        if bookings:
            done = len(bookings) - len(todo_booking)
            if todo_booking:
                lines.append("待预约 %d 个（已处理 %d/%d）：%s"
                             % (len(todo_booking), len(bookings) - len(todo_booking),
                                len(bookings), "、".join(b["name"] for b in todo_booking[:3])))
            else:
                lines.append("预约已全部处理（%d/%d），出发前不用再操心这件事。"
                             % (done, len(bookings)))
    else:
        tickets = sum(int(s.get("ticket_price") or 0) for s in spots)
        lines.append("今日门票参考：%s" % _money(tickets))
        today_names = {s.get("name") for s in spots}
        pending_today = [b for b in todo_booking if b["name"] in today_names]
        if pending_today:
            lines.append("今天有 %d 个景点还没标记「已预约」：%s"
                         % (len(pending_today), "、".join(b["name"] for b in pending_today)))

    return dict(base, phase=phase, ready=True, day_no=day_no + 1,
                date_text=date_text, weekday=weekday, weather=w,
                spots=[s.get("name", "") for s in spots],
                alerts=[dict(title=a.get("title", ""), level=a.get("level", "info"),
                             impact=a.get("impact", ""),
                             options=[o.get("name") for o in (a.get("options") or []) if o.get("name")])
                        for a in alerts],
                text="\n".join(lines))


def pending_days(result, on=None, days_ahead=1):
    """返回从今天到 days_ahead 天之内、需要播报的日期列表（本地日期对象）。
    只在行程期内或行前 1 天返回，避免对已结束行程反复推送。"""
    meta = (result or {}).get("meta") or {}
    plans = (result or {}).get("plans") or []
    start = _parse_date(meta.get("start_date"))
    days = len((plans[0].get("days") or [])) if plans else 0
    if not start or not days:
        return []
    on = on or date.today()
    out = []
    for i in range(0, days_ahead + 1):
        d = on + timedelta(days=i)
        offset = (d - start).days
        if -1 <= offset < days:
            out.append(d)
    return out
