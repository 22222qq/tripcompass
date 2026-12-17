/* 行程罗盘 Service Worker
 * 目标只有两个，不做花活：
 *   1. 断网时打开 App 能看到「离线页 + 最近一次访问过的行程」；
 *   2. 静态资源走缓存，弱网（景区信号差）时不至于每次白屏。
 * 刻意**不缓存**接口与动态数据：行程、天气、变更提醒必须是最新的，
 * 宁可显示离线页，也不能拿旧数据骗用户。
 */
const VERSION = 'tc-v1';
const SHELL = [
  '/offline',
  '/static/css/style.css',
  '/static/css/theme.css',
  '/static/css/mobile.css',
  '/static/manifest.webmanifest',
  '/static/img/icon-192.png'
];

self.addEventListener('install', (e) => {
  e.waitUntil(
    caches.open(VERSION)
      .then((c) => Promise.allSettled(SHELL.map((u) => c.add(u))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;

  // 页面导航：先网络，失败再用缓存页，最后兜底离线页
  if (req.mode === 'navigate') {
    e.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(VERSION).then((c) => c.put(req, copy)).catch(() => {});
          return res;
        })
        .catch(() => caches.match(req, { ignoreSearch: true })
          .then((hit) => hit || caches.match('/offline')))
    );
    return;
  }

  // 静态资源：先缓存（快），同时后台不主动刷新，避免弱网反复请求
  if (url.pathname.startsWith('/static/')) {
    e.respondWith(
      caches.match(req, { ignoreSearch: true }).then((hit) => hit || fetch(req).then((res) => {
        const copy = res.clone();
        caches.open(VERSION).then((c) => c.put(req, copy)).catch(() => {});
        return res;
      }).catch(() => new Response('', { status: 504, statusText: 'offline' })))
    );
  }
  // 其余（/ask、/api/*、/trip/*/apply 等）一律走网络，不落缓存
});
