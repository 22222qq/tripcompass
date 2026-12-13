# -*- coding: utf-8 -*-
"""导出标准 .ics 日历（每天按景点时长排期，提前 30 分钟提醒）。"""

from datetime import datetime, timedelta, timezone


def _ics_escape(text):
    return (str(text or "").replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r", " ").replace("\n", "\\n"))


def build_ics(result, plan_index=0, token="trip"):
    plan = result["plans"][plan_index]
    meta = result["meta"]
    start = datetime.strptime(meta["start_date"], "%Y-%m-%d")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0",
             "PRODID:-//TravelCompass//Trip//CN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             "X-WR-CALNAME:" + _ics_escape(f"行程罗盘 · {meta['dest']}{meta['days']}天行程")]
    for di, day in enumerate(plan["days"]):
        d0 = start + timedelta(days=di)
        spots = day.get("spots") or []
        if not spots:
            lines += ["BEGIN:VEVENT",
                      f"UID:{token}-{di}-rest@travel-compass",
                      f"DTSTAMP:{stamp}",
                      "DTSTART;VALUE=DATE:" + d0.strftime("%Y%m%d"),
                      "DTEND;VALUE=DATE:" + (d0 + timedelta(days=1)).strftime("%Y%m%d"),
                      "SUMMARY:" + _ics_escape(f"第{di+1}天 · 自由休整"),
                      "DESCRIPTION:" + _ics_escape("行程罗盘：当天不安排景区，自由活动。"),
                      "END:VEVENT"]
            continue
        clock = datetime.combine(d0, datetime.min.time()).replace(hour=9)
        for si, s in enumerate(spots):
            dur = float(s.get("duration_hours") or 2)
            if 11 <= clock.hour < 13:
                clock = clock.replace(hour=13, minute=0)
            end = clock + timedelta(hours=dur)
            lines += ["BEGIN:VEVENT",
                      f"UID:{token}-{di}-{si}@travel-compass",
                      f"DTSTAMP:{stamp}",
                      "DTSTART:" + clock.strftime("%Y%m%dT%H%M%S"),
                      "DTEND:" + end.strftime("%Y%m%dT%H%M%S"),
                      "SUMMARY:" + _ics_escape(f"第{di+1}天 · {s['name']}"),
                      "LOCATION:" + _ics_escape(f"{meta['dest']} · {s['name']}"),
                      "DESCRIPTION:" + _ics_escape(
                          f"门票：{s.get('ticket_desc', '')}｜建议游玩{dur:g}小时｜"
                          f"交通：{s.get('transport', '')}｜行程罗盘生成"),
                      "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-PT30M",
                      "DESCRIPTION:" + _ics_escape(f"30分钟后前往 {s['name']}"),
                      "END:VALARM", "END:VEVENT"]
            clock = end + timedelta(minutes=30)
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)


def build_brief_ics(result, token="trip", plan_index=0, on=None, days_ahead=1):
    """把「出发播报」写进日历：每天 07:30 一条，提前 5 分钟响铃。

    ics 是唯一不需要向用户申请推送权限、又能真的在手机上弹提醒的通道，
    所以「主动触达」先用它落地；后续接短信或企业微信只换发送端，播报内容不变。
    事件用浮动本地时间（不带 Z），避免客户端缺 VTIMEZONE 时把时间算错。
    """
    from .digest import build_brief, pending_days

    meta = result["meta"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0",
             "PRODID:-//TravelCompass//Brief//CN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             "X-WR-CALNAME:" + _ics_escape(f"行程罗盘 · {meta['dest']} 每日播报")]
    for d in pending_days(result, on=on, days_ahead=days_ahead):
        brief = build_brief(result, plan_index, on=d)
        if not brief.get("ready"):
            continue
        clock = datetime.combine(d, datetime.min.time()).replace(hour=7, minute=30)
        title = brief["text"].splitlines()[0] if brief.get("text") else "行程播报"
        lines += ["BEGIN:VEVENT",
                  "UID:%s-brief-%s@travel-compass" % (token, d.strftime("%Y%m%d")),
                  "DTSTAMP:" + stamp,
                  "DTSTART:" + clock.strftime("%Y%m%dT%H%M%S"),
                  "DTEND:" + (clock + timedelta(minutes=20)).strftime("%Y%m%dT%H%M%S"),
                  "SUMMARY:" + _ics_escape(title),
                  "DESCRIPTION:" + _ics_escape(brief.get("text", "")),
                  "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-PT5M",
                  "DESCRIPTION:" + _ics_escape(title), "END:VALARM",
                  "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines)
