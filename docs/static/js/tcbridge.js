/**
 * 原生桥接的薄封装。网页只认 window.TC，不直接碰 Android 注入的 TCBridge。
 * 在浏览器里打开时 TC.available() 为 false，所有按钮自动隐藏，Web 版行为零改动。
 */
(function () {
    var bridge = window.TCBridge || null;
    var native = false;
    if (bridge && typeof bridge.available === 'function') {
        try { native = !!bridge.available(); } catch (e) { native = false; }
    }
    if (native) {
        document.documentElement.classList.add('tc-native');
    }

    function call(name, args) {
        if (!native || typeof bridge[name] !== 'function') return false;
        try {
            bridge[name].apply(bridge, args);
            return true;
        } catch (e) {
            return false;
        }
    }

    window.TC = {
        available: function () { return native; },
        notify: function (title, body) {
            return call('notify', [String(title || ''), String(body || '')]);
        },
        calendar: function (title, location, startMs, endMs, desc) {
            return call('addCalendar', [
                String(title || ''), String(location || ''),
                Number(startMs) || 0, Number(endMs) || 0, String(desc || '')
            ]);
        },
        share: function (text) { return call('share', [String(text || '')]); },
        toast: function (msg) { return call('toast', [String(msg || '')]); },
        serverUrl: function () {
            if (!native || typeof bridge.serverUrl !== 'function') return '';
            try { return String(bridge.serverUrl()); } catch (e) { return ''; }
        },
        openSettings: function () { return call('openSettings', []); }
    };
})();
