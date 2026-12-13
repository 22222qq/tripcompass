# -*- coding: utf-8 -*-
"""订单台账：把「已经订了什么」记成一张可查的清单。

为什么只做台账、不接购票接口：
  票务/酒店没有面向个人开发者的正规 API，硬接只能造假数据，
  评委一问「订单从哪来」就站不住。这里做的是用户真实会做的事——
  在别处订完，回到行程里记一笔，出发前能一眼看到凭证和未核销的项。

边界（与全项目一致）：
  1. 只记录用户自己填的信息，不做支付、不做退订、不代下单；
  2. 金额只累加「已订/已用」，已退的不计入，避免虚高；
  3. 状态由行程主人改，同行人只读。
"""

KINDS = {
    "ticket": "门票",
    "transport": "交通",
    "hotel": "住宿",
    "other": "其他",
}
KIND_ORDER = ("ticket", "transport", "hotel", "other")

STATUS = {
    "booked": "已订",
    "used": "已用",
    "refunded": "已退",
}
# 计入支出的状态：已退的不算钱
PAID_STATUS = ("booked", "used")

MAX_ORDERS = 40


def clean_row(raw):
    """把表单/存档里的一条记录规范成统一结构。非法输入返回 None。"""
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind") if raw.get("kind") in KINDS else "other"
    status = raw.get("status") if raw.get("status") in STATUS else "booked"
    name = str(raw.get("name") or "").strip()[:30]
    if not name:
        return None
    try:
        amount = round(float(raw.get("amount") or 0), 2)
    except (TypeError, ValueError):
        amount = 0.0
    if amount < 0:
        amount = 0.0
    return dict(
        id=str(raw.get("id") or "")[:12],
        kind=kind,
        kind_text=KINDS[kind],
        name=name,
        when=str(raw.get("when") or "").strip()[:20],
        code=str(raw.get("code") or "").strip()[:40],
        amount=amount,
        status=status,
        status_text=STATUS[status],
        at=str(raw.get("at") or "")[:20],
    )


def normalize(rows):
    """整表规范化：丢掉非法行，补全 id。"""
    out = []
    for r in rows or []:
        c = clean_row(r)
        if c:
            if not c["id"]:
                c["id"] = f"o{len(out) + 1:02d}"
            out.append(c)
    return out[:MAX_ORDERS]


def order_summary(rows, people=1):
    """给结果页顶部一句话摘要 + 分类小计。

    金额口径：只累加已订与已用，已退不计入；并额外给出「人均」参考，
    因为行程页其余数字（预估花费）都是人均口径，两者不能混着看。
    """
    rows = normalize(rows)
    if not rows:
        return dict(total=0.0, per=0.0, count=0, pending=0, refunded=0,
                    by_kind=[], text="")

    paid = [r for r in rows if r["status"] in PAID_STATUS]
    total = round(sum(r["amount"] for r in paid), 2)
    people = people or 1
    pending = [r for r in rows if r["status"] == "booked"]
    refunded = [r for r in rows if r["status"] == "refunded"]

    by_kind = []
    for k in KIND_ORDER:
        group = [r for r in paid if r["kind"] == k]
        if not group:
            continue
        by_kind.append(dict(
            code=k, label=KINDS[k], count=len(group),
            total=round(sum(r["amount"] for r in group), 2)))

    bits = [f"已记 {len(rows)} 笔 · 合计 ¥{total:.0f}"]
    if people > 1:
        bits.append(f"人均 ¥{total / people:.0f}")
    if pending:
        bits.append(f"{len(pending)} 笔待核销")
    if refunded:
        bits.append(f"{len(refunded)} 笔已退")

    return dict(total=total, per=round(total / people, 2), count=len(rows),
                pending=len(pending), refunded=len(refunded),
                by_kind=by_kind, text=" · ".join(bits))
