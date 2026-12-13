# -*- coding: utf-8 -*-
"""
检查 cpolar 当前公网域名，并和入口页里写死的 TARGET 对比。

用法：
    python tools/check_tunnel.py          只检查，报告状态
    python tools/check_tunnel.py --fix     发现不一致时，直接把新地址写进入口页

为什么能查到：cpolar 启动后会在本机 4040 端口开一个管理面板，
当前隧道的公网地址就渲染在 http://127.0.0.1:4040/http/in 这个页面里。
"""
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "docs", "index.html")
PANEL = "http://127.0.0.1:4040/http/in"
LOCAL = "http://127.0.0.1:5000/"

DOMAIN_RE = re.compile(r"https://[a-z0-9]+\.r\d+\.cpolar\.top")
TARGET_RE = re.compile(r'(const TARGET\s*=\s*")([^"]*)(")')


def fetch(url, timeout=6):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read().decode("utf-8", "ignore"), r.status
    except urllib.error.HTTPError as e:
        return "", e.code
    except Exception:
        return "", None


def current_domain():
    """从本地面板读出当前隧道域名；读不到返回 None。"""
    html, code = fetch(PANEL)
    if not html:
        return None
    hits = DOMAIN_RE.findall(html)
    if not hits:
        return None
    # 面板里同一个域名会出现多次，取出现次数最多的那个
    return max(set(hits), key=hits.count)


def target_in_index():
    if not os.path.exists(INDEX):
        return None
    with open(INDEX, "r", encoding="utf-8") as f:
        m = TARGET_RE.search(f.read())
    return m.group(2) if m else None


def reachable(url):
    if not url:
        return False
    _, code = fetch(url, timeout=10)
    return code == 200


def copy_to_clipboard(text):
    try:
        p = subprocess.run("clip", input=text.encode("utf-16le"),
                           shell=True, capture_output=True)
        return p.returncode == 0
    except Exception:
        return False


def main():
    fix = "--fix" in sys.argv

    print("=" * 58)
    print(" 行程罗盘 · 隧道地址检查")
    print("=" * 58)

    local_ok = reachable(LOCAL)
    print(f"本机服务 127.0.0.1:5000 ............ {'正常' if local_ok else '没有响应'}")
    if not local_ok:
        print("  → 先双击 start.bat 把服务跑起来，再谈隧道。")

    domain = current_domain()
    if not domain:
        print("\n公网隧道 ............................ 没开")
        print("  → 双击「启动公网隧道.bat」，窗口里出现")
        print("    Tunnel established at https://xxxx.r66.cpolar.top 才算成功。")
        print("  → 若窗口开着仍读不到，说明 cpolar 面板换了端口，")
        print("    直接看隧道窗口里那行地址即可。")
        return 2

    print(f"公网隧道 ............................ {domain}")
    print(f"隧道可达性 ........................... {'正常' if reachable(domain) else '连不上（可能刚重连）'}")

    tgt = target_in_index()
    print(f"入口页 docs/index.html 里写的 ........ {tgt}")

    if tgt == domain:
        print("\n[一致] 不用改任何东西。")
        print("       评委用的固定链接： https://22222qq.github.io/tripcompass/")
        copy_to_clipboard(domain)
        return 0

    print("\n[不一致] 隧道域名变了，入口页还指向旧地址。")
    if not fix:
        print("  处理方式一（推荐）：双击「更新入口页地址.bat」，自动改好并推送。")
        print("  处理方式二：手动改 docs/index.html 里的 TARGET 那一行。")
        print("  处理方式三：什么都不改，让对方在入口页展开「手动填最新地址」自己填。")
        return 1

    with open(INDEX, "r", encoding="utf-8") as f:
        html = f.read()
    new_html, n = TARGET_RE.subn(lambda m: m.group(1) + domain + m.group(3), html)
    if n != 1:
        print("  [失败] 没在 docs/index.html 里找到唯一的 TARGET 行，请手动修改。")
        return 3
    with open(INDEX, "w", encoding="utf-8", newline="\n") as f:
        f.write(new_html)

    print(f"  [已改] docs/index.html 的 TARGET → {domain}")
    copy_to_clipboard(domain)
    print("  新地址已复制到剪贴板。")
    print("\n  下一步（在项目目录执行，或双击「更新入口页地址.bat」会自动做）：")
    print('    git add docs/index.html')
    print('    git commit -m "chore: 更新隧道入口地址"')
    print("    git push")
    print("  推送后等 30 秒，入口页自动指向新地址。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
