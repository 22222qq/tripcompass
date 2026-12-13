# -*- coding: utf-8 -*-
"""费用分担结算：纯函数，不联网、不落库，输入垫付记录，输出「谁该给谁多少钱」。

为什么单独拆出来：赛题把「费用分担」写进了任务清单，而分摊本身是一个
可以完全离线验证的小算法——把它写成纯函数，就能用单元测试把
「垫付多的人收回、没垫付的人补上」这件事钉死，不依赖任何界面。

口径说明（写在代码里，免得答辩时说不清）：
- 预算 `estimate.total` 一直按「人均」口径计算，所以人数只影响合计；
- 结算只针对**已记录的垫付**，不是把预估花费强行分账——没发生的钱不记账；
- 记录里没出现过的人，视为「尚未垫付」，由有人垫付的部分按人头平摊后欠款。
"""

MAX_PEOPLE = 20
EPS = 0.01   # 不足一分钱的差额不再生成转账，否则会冒出「还 0.00 元」的噪音


def normalize_people(people):
    try:
        n = int(people)
    except (TypeError, ValueError):
        n = 1
    return max(1, min(n, MAX_PEOPLE))


def clean_expenses(expenses):
    """过滤无效记录，并统一字段；金额为负或为空的直接丢弃。
    返回的每条都带稳定 id，便于前端删除单条。"""
    rows = []
    for i, e in enumerate(expenses or []):
        try:
            amount = round(float(e.get("amount") or 0), 2)
        except (TypeError, ValueError):
            continue
        if amount <= 0:
            continue
        who = str(e.get("who") or "我").strip()[:12] or "我"
        what = str(e.get("what") or "未说明").strip()[:20] or "未说明"
        rows.append(dict(id=str(e.get("id") or f"e{i}"), who=who, what=what,
                         amount=amount, at=str(e.get("at") or "")[:16]))
    return rows


def settle(people, expenses):
    """返回结算结果。

    字段：
      people      人数
      total_paid  已记录垫付合计
      share       每人应承担（= total_paid / 人数）
      paid        按人汇总的垫付额
      balance     正数=该收，负数=该付
      transfers   [{frm, to, amount}]，按金额从大到小，条数尽量少
    """
    n = normalize_people(people)
    rows = clean_expenses(expenses)

    paid = {}
    for e in rows:
        paid[e["who"]] = round(paid.get(e["who"], 0) + e["amount"], 2)
    total = round(sum(paid.values()), 2)
    share = round(total / n, 2) if total else 0.0

    detail = [dict(name=k, paid=v, balance=round(v - share, 2))
              for k, v in paid.items()]
    detail.sort(key=lambda x: (-x["balance"], x["name"]))

    # 贪心配对：欠得最多的先还给垫得最多的，直到一方清零。
    debtors = sorted([[d["name"], -d["balance"]] for d in detail if d["balance"] < -EPS],
                     key=lambda x: -x[1])
    creditors = sorted([[d["name"], d["balance"]] for d in detail if d["balance"] > EPS],
                       key=lambda x: -x[1])
    transfers, i, j = [], 0, 0
    while i < len(debtors) and j < len(creditors):
        amount = round(min(debtors[i][1], creditors[j][1]), 2)
        if amount > EPS:
            transfers.append(dict(frm=debtors[i][0], to=creditors[j][0], amount=amount))
        debtors[i][1] = round(debtors[i][1] - amount, 2)
        creditors[j][1] = round(creditors[j][1] - amount, 2)
        if debtors[i][1] <= EPS:
            i += 1
        if creditors[j][1] <= EPS:
            j += 1

    return dict(people=n, total_paid=total, share=share, paid=paid,
                detail=detail, transfers=transfers, count=len(rows),
                # 人数多于记账人时，差额是「没被记录的人该补的钱」。
                # 不给他们编名字，也不生成转账——谁欠谁得由用户自己认领。
                unrecorded=max(0, n - len(paid)),
                owed=round(max(0, n - len(paid)) * share, 2))


def group_cost(per_person_total, people):
    """预算口径换算：预估花费是人均，合计 = 人均 × 人数。"""
    n = normalize_people(people)
    return dict(people=n, per_person=round(float(per_person_total or 0), 2),
                group_total=round(float(per_person_total or 0) * n, 2))
