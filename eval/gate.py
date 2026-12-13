# -*- coding: utf-8 -*-
"""
评测质量门禁：把「不能退步」的指标写成硬阈值，供 CI 与本地提交前调用。

用法：
    python eval/run_eval.py      # 先生成 results.json
    python eval/gate.py          # 不达标则退出码 1

阈值故意留了余量（不是卡在 100%），否则改一句词表就红，
团队会习惯性忽略红灯——门禁一旦被忽略就等于没有。
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(BASE, "eval", "results.json")

# (指标名, 取值函数, 比较符, 阈值, 说明)
RULES = [
    ("解析命中率（基础集）", lambda d: _rate(d["parse"]), ">=", 0.95, "最常用的表达不能退化"),
    ("解析命中率（难例集）", lambda d: _rate(d["hard"]), ">=", 0.90, "群聊长文本"),
    ("解析命中率（改写扰动）", lambda d: _rate(d["perturb"]), ">=", 0.95, "换说法要能听懂"),
    ("三方案生成成功率", lambda d: d["plan"]["ok"] / max(1, d["plan"]["n"]), ">=", 0.98, "规划主链路不能崩"),
    ("空白日", lambda d: d["plan"]["empty_day"], "==", 0, "不能出现「这天没安排」"),
    ("同方案重复景点", lambda d: d["plan"]["dup"], "==", 0, "同一份行程不能重复去同一个地方"),
    ("知识库外景点", lambda d: d["plan"]["unknown"], "==", 0, "零幻觉入排"),
    ("可复现性", lambda d: d["repeat"]["rate"], "==", 1.0, "同一输入必须同一结果"),
    ("天气全挂仍可用", lambda d: d["degraded"]["rate"], "==", 1.0, "降级矩阵是承诺，不是话术"),
    ("防幻觉拦截", lambda d: d["hallucination"]["injected_block"], ">=", 9, "10 条注入至少拦 9 条"),
]


def _rate(fields):
    total = sum(v["n"] for v in fields.values())
    hit = sum(v["n"] * v["acc"] for v in fields.values())
    return hit / total if total else 0.0


def main():
    if not os.path.exists(RESULTS):
        print("缺少 eval/results.json，请先运行：python eval/run_eval.py")
        return 1
    with open(RESULTS, encoding="utf-8") as f:
        data = json.load(f)

    failures = []
    for name, getter, op, limit, why in RULES:
        try:
            value = getter(data)
        except Exception as exc:                      # 结果结构变了也要报红，而不是静默通过
            failures.append("%s：读取失败（%s）" % (name, exc))
            continue
        passed = {">=": value >= limit, "==": value == limit}[op]
        shown = ("%.1f%%" % (value * 100)) if isinstance(value, float) and value <= 1.0 else value
        print("%s %-22s %s（阈值 %s %s）— %s"
              % ("✅" if passed else "❌", name, shown, op, limit, why))
        if not passed:
            failures.append("%s = %s，要求 %s %s" % (name, shown, op, limit))

    if failures:
        print("\n门禁未通过：")
        for f in failures:
            print("  -", f)
        return 1
    print("\n门禁通过：%d 项指标全部达标。" % len(RULES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
