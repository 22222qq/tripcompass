# -*- coding: utf-8 -*-
"""天气：Open-Meteo 主源，wttr.in 备用，都失败返回 None。"""

from datetime import datetime, timedelta

import requests

from .constants import CITY_COORDS, WMO


_OPEN_METEO_OK = True


class WeatherTool:
    GEO = "https://geocoding-api.open-meteo.com/v1/search"
    FORECAST = "https://api.open-meteo.com/v1/forecast"
    # wttr.in 备用源（国内网络可达性更好），WWO天气代码 → 中文
    WWO = {
        113: ("晴", "☀"), 116: ("多云", "🌤"), 119: ("多云", "⛅"), 122: ("阴", "☁"),
        143: ("雾", "🌫"), 248: ("雾", "🌫"), 260: ("雾凇", "🌫"),
        176: ("阵雨", "🌦"), 263: ("毛毛雨", "🌦"), 266: ("毛毛雨", "🌦"),
        293: ("小雨", "🌧"), 296: ("小雨", "🌧"), 299: ("中雨", "🌧"), 302: ("中雨", "🌧"),
        305: ("大雨", "🌧"), 308: ("大雨", "🌧"), 353: ("阵雨", "🌦"), 356: ("强阵雨", "⛈"),
        359: ("强阵雨", "⛈"), 179: ("小雪", "🌨"), 323: ("小雪", "🌨"), 326: ("小雪", "🌨"),
        329: ("中雪", "🌨"), 332: ("中雪", "🌨"), 335: ("大雪", "❄"), 338: ("大雪", "❄"),
        227: ("吹雪", "🌨"), 230: ("暴雪", "❄"), 368: ("阵雪", "🌨"), 371: ("阵雪", "🌨"),
        200: ("雷阵雨", "⛈"), 386: ("雷阵雨", "⛈"), 389: ("雷阵雨", "⛈"),
        392: ("雷阵雪", "⛈"), 395: ("雷阵雪", "⛈"),
    }

    def __init__(self):
        self.source = ""

    @staticmethod
    def locate(city):
        c = (city or "").strip().split("(")[0]
        if c in CITY_COORDS:
            return CITY_COORDS[c]
        for key, coord in CITY_COORDS.items():
            if c in key or key.startswith(c):
                return coord
        try:
            geo = requests.get(WeatherTool.GEO,
                               params=dict(name=c, count=1, language="zh"), timeout=8).json()
            if geo.get("results"):
                r0 = geo["results"][0]
                return (r0["latitude"], r0["longitude"])
        except Exception:
            pass
        return None

    def _open_meteo(self, city, start_date, days):
        loc = self.locate(city)
        if not loc:
            return None
        end = (datetime.strptime(start_date, "%Y-%m-%d") + timedelta(days=days - 1)).strftime("%Y-%m-%d")
        data = requests.get(self.FORECAST, params=dict(
            latitude=loc[0], longitude=loc[1],
            daily="weather_code,temperature_2m_max,temperature_2m_min",
            timezone="Asia/Shanghai", start_date=start_date, end_date=end), timeout=8).json()
        daily = data["daily"]
        out = []
        for i in range(days):
            code = daily["weather_code"][i]
            text, icon = WMO.get(int(code), ("未知", "🌡"))
            out.append(dict(date=daily["time"][i], text=text, icon=icon,
                            tmax=round(daily["temperature_2m_max"][i]),
                            tmin=round(daily["temperature_2m_min"][i])))
        self.source = "Open-Meteo"
        return out

    def _wttr(self, city, start_date, days):
        """备用源：wttr.in（免费无Key，提供未来3天，够周末短途演示）"""
        from urllib.parse import quote
        r = requests.get("https://wttr.in/" + quote(city.split("(")[0]),
                         params=dict(format="j1", lang="zh"), timeout=10,
                         headers={"User-Agent": "curl/8.0"})
        by_date = {}
        for w in (r.json().get("weather") or []):
            hourly = w.get("hourly") or []
            h = hourly[4] if len(hourly) > 4 else (hourly[0] if hourly else {})
            code = int(h.get("weatherCode") or 113)
            text, icon = self.WWO.get(code, ("未知", "🌡"))
            by_date[w.get("date")] = dict(text=text, icon=icon,
                                          tmax=round(float(w.get("maxtempC") or 0)),
                                          tmin=round(float(w.get("mintempC") or 0)))
        start = datetime.strptime(start_date, "%Y-%m-%d")
        out = []
        for i in range(days):
            d = (start + timedelta(days=i)).strftime("%Y-%m-%d")
            if d not in by_date:
                return None
            out.append(dict(date=d, **by_date[d]))
        self.source = "wttr.in"
        return out

    def get_forecast(self, city, start_date, days):
        """主源失败自动切备用源；仍失败则返回None，行程照常生成"""
        global _OPEN_METEO_OK
        seq = ([self._open_meteo] if _OPEN_METEO_OK else []) + [self._wttr]
        for fn in seq:
            try:
                out = fn(city, start_date, days)
                if out:
                    return out
            except Exception:
                if fn.__name__ == "_open_meteo":
                    _OPEN_METEO_OK = False   # 本次进程内不再重试，避免每次多等8秒
                continue
        return None
