# -*- coding: utf-8 -*-
"""
====================================================================
行程罗盘 —— 出发播报批量推送（离线可跑）
====================================================================
作用：扫描 data/plans/ 下的全部行程存档，为「今天/明天该发播报」的行程
生成简报，供定时任务每天跑一次。补上「出发后系统主动找你」这一环。

用法：
    python notify.py                     # 只看今天要发什么（不写文件）
    python notify.py --days 2            # 连明天一起看
    python notify.py --date 2026-12-06   # 指定日期复现，便于演示与测试
    python notify.py --out outbox        # 同时写出 .txt 与 .ics
    python notify.py --token abc123      # 只处理某一份行程
    python notify.py --json              # 机器可读输出，便于接短信/企微

为什么不在这里直接发消息：
    发送渠道（邮件、短信、企业微信）都要各自的凭证与合规审查，属于接入层的事。
    播报内容一旦被发送渠道绑死，换渠道就得重写规划逻辑。这里只出「说什么」，
    「怎么发」留给调用方，所以现在既能写文件，也能被任意定时器调用。

定时（任选其一，都是跑同一条命令）：
    Linux cron：      30 7 * * *  cd /path/to/项目 && python notify.py --out outbox
    Windows 计划任务： 每天 07:30 运行  python.exe notify.py --out outbox
    GitHub Actions：   见 .github/workflows/ci.yml 末尾的注释示例
====================================================================
"""
import argparse
import json
import os
import sys
from datetime import date, datetime

import store
from tripcompass.digest import build_brief, pending_days
from tripcompass.ics import build_brief_ics


def collect(target, days_ahead=1, token=None):
    """返回 [(token, 日期, 播报dict)]，按日期、出发城市排序。"""
    items = []
    for tk, result in store.list_plans():
        if token and tk != token:
            continue
        for d in pending_days(result, on=target, days_ahead=days_ahead):
            brief = build_brief(result, 0, on=d)
            if brief.get("ready"):
                items.append((tk, d, brief))
    items.sort(key=lambda x: (x[1], x[2].get("dest", "")))
    return items


def write_out(items, out_dir):
    """写 .txt（给任意渠道转发）与 .ics（直接进手机日历响铃）。"""
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for tk, d, brief in items:
        stem = "%s-%s" % (tk, d.strftime("%Y%m%d"))
        txt_path = os.path.join(out_dir, stem + ".txt")
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write(brief["text"] + "\n")
        written.append(txt_path)
    # 同一份行程只导一次日历，避免重复下载覆盖
    seen = set()
    for tk, d, brief in items:
        if tk in seen:
            continue
        seen.add(tk)
        result = store.load_plan(tk)
        if not result:
            continue
        ics = build_brief_ics(result, tk, 0, on=d)
        ics_path = os.path.join(out_dir, "%s-brief.ics" % tk)
        with open(ics_path, "w", encoding="utf-8", newline="") as f:
            f.write(ics)
        written.append(ics_path)
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(description="行程罗盘出发播报")
    parser.add_argument("--date", help="以哪一天为今天（YYYY-MM-DD），默认真实今天")
    parser.add_argument("--days", type=int, default=0, help="向后再看几天，默认只看今天")
    parser.add_argument("--out", help="输出目录，写了才落盘")
    parser.add_argument("--token", help="只处理指定行程")
    parser.add_argument("--json", action="store_true", help="机器可读输出")
    args = parser.parse_args(argv)

    target = date.today()
    if args.date:
        try:
            target = datetime.strptime(args.date, "%Y-%m-%d").date()
        except ValueError:
            print("日期格式应为 YYYY-MM-DD", file=sys.stderr)
            return 2

    items = collect(target, max(0, args.days), args.token)

    if args.json:
        for tk, d, brief in items:
            print(json.dumps(dict(token=tk, date=d.isoformat(), phase=brief["phase"],
                                  dest=brief["dest"], plan=brief["plan_name"],
                                  text=brief["text"]), ensure_ascii=False))
    else:
        print("扫描目录：%s" % store.PLAN_DIR)
        print("基准日期：%s　向后 %d 天　待发 %d 条" % (target.isoformat(), max(0, args.days), len(items)))
        for tk, d, brief in items:
            print("\n" + "-" * 58)
            print("[%s] %s（token %s）" % (d.isoformat(), brief["dest"], tk[:8]))
            print(brief["text"])

    if args.out:
        paths = write_out(items, args.out)
        print("\n已写出 %d 个文件到 %s" % (len(paths), os.path.abspath(args.out)))
    elif items:
        print("\n（未落盘。加 --out 目录 可生成 .txt 与 .ics）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
