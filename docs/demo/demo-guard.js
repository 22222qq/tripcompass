(function () {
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
