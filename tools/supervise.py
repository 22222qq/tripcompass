# -*- coding: utf-8 -*-
"""
一键守护：Flask 服务 + cpolar 隧道，挂了自动拉起来；
隧道域名漂移时自动改写 docs/index.html 并推送，入口页不用人管。

用法：
    python tools/supervise.py              前台运行，Ctrl+C 停止
    python tools/supervise.py --no-push    只守护隧道，不改入口页（离线调试用）

为什么需要它（三个断点，都是实测出来的）：
    1. cpolar 免费隧道会被服务端踢掉，日志里是 WatchDog timeout
    2. 免费版域名会漂移，漂了没人改入口页，评委点开就是白屏
    3. 手动开两个窗口，漏一个就整条链路断
"""
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
if not os.path.exists(PY):
    PY = sys.executable

CPOLAR_DIR = r"D:\develop\cpolar"
CPOLAR = os.path.join(CPOLAR_DIR, "cpolar.exe")
PANEL = "http://127.0.0.1:4040/http/in"
LOCAL = "http://127.0.0.1:5000/"
INDEX = os.path.join(ROOT, "docs", "index.html")
STATE = os.path.join(ROOT, "data", "tunnel_state.txt")
LOG = os.path.join(ROOT, "data", "supervise.log")

# Windows 下隐藏子进程控制台窗口
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CHILD_FLAGS = CREATE_NO_WINDOW if os.name == "nt" else 0

DOMAIN_RE = re.compile(r"https://[a-z0-9]+\.r\d+\.cpolar\.top")
TARGET_RE = re.compile(r'(const TARGET\s*=\s*")([^"]*)(")')

_last_push_fail = 0.0
_pending_push = False  # 入口页已改写/已提交但推送未成功，需要重试
_LOCK_SOCK = None
LOCK_PORT = 5059


def log(msg):
    """写日志绝不能抛异常：控制台被关掉、管道断开时线程也要继续跑。"""
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 1024 * 1024:
            os.replace(LOG, LOG + ".1")
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def port_open(port=5000):
    s = socket.socket()
    s.settimeout(1)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def http_ok(url, timeout=6):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def fetch(url, timeout=6):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read().decode("utf-8", "ignore")
    except Exception:
        return ""


def read_domain():
    """从 cpolar 本地面板 4040 读当前公网域名；读不到返回 None。"""
    html = fetch(PANEL)
    if not html:
        return None
    hits = DOMAIN_RE.findall(html)
    if not hits:
        return None
    return max(set(hits), key=hits.count)


def read_target():
    if not os.path.exists(INDEX):
        return None
    with open(INDEX, "r", encoding="utf-8") as f:
        m = TARGET_RE.search(f.read())
    return m.group(2) if m else None


def fix_target(domain):
    with open(INDEX, "r", encoding="utf-8") as f:
        html = f.read()
    new_html, n = TARGET_RE.subn(lambda m: m.group(1) + domain + m.group(3), html)
    if n != 1:
        log("没有在 docs/index.html 里找到唯一的 TARGET 行，跳过改写")
        return False
    with open(INDEX, "w", encoding="utf-8", newline="\n") as f:
        f.write(new_html)
    return True


def remote_target():
    """origin/main 上入口页指向的域名；读不到返回 None（不阻断流程）。"""
    env = dict(os.environ)
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env.pop(k, None)
    try:
        r = subprocess.run(["git", "show", "origin/main:docs/index.html"], cwd=ROOT,
                           env=env, capture_output=True, timeout=20)
        if r.returncode != 0:
            return None
        m = TARGET_RE.search(r.stdout.decode("utf-8", "ignore"))
        return m.group(2) if m else None
    except Exception:
        return None


def remote_lags(domain):
    """本地已改好但远端（origin/main）还没跟上时返回 True。"""
    r = subprocess.run(["git", "fetch", "origin", "main"], cwd=ROOT,
                       capture_output=True, timeout=60,
                       env={k: v for k, v in os.environ.items()
                            if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")})
    if r.returncode != 0:
        return False
    rt = remote_target()
    return rt is not None and rt != domain


def git_push():
    """提交并推送入口页改动。网络波动会失败，交给下一次重试。"""
    env = dict(os.environ)
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env.pop(k, None)
    try:
        subprocess.run(["git", "add", "docs/index.html"], cwd=ROOT, env=env,
                       capture_output=True, timeout=30)
        diff = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT, env=env,
                              timeout=20)
        if diff.returncode != 0:
            c = subprocess.run(["git", "commit", "-m", "chore: 隧道域名变化，入口页自动跟随"],
                               cwd=ROOT, env=env, capture_output=True, timeout=30)
            if c.returncode != 0:
                log("提交失败：" + c.stderr.decode("utf-8", "ignore").strip()[:160])
                return False
        push = subprocess.run(["git", "push"], cwd=ROOT, env=env,
                              capture_output=True, timeout=120)
        if push.returncode != 0:
            log("推送失败：" + push.stderr.decode("utf-8", "ignore").strip()[:160])
        return push.returncode == 0
    except Exception as e:
        log(f"推送异常：{type(e).__name__}")
        return False


def on_domain(domain, no_push):
    global _last_push_fail, _pending_push
    log(f"公网地址 {domain}")
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, "w", encoding="utf-8") as f:
            f.write(f"{domain}\n{datetime.now():%Y-%m-%d %H:%M:%S}\n")
    except Exception:
        pass

    if not http_ok(domain, timeout=10):
        log("域名刚分配，还没对外生效，等下一轮再查")
        if not no_push and read_target() != domain:
            _pending_push = True  # 等 30 秒复查时再改再推
        return

    tgt = read_target()
    if tgt == domain:
        log("本地入口页地址一致")
        _pending_push = not no_push and remote_lags(domain)
        if _pending_push:
            log("远端入口页还是旧地址，稍后重试推送")
            try_push(domain)
        return

    log(f"入口页指向 {tgt}，已落后，改写为当前地址")
    if not fix_target(domain):
        return
    _pending_push = True  # 先记账：哪怕推送失败，下一轮也要把远端补上
    if no_push:
        log("已改写文件，按 --no-push 跳过推送")
        return
    try_push(domain)


def retry_sync(domain):
    """补课：上次域名没生效/推送没成功，这里补齐文件改写和推送。"""
    if not domain:
        return
    if read_target() != domain:
        if not http_ok(domain, timeout=10):
            return
        if not fix_target(domain):
            return
        log("已补写入口页地址")
    log("重试推送入口页")
    try_push(domain)


def try_push(domain):
    """带 10 分钟退避的推送；成功清账，失败留到下一轮。"""
    global _last_push_fail, _pending_push
    if time.time() - _last_push_fail < 600:
        return
    if git_push():
        _pending_push = False
        log("已推送。约 30 秒后 https://22222qq.github.io/tripcompass/ 指向新地址")
    else:
        _pending_push = True
        _last_push_fail = time.time()
        log("入口页仍是旧地址，稍后自动重试；也可双击「更新入口页地址.bat」")


def service_loop():
    """Flask 服务守护：外部已占用 5000 时不重复启动。整个循环不允许异常退出。"""
    while True:
        try:
            if port_open(5000):
                time.sleep(3)
                continue
            log("启动 Flask 服务")
            proc = subprocess.Popen([PY, "app.py"], cwd=ROOT, creationflags=CHILD_FLAGS)
            proc.wait()
            log(f"服务进程退出（code={proc.returncode}），5 秒后重启")
        except Exception as e:
            log(f"服务守护异常：{type(e).__name__}: {e}")
        time.sleep(5)


def tunnel_loop(no_push):
    global _pending_push
    if not os.path.exists(CPOLAR):
        log(f"找不到 cpolar：{CPOLAR}")
        log("装法见 docs/演示发布操作卡.md；守护退出")
        return

    while True:
        try:
            log("启动 cpolar 隧道")
            proc = subprocess.Popen([CPOLAR, "http", "5000", "-log=stdout"],
                                    cwd=CPOLAR_DIR,
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                    creationflags=CHILD_FLAGS)

            domain = None
            # 最多等 2 分钟拿域名
            for _ in range(60):
                time.sleep(2)
                if proc.poll() is not None:
                    break
                d = read_domain()
                if d:
                    domain = d
                    break
            if domain:
                on_domain(domain, no_push)
            elif proc.poll() is None:
                log("隧道进程在跑但读不到域名，检查 cpolar 是否登录过期")

            # 在线期间定期复查：域名可能被换、面板可能短暂丢失、上次推送可能没成功
            tick = 0
            while proc.poll() is None:
                time.sleep(5)
                tick += 1
                if tick % 6 == 0:
                    if _pending_push and not no_push:
                        retry_sync(domain or read_domain())
                    d = read_domain()
                    if d and d != domain:
                        log("检测到域名变化")
                        domain = d
                        on_domain(domain, no_push)

            log("隧道断开，5 秒后重连")
        except Exception as e:
            log(f"隧道守护异常：{type(e).__name__}: {e}")
        time.sleep(5)


def acquire_single():
    """单实例锁：避免计划任务和手动双击各起一份，抢端口、重复开隧道。"""
    global _LOCK_SOCK
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
        s.listen(1)
        _LOCK_SOCK = s
        return True
    except OSError:
        s.close()
        return False


def main():
    no_push = "--no-push" in sys.argv
    print("=" * 60, flush=True)
    print(" 行程罗盘 · 服务与隧道守护", flush=True)
    print(" 关掉这个窗口 = 全部停止；Ctrl+C 也可停止", flush=True)
    print("=" * 60, flush=True)

    if not acquire_single():
        log("守护已在运行（本机 5059 端口被占用），本次不重复启动。")
        return

    if not port_open(5000):
        log("等服务就绪（首次启动约 10 秒）")
        threading.Thread(target=service_loop, daemon=True).start()
        for _ in range(40):
            if http_ok(LOCAL, timeout=2):
                break
            time.sleep(1)
        else:
            log("服务 40 秒内没起来，继续等，隧道先不启")
    else:
        log("本机服务已在运行")

    tunnel_loop(no_push)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n已停止。", flush=True)
