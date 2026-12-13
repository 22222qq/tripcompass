# -*- coding: utf-8 -*-
"""多人协同：同行人在同一条分享链接上填「我哪天有空」「我投哪个方案」。

为什么不做账号体系：分享 token 本身就是身份，同行人打开链接填个昵称就能参与，
不需要注册、不需要收手机号——这也是赛题里「减少不必要的操作」的字面要求。
代价是没有防冒名，所以这里只做**意见收集**，投出来的结果仍要行程主人确认后才生效。
"""

MAX_MEMBERS = 20
NAME_MAX = 12
DATE_SPAN = 7          # 出发日前后的协商窗口：±7 天，共 15 个候选日
PLAN_KEYS = ("A", "B", "C")


def clean_name(name):
    text = str(name or "").strip().replace("　", " ")
    text = " ".join(text.split())
    return text[:NAME_MAX]


def clean_dates(dates, allowed):
    """只保留候选窗口内的日期，去重、排序；非法值直接丢。"""
    pool = set(allowed or [])
    out = [d for d in dict.fromkeys(str(x) for x in (dates or [])) if d in pool]
    return sorted(out)


def clean_votes(votes):
    """投票用「单选」：A/B/C 里只保留一个，脏值丢弃。"""
    if isinstance(votes, str):
        votes = [votes]
    for v in (votes or []):
        key = str(v).strip().upper()[:1]
        if key in PLAN_KEYS:
            return key
    return ""


def upsert(participants, name, dates, votes, allowed_dates, at=""):
    """同名视为同一人重填，以最后一次为准（改主意比防重复更重要）。"""
    participants = dict(participants or {})
    name = clean_name(name)
    if not name:
        return participants
    if name not in participants and len(participants) >= MAX_MEMBERS:
        return participants
    participants[name] = dict(
        name=name,
        dates=clean_dates(dates, allowed_dates),
        vote=clean_votes(votes),
        at=at)
    return participants


def summary(participants, allowed_dates, plan_names=None):
    """汇总：日期交集 + 票数 + 领先方案。

    日期交集为空时不要报「无法成行」，而是给出「谁卡在哪天」——
    真正有用的信息是「差一个人」，不是一句失败结论。
    """
    plan_names = plan_names or {}
    people = list((participants or {}).values())
    allowed = list(allowed_dates or [])
    if not people:
        return dict(count=0, dates=[], common=[], best_date="", votes={},
                    top="", top_name="", text="还没有同行人参与")

    common = [d for d in allowed
              if d and all(d in (p.get("dates") or []) for p in people)]
    votes = {k: 0 for k in PLAN_KEYS}
    for p in people:
        if p.get("vote") in votes:
            votes[p["vote"]] += 1
    top = max(PLAN_KEYS, key=lambda k: (votes[k], -PLAN_KEYS.index(k))) if any(votes.values()) else ""

    if common:
        best = common[0]
        text = f"{len(people)} 人参与，都能出发的日期有 {len(common)} 天，最早 {best}"
    else:
        # 找出参与度最高的那天，说明「差几票」
        counts = {d: sum(1 for p in people if d in (p.get("dates") or [])) for d in allowed}
        best_date = max(counts, key=lambda d: counts[d]) if counts else ""
        reached = counts.get(best_date, 0)
        text = (f"{len(people)} 人参与，目前没有全员都有空的日期；"
                f"{best_date} 有 {reached}/{len(people)} 人有空")
        best = ""
    return dict(count=len(people), dates=allowed, common=common, best_date=best or "",
                votes=votes, top=top, top_name=plan_names.get(top, ""),
                text=text,
                detail=[dict(name=p["name"], dates=len(p.get("dates") or []),
                             vote=p.get("vote") or "", at=p.get("at") or "")
                        for p in sorted(people, key=lambda x: x["name"])])
