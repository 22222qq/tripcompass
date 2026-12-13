# -*- coding: utf-8 -*-
"""
接口限流 —— 进程内令牌桶，零第三方依赖、零外部存储。

为什么自己写而不是用 flask-limiter：
  1. 项目要求 `git clone` 后零额外安装即可运行，多一个依赖就多一个装不上的风险；
  2. 单实例 waitress 部署，进程内计数就够用，不需要 Redis。

保护对象是"会烧钱/烧 CPU"的接口，不是所有请求：
  /api/fairy  每调一次消耗一次大模型额度（最大风险）
  /ask        同上，追问
  /api/intent 打字即调，前端可能高频触发
  /plan       一次生成三套方案，CPU 密集

算法：令牌桶（capacity = 该窗口允许次数，每 window 秒补满）。
比固定窗口好在不会出现"窗口边界前后各打满一次 = 瞬时双倍"的突刺，
而且只需要存两个浮点数（tokens / last），内存可控。

两层桶同时生效：每分钟 + 每小时。前者防脚本刷，后者防"每分钟刚好卡线"
的慢速滥用。浏览器与出口 IP 各算一套额度，原因见下面 RULES 的注释。
"""
import math
import threading
import time

# 每类接口的限额，两个维度分别给：
#   user：单个浏览器（cookie 里的匿名 ID）的两层限额
#   ip  ：单个出口 IP 的总额度
# IP 额度必须单独写、不能靠"用户额度 × 倍率"推——实测发现客户端只要不存 cookie，
# 每次请求都是新身份，用户维度完全失效，此时只有 IP 维度在起作用。
# 同时 IP 额度要比用户额度宽松：校园网 NAT 下几十人共用一个出口 IP。
RULES = {
    "fairy": dict(user=((60, 20), (3600, 200)), ip=((60, 60), (3600, 300))),
    "ask": dict(user=((60, 30), (3600, 300)), ip=((60, 90), (3600, 600))),
    "intent": dict(user=((60, 40), (3600, 400)), ip=((60, 120), (3600, 800))),
    "plan": dict(user=((60, 10), (3600, 80)), ip=((60, 30), (3600, 200))),
    # 视觉识别单次成本更高，额度压得比 intent 更紧
    "vision": dict(user=((60, 6), (3600, 40)), ip=((60, 12), (3600, 60))),
}

MAX_BUCKETS = 20000        # 计数表上限，超过就淘汰长期不活跃的键
IDLE_EVICT_SECONDS = 7200  # 超过 2 小时没动过的桶直接清掉

_lock = threading.Lock()
_buckets = {}              # (kind, 维度, 主体, 窗口) -> [tokens, last_ts]

CLOCK = time.monotonic    # 测试里替换成假时钟


class Verdict(object):
    """一次限流判定的结果。"""

    __slots__ = ("ok", "retry_after", "scope", "remaining")

    def __init__(self, ok, retry_after=0, scope="", remaining=0):
        self.ok = ok
        self.retry_after = retry_after
        self.scope = scope
        self.remaining = remaining

    def __bool__(self):
        return self.ok

    def __repr__(self):
        return "Verdict(ok=%r, retry=%r, scope=%r)" % (
            self.ok, self.retry_after, self.scope)


def _refill(key, capacity, window, now):
    """取出桶并按流逝时间补水；首次访问则给满桶。"""
    b = _buckets.get(key)
    rate = float(capacity) / window
    if b is None:
        _buckets[key] = [float(capacity), now]
        return _buckets[key], rate
    tokens, last = b
    if now > last:
        tokens = min(float(capacity), tokens + (now - last) * rate)
        b[0] = tokens
        b[1] = now
    return b, rate


def hit(kind, ip="", uid=""):
    """记一次请求。返回 Verdict；不允许时 retry_after 为建议等待秒数。"""
    rule = RULES.get(kind)
    if not rule:
        return Verdict(True)

    now = CLOCK()
    uid = uid or "-"
    ip = ip or "-"
    checks = []
    for window, limit in rule["user"]:
        checks.append(((kind, "u", uid, window), limit, window))
    for window, limit in rule["ip"]:
        checks.append(((kind, "i", ip, window), limit, window))

    with _lock:
        _maybe_evict(now)
        # 先全部试算：任何一层不够就不放行，避免"扣了分钟额度、却被小时额度拒"的白扣
        worst_wait = 0.0
        worst_scope = ""
        for key, capacity, window in checks:
            bucket, rate = _refill(key, capacity, window, now)
            if bucket[0] < 1.0:
                wait = (1.0 - bucket[0]) / rate
                if wait > worst_wait:
                    worst_wait = wait
                    worst_scope = "%s/%ds" % (kind, window)

        if worst_wait > 0:
            return Verdict(False, max(1, int(math.ceil(worst_wait))), worst_scope)

        remaining = None
        for key, capacity, window in checks:
            _buckets[key][0] -= 1.0
            if key[1] == "u" and key[3] == rule["user"][0][0]:
                remaining = int(_buckets[key][0])
        return Verdict(True, 0, "", remaining if remaining is not None else 0)


def _maybe_evict(now):
    """计数表过大时清掉长期不活跃的键（O(n) 扫描，只在超限时触发）。"""
    if len(_buckets) <= MAX_BUCKETS:
        return
    dead = [k for k, v in _buckets.items() if now - v[1] > IDLE_EVICT_SECONDS]
    for k in dead:
        _buckets.pop(k, None)
    if len(_buckets) > MAX_BUCKETS:        # 还超就丢最早动过的那批
        for k, _ in sorted(_buckets.items(), key=lambda kv: kv[1][1])[:len(_buckets) // 4]:
            _buckets.pop(k, None)


def reset():
    """清空计数（测试用）。"""
    with _lock:
        _buckets.clear()


def snapshot():
    """当前桶数量，仅供自检与日志。"""
    with _lock:
        return len(_buckets)
