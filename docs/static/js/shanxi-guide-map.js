/* 山西十一城地图：同一套版式，三种主题（美食 / 特产 / 景观）
   - 配色随 data-theme 变化
   - 城市标签为「城市名 + 代表物」双行
   - 三页各 4 枚实拍圆图钉，按 slot 停靠左右两侧并带引线 */
(function () {
    var geoPromise = null;
    var SVG_NS = 'http://www.w3.org/2000/svg';

    var THEMES = {
        food: {
            area: '#3a2318', areaHover: '#6a4029', areaActive: '#7a4a2c',
            scale: ['#2a1810', '#331d14', '#3d2318', '#47291c'],
            border: 'rgba(238, 190, 138, .52)', borderHover: '#ffe3bd',
            label: '#f6e3c8', mark: '#f2a86c', markActive: '#ffd7a8'
        },
        product: {
            area: '#33290f', areaHover: '#5c4a1c', areaActive: '#6a5520',
            scale: ['#2a220e', '#322811', '#3a2e14', '#423417'],
            border: 'rgba(226, 195, 126, .55)', borderHover: '#ffeec4',
            label: '#f2e2bb', mark: '#e6c67a', markActive: '#ffdf9a'
        },
        spot: {
            area: '#1b303a', areaHover: '#33565a', areaActive: '#55543c',
            scale: ['#16262e', '#1a2d36', '#1f343e', '#243b46'],
            border: 'rgba(214, 183, 122, .58)', borderHover: '#f6e6c4',
            label: '#ecdab4', mark: '#8fd0d4', markActive: '#bff0f2'
        }
    };

    function loadGeo() {
        if (!geoPromise) {
            geoPromise = fetch('/static/maps/shanxi.json')
                .then(function (r) {
                    if (!r.ok) throw new Error('map data unavailable');
                    return r.json();
                });
        }
        return geoPromise;
    }

    function parseJSON(el, attr, fallback) {
        try { return JSON.parse(el.dataset[attr] || ''); } catch (e) { return fallback; }
    }

    function init(root) {
        var canvas = root.querySelector('.map-canvas');
        var status = root.querySelector('[data-map-status]');
        var reset = root.querySelector('[data-map-reset]');
        var cityEl = root.querySelector('[data-current-city]');
        var countEl = root.querySelector('[data-current-count]');
        var markEl = root.querySelector('[data-current-mark]');
        var pinsEl = root.querySelector('[data-map-pins]');
        var linksEl = root.querySelector('[data-map-links]');
        var buttons = Array.prototype.slice.call(root.querySelectorAll('[data-map-city]'));
        var hots = Array.prototype.slice.call(root.querySelectorAll('[data-hot-city]'));
        var unit = root.dataset.unit || '';
        var noun = root.dataset.noun || '';
        var themeName = root.dataset.theme || 'spot';
        var theme = THEMES[themeName] || THEMES.spot;
        var marks = parseJSON(root, 'marks', {});
        var pins = parseJSON(root, 'pins', []);
        var pinBase = root.dataset.pinBase || '/static/img/food/';
        var total = buttons.reduce(function (n, b) { return n + Number(b.dataset.count || 0); }, 0);
        var counts = {};
        var centers = [];
        var centerMap = {};
        var chart = null;
        var current = 'all';

        buttons.forEach(function (b) { counts[b.dataset.mapCity] = Number(b.dataset.count || 0); });

        function serif() { return '"Noto Serif SC", "Songti SC", serif'; }

        // 窄屏只保留城市名，避免「城市 + 代表物」两行挤成一团
        function narrow() { return (canvas.clientWidth || 900) < 560; }

        function labelStyle(fs) {
            var small = fs - 2;
            return {
                show: true,
                formatter: function (p) {
                    var city = p.name.replace('市', '');
                    var m = narrow() ? null : marks[city];
                    return m ? ('{c|' + city + '}\n{s|' + m[1] + '}') : ('{c|' + city + '}');
                },
                color: theme.label,
                fontSize: fs,
                fontWeight: 600,
                fontFamily: serif(),
                rich: {
                    c: {
                        color: theme.label, fontSize: fs, fontWeight: 600, fontFamily: serif(),
                        align: 'center', lineHeight: fs + 4,
                        textBorderColor: 'rgba(4, 8, 16, .92)', textBorderWidth: 2.5
                    },
                    s: {
                        color: theme.mark, fontSize: small, fontFamily: serif(),
                        align: 'center', lineHeight: small + 4, padding: [2, 0, 0, 0],
                        textBorderColor: 'rgba(4, 8, 16, .9)', textBorderWidth: 2
                    }
                }
            };
        }

        function labelActiveStyle(fs) {
            var small = fs - 1;
            return {
                show: true,
                formatter: function (p) {
                    var city = p.name.replace('市', '');
                    var m = narrow() ? null : marks[city];
                    return m ? ('{ca|' + city + '}\n{sa|' + m[1] + '}') : ('{ca|' + city + '}');
                },
                rich: {
                    ca: {
                        color: '#fff6e2', fontSize: fs + 1, fontWeight: 700, fontFamily: serif(),
                        align: 'center', lineHeight: fs + 6,
                        backgroundColor: 'rgba(9, 16, 29, .92)',
                        borderColor: 'rgba(232, 202, 146, .7)', borderWidth: 1, borderRadius: 5,
                        padding: [3, 7]
                    },
                    sa: {
                        color: theme.markActive, fontSize: small, fontFamily: serif(),
                        align: 'center', lineHeight: small + 4, padding: [3, 0, 0, 0],
                        textBorderColor: 'rgba(4, 8, 16, .95)', textBorderWidth: 2.5
                    }
                }
            };
        }

        function chartData() {
            return Object.keys(counts).map(function (city) {
                var on = current === city;
                return {
                    name: city + '市',
                    value: counts[city],
                    itemStyle: on ? {
                        areaColor: theme.areaActive,
                        borderColor: theme.borderHover,
                        borderWidth: 1.7,
                        shadowColor: 'rgba(248, 233, 196, .38)',
                        shadowBlur: 26,
                        shadowOffsetY: 3
                    } : undefined,
                    label: on ? labelActiveStyle(labelSize()) : undefined
                };
            });
        }

        function labelSize() {
            var w = canvas.clientWidth || 900;
            return w < 480 ? 10.5 : (w < 720 ? 11 : 11.5);
        }

        function option() {
            var max = Math.max.apply(null, Object.keys(counts).map(function (c) { return counts[c]; }).concat([1]));
            return {
                backgroundColor: 'transparent',
                animationDuration: 700,
                animationEasing: 'cubicOut',
                tooltip: {
                    trigger: 'item',
                    confine: true,
                    backgroundColor: 'rgba(10, 17, 29, .96)',
                    borderColor: 'rgba(226, 195, 138, .45)',
                    borderWidth: 1,
                    padding: [9, 12],
                    textStyle: { color: '#efe3c8', fontSize: 12.5 },
                    formatter: function (p) {
                        var city = p.name.replace('市', '');
                        var m = marks[city];
                        return '<b style="font-size:13.5px;letter-spacing:.08em">' + city + '</b>'
                            + (m ? '<span style="color:' + theme.mark + ';margin-left:6px">' + m[1] + '</span>' : '')
                            + '<br>' + (counts[city] || 0) + ' ' + unit + noun
                            + '<br><span style="color:#a08a63">点击查看城市内容</span>';
                    }
                },
                visualMap: {
                    show: false,
                    seriesIndex: 0,
                    min: 0,
                    max: max,
                    inRange: { color: theme.scale }
                },
                series: [{
                    name: noun,
                    type: 'map',
                    map: 'shanxi',
                    selectedMode: false,
                    roam: false,
                    layoutCenter: ['50%', '50%'],
                    layoutSize: '96%',
                    data: chartData(),
                    label: labelStyle(labelSize()),
                    labelLayout: { hideOverlap: false },
                    itemStyle: {
                        areaColor: theme.area,
                        borderColor: theme.border,
                        borderWidth: 1,
                        shadowColor: 'rgba(0, 0, 0, .55)',
                        shadowBlur: 10,
                        shadowOffsetY: 3
                    },
                    emphasis: {
                        label: { show: true },
                        itemStyle: {
                            areaColor: theme.areaHover,
                            borderColor: theme.borderHover,
                            borderWidth: 1.4,
                            shadowColor: 'rgba(240, 210, 150, .42)',
                            shadowBlur: 22
                        }
                    }
                }]
            };
        }

        function cityPixel(city) {
            var c = centerMap[city];
            if (!c || !c.pt || !chart) return null;
            return chart.convertToPixel({ seriesIndex: 0 }, c.pt);
        }

        function renderOrbs() {
            if (!chart) return;
            Array.prototype.forEach.call(canvas.querySelectorAll('.map-orb'), function (n) { n.remove(); });
            centers.forEach(function (item) {
                if (!item.pt) return;
                var px = chart.convertToPixel({ seriesIndex: 0 }, item.pt);
                if (!px) return;
                var dot = document.createElement('i');
                dot.className = 'map-orb';
                var amount = counts[item.city] || 0;
                var size = 6 + Math.min(7, amount / 2.6);
                dot.style.left = px[0] + 'px';
                dot.style.top = px[1] + 'px';
                dot.style.width = size + 'px';
                dot.style.height = size + 'px';
                dot.style.animationDelay = (Math.random() * 3.4).toFixed(2) + 's';
                if (current !== 'all' && current !== item.city) dot.style.opacity = '.22';
                canvas.appendChild(dot);
            });
        }

        /* 图钉：按 slot 停靠左右两侧（l1/l2/r1/r2），无 slot 时从城市中心向外推开 */
        var SLOTS = {
            l1: [0.125, 0.30], l2: [0.125, 0.72],
            r1: [0.885, 0.34], r2: [0.885, 0.72],
            t1: [0.5, 0.12], b1: [0.5, 0.9]
        };

        function renderPins() {
            if (!pinsEl || !linksEl) return;
            pinsEl.innerHTML = '';
            linksEl.innerHTML = '';
            if (!pins.length || !chart) return;
            if (canvas.clientWidth < 560) { pinsEl.hidden = true; return; }
            pinsEl.hidden = false;

            var w = canvas.clientWidth, h = canvas.clientHeight;
            var cx = w / 2, cy = h / 2;
            var dist = Math.max(96, Math.min(150, Math.max(w, h) * 0.24));

            pins.forEach(function (pin) {
                var pt = cityPixel(pin.city);
                if (!pt) return;

                var px, py;
                var slot = SLOTS[pin.slot];
                if (slot) {
                    px = slot[0] * w;
                    py = slot[1] * h;
                } else {
                    var dx = pt[0] - cx, dy = pt[1] - cy;
                    var len = Math.sqrt(dx * dx + dy * dy) || 1;
                    px = pt[0] + (dx / len) * dist;
                    py = pt[1] + (dy / len) * dist;
                }
                px = Math.max(58, Math.min(w - 58, px));
                py = Math.max(56, Math.min(h - 66, py));

                // 轻弧线比直线更“讲解”，也弱化了多条引线交叉的杂乱感
                var mx = (pt[0] + px) / 2, my = (pt[1] + py) / 2;
                var nx = -(py - pt[1]), ny = (px - pt[0]);
                var nl = Math.sqrt(nx * nx + ny * ny) || 1;
                var bend = 16;
                var cx2 = mx + (nx / nl) * bend, cy2 = my + (ny / nl) * bend;

                var line = document.createElementNS(SVG_NS, 'path');
                line.setAttribute('d', 'M' + pt[0].toFixed(1) + ' ' + pt[1].toFixed(1) +
                    ' Q' + cx2.toFixed(1) + ' ' + cy2.toFixed(1) +
                    ' ' + px.toFixed(1) + ' ' + py.toFixed(1));
                line.setAttribute('class', 'map-link');
                line.dataset.pinCity = pin.city;
                linksEl.appendChild(line);

                var dot = document.createElementNS(SVG_NS, 'circle');
                dot.setAttribute('cx', pt[0].toFixed(1));
                dot.setAttribute('cy', pt[1].toFixed(1));
                dot.setAttribute('r', '2.6');
                dot.setAttribute('class', 'map-link-dot');
                linksEl.appendChild(dot);

                var fig = document.createElement('figure');
                fig.className = pin.img ? 'map-pin' : 'map-pin seal';
                fig.dataset.pinCity = pin.city;
                fig.style.left = px + 'px';
                fig.style.top = py + 'px';
                var ring = pin.img
                    ? '<span class="pin-ring"><img src="' + pinBase + pin.img + '" alt="' + pin.name + '" loading="lazy"></span>'
                    : '<span class="pin-ring"><span class="pin-glyph">' + (pin.seal || '·') + '</span></span>';
                fig.innerHTML = ring +
                    '<figcaption><b>' + pin.name + '</b><i>' + pin.note + '</i></figcaption>';
                fig.addEventListener('click', function () { select(pin.city); });
                pinsEl.appendChild(fig);
            });
            paintPinFocus();
        }

        function paintPinFocus() {
            if (!pinsEl) return;
            Array.prototype.forEach.call(pinsEl.querySelectorAll('.map-pin'), function (f) {
                var on = current === 'all' || f.dataset.pinCity === current;
                f.classList.toggle('dim', !on);
            });
            Array.prototype.forEach.call(linksEl.querySelectorAll('.map-link'), function (l) {
                l.classList.toggle('dim', current !== 'all' && l.dataset.pinCity !== current);
            });
        }

        function paintSelection() {
            if (!chart) return;
            chart.setOption({ series: [{ data: chartData(), label: labelStyle(labelSize()) }] });
            renderOrbs();
            paintPinFocus();
        }

        function select(city) {
            current = city || 'all';
            var isAll = current === 'all';
            var amount = isAll ? total : (counts[current] || 0);
            cityEl.textContent = isAll ? '山西全省' : current;
            countEl.textContent = '共 ' + amount + ' ' + unit + noun;
            if (markEl) {
                var m = !isAll && marks[current];
                markEl.textContent = m ? (m[0] + ' · ' + m[1]) : '';
                markEl.hidden = !m;
            }
            reset.classList.toggle('active', isAll);
            buttons.forEach(function (b) {
                b.classList.toggle('active', b.dataset.mapCity === current);
                b.setAttribute('aria-pressed', b.dataset.mapCity === current ? 'true' : 'false');
            });
            hots.forEach(function (b) {
                b.classList.toggle('active', b.dataset.hotCity === current);
            });
            paintSelection();
            root.dispatchEvent(new CustomEvent('citychange', {
                bubbles: true,
                detail: { city: current }
            }));
        }

        reset.addEventListener('click', function () { select('all'); });
        buttons.forEach(function (b) {
            b.addEventListener('click', function () { select(b.dataset.mapCity); });
        });
        hots.forEach(function (b) {
            b.addEventListener('click', function () { select(b.dataset.hotCity); });
        });

        function fail() {
            if (status) {
                status.textContent = '地图暂未加载，可从右侧城市列表继续浏览';
                status.classList.add('error');
            }
        }

        if (typeof echarts === 'undefined') { fail(); return; }

        loadGeo().then(function (geojson) {
            echarts.registerMap('shanxi', geojson);
            centers = geojson.features.map(function (f) {
                return {
                    city: (f.properties.name || '').replace('市', ''),
                    pt: f.properties.center || f.properties.centroid
                };
            });
            centers.forEach(function (c) { centerMap[c.city] = c; });
            chart = echarts.init(canvas, null, { renderer: 'canvas' });
            chart.setOption(option());
            chart.on('click', function (params) {
                if (params.seriesType === 'map' && params.name) {
                    select(params.name.replace('市', ''));
                }
            });
            if (status) status.hidden = true;
            root.classList.add('map-ready');
            renderOrbs();
            renderPins();
            if (window.ResizeObserver) {
                var observer = new ResizeObserver(function () {
                    chart.resize();
                    chart.setOption({ series: [{ data: chartData(), label: labelStyle(labelSize()) }] });
                    renderOrbs();
                    renderPins();
                });
                observer.observe(canvas);
            } else {
                window.addEventListener('resize', function () {
                    chart.resize();
                    renderOrbs();
                    renderPins();
                });
            }
        }).catch(fail);
    }

    function boot() {
        document.querySelectorAll('[data-map-explorer]').forEach(init);
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
})();
