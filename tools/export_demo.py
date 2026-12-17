# -*- coding: utf-8 -*-
"""
把可运行的 Flask 页面导出成纯静态站（docs/demo/），供评委免安装直接点开。

为什么需要它：
    在线版依赖演示机 + 隧道，演示机关机就打不开。静态演示把「用预置样例
    生成好的一份真实行程」连同各功能页预渲染成 HTML，托管在 GitHub Pages 上，
    只要 Pages 在就能看、能点（只读，表单操作会被 demo-guard.js 拦下并提示）。

用法：
    .venv\\Scripts\\python.exe tools\\export_demo.py

产物：
    docs/demo/*.html、docs/demo/files/*.ics、docs/demo/demo-guard.js
    docs/static/**（从 static/ 复制，供页面相对路径引用）
    docs/manifest.webmanifest
"""
import os
import re
import shutil
import sys
from datetime import date, timedelta
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["TC_RATE_LIMIT"] = "0"  # 导出过程不受接口限流影响

import config  # noqa: E402
import store  # noqa: E402
from agent import collab_upsert, generate_plans  # noqa: E402
from tripcompass.orders import clean_row as clean_order  # noqa: E402

DEMO_DIR = os.path.join(ROOT, "docs", "demo")
DOCS_STATIC = os.path.join(ROOT, "docs", "static")
STATIC_SRC = os.path.join(ROOT, "static")
TOKEN = "demotrip2026sample000000000001"
OWNER = "a" * 32
SITE = "https://22222qq.github.io/tripcompass/demo/"

BANNER = (
    '<div class="tc-demo-bar">静态演示版 · 预置样例数据，按钮与表单仅作展示；'
    '想真实生成请<a href="../index.html#run">运行源码</a>或'
    '<a href="../index.html">返回作品首页</a></div>'
)
BANNER_CSS = (
    "<style>.tc-demo-bar{background:#2a2410;color:#ffe6a3;border-bottom:1px solid #6b5a1e;"
    "font-size:13px;line-height:1.6;padding:8px 14px;text-align:center;position:relative;z-index:9999}"
    ".tc-demo-bar a{color:#ffd166;text-decoration:underline}"
    ".tc-demo-toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);"
    "background:#13203c;color:#eaf0ff;border:1px solid rgba(122,166,255,.35);"
    "border-radius:12px;padding:10px 16px;font-size:14px;max-width:86vw;z-index:99999;"
    "box-shadow:0 12px 30px rgba(0,0,0,.4)}</style>"
)


def build_demo_trip():
    """用与线上完全相同的规划函数生成一份样例行程，并补齐协作/订单/垫付/变更数据。"""
    start = date.today().isoformat()
    result = generate_plans("太原", "大同", start, 2, 1500, ["人文", "古镇"], "", memory=None)
    if result.get("error"):
        raise SystemExit("生成样例行程失败：" + result["error"])
    result["owner"] = OWNER
    result["meta"]["people"] = 2
    result.setdefault("expenses", [])
    result.setdefault("bookings", {})
    result["expenses"] = [
        dict(id="e1", who="小林", what="云冈石窟门票", amount=240,
             at=date.today().strftime("%m-%d") + " 10:20"),
        dict(id="e2", who="我", what="古城民宿定金", amount=180,
             at=date.today().strftime("%m-%d") + " 21:05"),
    ]
    rows = [
        clean_order(dict(id="o1", kind="ticket", name="云冈石窟门票（2张）",
                         when=start + " 08:30", code="YG-2026-8841", amount=240,
                         status="booked", at=date.today().strftime("%m-%d") + " 10:20")),
        clean_order(dict(id="o2", kind="hotel", name="大同古城内民宿（1晚）",
                         when=start, code="HOTEL-5521", amount=328,
                         status="booked", at=date.today().strftime("%m-%d") + " 21:05")),
    ]
    result["orders"] = [r for r in rows if r]
    store.save_plan(TOKEN, result)
    return result


def seed_collab(result):
    allowed = sorted(d for d in (
        (date.fromisoformat(result["meta"]["start_date"]) + timedelta(days=i)).isoformat()
        for i in range(-2, 3)))
    members = {}
    at = date.today().strftime("%m-%d") + " 20:15"
    members = collab_upsert(members, "小林", allowed[:3], "A", allowed, at)
    members = collab_upsert(members, "阿哲", allowed[1:4], "B", allowed, at)
    members = collab_upsert(members, "表姐", allowed[2:5], "A", allowed, at)
    store.save_collab(TOKEN, dict(members=members))


def map_url(u, token):
    """站内绝对路径 → 静态站相对路径。"""
    raw = u.replace("&amp;", "&")
    parts = urlsplit(raw)
    path, query = parts.path, parts.query
    if path.startswith("/static/"):
        return "../" + path[1:]
    simple = {
        "/": "home.html",
        "/planner": "planner.html",
        "/spots": "spots.html",
        "/routes": "routes.html",
        "/food": "food.html",
        "/products": "products.html",
        "/manifest.webmanifest": "../manifest.webmanifest",
    }
    if path in simple:
        return simple[path]
    base = f"/trip/{token}"
    if path == base:
        return "trip.html" if "edit=1" in query else "share.html"
    if path == base + "/brief":
        return "brief.html"
    if path == base + "/collab":
        return "collab.html"
    if path == base + "/calendar.ics":
        return "files/trip-calendar.ics"
    if path == base + "/brief.ics":
        return "files/brief-reminder.ics"
    if path.startswith(base + "/"):
        return "javascript:void(0)"  # 需要后端的 POST（采纳/记账/订单等）
    if path.startswith("/"):
        return "javascript:void(0)"
    return u


def rewrite(html, token):
    # 1) 静态资源改相对路径
    html = html.replace('="/static/', '="../static/')
    html = html.replace("('/static/", "('../static/")
    html = html.replace("url(/static/", "url(../static/")
    html = html.replace('href="/manifest.webmanifest"', 'href="../manifest.webmanifest"')

    # 2) 站内链接/表单地址改写
    def repl(m):
        attr, url = m.group(1), m.group(2)
        return f'{attr}="{map_url(url, token)}"'

    html = re.sub(r'(href|action|src)="(/[^"]*)"', repl, html)

    # 3) 页面里展示的分享链接：指向静态站的对应页，而不是 localhost
    for origin in ("http://localhost:5000", "http://127.0.0.1:5000", "http://localhost"):
        html = html.replace(f"{origin}/trip/{token}/collab", SITE + "collab.html")
        html = html.replace(f"{origin}/trip/{token}/brief", SITE + "brief.html")
        html = html.replace(f"{origin}/trip/{token}", SITE + "share.html")
        html = html.replace(origin + "/", SITE)

    # 4) 静态站不注册 Service Worker，避免路径作用域报错
    html = html.replace(
        "navigator.serviceWorker.register('/sw.js', { scope: '/' })", "Promise.reject(0)")

    # 5) 顶部提示条 + 交互守卫脚本
    html = html.replace("</head>", BANNER_CSS + "</head>", 1)
    html = re.sub(r"(<body[^>]*>)", r"\1" + BANNER, html, count=1)
    html = html.replace("</body>", '<script src="demo-guard.js"></script>\n</body>', 1)
    return html


def main():
    import app as A

    result = build_demo_trip()
    seed_collab(result)

    client = A.app.test_client()
    client.set_cookie("tc_uid", OWNER)
    # 触发一次“天气突变”模拟，让行程页带上变更提醒卡
    client.post(f"/trip/{TOKEN}/apply", data={"action": "simulate", "plan_index": "0"},
                follow_redirects=False)

    os.makedirs(os.path.join(DEMO_DIR, "files"), exist_ok=True)
    pages = [
        ("home.html", "/", "html"),
        ("planner.html", "/planner", "html"),
        ("spots.html", "/spots", "html"),
        ("routes.html", "/routes", "html"),
        ("food.html", "/food", "html"),
        ("products.html", "/products", "html"),
        ("trip.html", f"/trip/{TOKEN}?edit=1", "html"),
        ("share.html", f"/trip/{TOKEN}", "html"),
        ("brief.html", f"/trip/{TOKEN}/brief", "html"),
        ("collab.html", f"/trip/{TOKEN}/collab", "html"),
        ("files/trip-calendar.ics", f"/trip/{TOKEN}/calendar.ics", "ics"),
        ("files/brief-reminder.ics", f"/trip/{TOKEN}/brief.ics?plan=0", "ics"),
    ]
    for name, path, kind in pages:
        resp = client.get(path)
        if resp.status_code != 200:
            raise SystemExit(f"导出失败：{path} 返回 {resp.status_code}")
        data = resp.get_data(as_text=True)
        if kind == "html":
            data = rewrite(data, TOKEN)
        out = os.path.join(DEMO_DIR, name)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            f.write(data)
        print(f"  {name:26s} {len(data):>8d} bytes")

    # 复制静态资源（覆盖式合并，不删除已有文件）
    shutil.copytree(STATIC_SRC, DOCS_STATIC, dirs_exist_ok=True)
    # manifest 里的绝对路径改成相对路径，否则部署在 /tripcompass/ 子路径下图标会 404
    mf_src = os.path.join(STATIC_SRC, "manifest.webmanifest")
    with open(mf_src, "r", encoding="utf-8") as f:
        mf = f.read()
    mf = mf.replace('"start_url": "/planner"', '"start_url": "demo/planner.html"')
    mf = mf.replace('"scope": "/"', '"scope": "./"')
    mf = mf.replace('"/static/', '"static/')
    mf = mf.replace('"url": "/planner"', '"url": "demo/planner.html"')
    mf = mf.replace('"url": "/spots"', '"url": "demo/spots.html"')
    with open(os.path.join(ROOT, "docs", "manifest.webmanifest"), "w", encoding="utf-8",
              newline="\n") as f:
        f.write(mf)

    # 交互守卫脚本
    guard = os.path.join(DEMO_DIR, "demo-guard.js")
    with open(guard, "w", encoding="utf-8", newline="\n") as f:
        f.write(GUARD_JS)
    print("导出完成 → docs/demo/")


GUARD_JS = r"""(function () {
  var MSG = "静态演示页：此操作需要后端。想看真实交互，请运行源码（python app.py）或在在线版体验。";
  var box = null, timer = null;
  function toast(msg) {
    if (!box) {
      box = document.createElement("div");
      box.className = "tc-demo-toast";
      document.body.appendChild(box);
    }
    box.textContent = msg;
    box.style.display = "block";
    clearTimeout(timer);
    timer = setTimeout(function () { box.style.display = "none"; }, 3200);
  }
  // 表单提交（采纳方案 / 记账 / 订单 / 预约 / 协商 / 生成行程）一律拦下提示
  document.addEventListener("submit", function (e) {
    e.preventDefault();
    toast(MSG);
  }, true);
  // 站内死链与 JS 触发的接口请求
  document.addEventListener("click", function (e) {
    var a = e.target && e.target.closest ? e.target.closest("a") : null;
    if (!a) return;
    var href = a.getAttribute("href") || "";
    if (href === "javascript:void(0)" || href.charAt(0) === "/") {
      e.preventDefault();
      toast(MSG);
    }
  }, true);
  var realFetch = window.fetch;
  if (realFetch) {
    window.fetch = function (input, init) {
      var url = typeof input === "string" ? input : (input && input.url) || "";
      var isLocal = url.indexOf(location.origin) === 0 || url.charAt(0) === "/" || !/^https?:/i.test(url);
      var needsServer = /\/(api\/|ask|plan|memory\/|trip\/)/.test(url);
      if (isLocal && needsServer) {
        toast(MSG);
        var body = JSON.stringify({ ok: false, error: MSG, answer: MSG, reply: MSG, source: "静态演示" });
        return Promise.resolve(new Response(body, {
          status: 200, headers: { "Content-Type": "application/json" }
        }));
      }
      return realFetch.apply(this, arguments);
    };
  }
  // 内联脚本若直接改页面状态，给出静态提示
  document.documentElement.setAttribute("data-static-demo", "1");
})();
"""

if __name__ == "__main__":
    main()
