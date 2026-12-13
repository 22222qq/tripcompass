# -*- coding: utf-8 -*-
"""地理工具：坐标缓存、高德补全、球面距离。"""

import json
import math

import requests

from config import AMAP_KEY, GEO_CACHE_PATH

from .weather import WeatherTool


def _gcj02_to_wgs84(lng, lat):
    """高德/腾讯坐标(GCJ-02)转GPS坐标(WGS-84)，标准偏移逆算法"""
    a, ee = 6378245.0, 0.00669342162296594323

    def out_of_china(lng, lat):
        return not (73.66 < lng < 135.05 and 3.86 < lat < 53.55)

    def t_lat(x, y):
        r = -100 + 2*x - 3*y + 0.2*y*y + 0.1*x*y + 0.2*math.sqrt(abs(x))
        r += (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi)) * 2/3
        r += (20*math.sin(y*math.pi) + 40*math.sin(y/3*math.pi)) * 2/3
        r += (160*math.sin(y/12*math.pi) + 320*math.sin(y*math.pi/30)) * 2/3
        return r

    def t_lng(x, y):
        r = 300 + x + 2*y + 0.1*x*x + 0.1*x*y + 0.1*math.sqrt(abs(x))
        r += (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi)) * 2/3
        r += (20*math.sin(x*math.pi) + 40*math.sin(x/3*math.pi)) * 2/3
        r += (150*math.sin(x/12*math.pi) + 300*math.sin(x/30*math.pi)) * 2/3
        return r

    if out_of_china(lng, lat):
        return lat, lng
    dlat = t_lat(lng - 105.0, lat - 35.0)
    dlng = t_lng(lng - 105.0, lat - 35.0)
    radlat = lat / 180.0 * math.pi
    magic = math.sin(radlat)
    magic = 1 - ee * magic * magic
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((a*(1-ee)) / (magic*sqrtmagic) * math.pi)
    dlng = (dlng * 180.0) / (a / sqrtmagic * math.cos(radlat) * math.pi)
    return lat - dlat, lng - dlng


def haversine_km(p1, p2):
    """两点球面距离(公里)"""
    r = 6371.0
    lat1, lng1, lat2, lng2 = map(math.radians, [p1[0], p1[1], p2[0], p2[1]])
    h = (math.sin((lat2-lat1)/2)**2 +
         math.cos(lat1)*math.cos(lat2)*math.sin((lng2-lng1)/2)**2)
    return 2*r*math.asin(math.sqrt(h))


class GeoTool:
    def __init__(self):
        try:
            with open(GEO_CACHE_PATH, "r", encoding="utf-8") as f:
                self.cache = json.load(f)
        except Exception:
            self.cache = {}

    def locate_spot(self, spot):
        """景点坐标：先查内置缓存，再用高德Key在线补全，最后回退到城市坐标"""
        name = spot["name"]
        if name in self.cache:
            return tuple(self.cache[name])
        if AMAP_KEY:
            try:
                r = requests.get("https://restapi.amap.com/v3/geocode/geo", params=dict(
                    address=name.split("(")[0].split("·")[0],
                    city=spot["city"].split("(")[0], key=AMAP_KEY), timeout=8).json()
                geos = r.get("geocodes") or []
                if geos and geos[0].get("location"):
                    lng, lat = map(float, geos[0]["location"].split(","))
                    lat, lng = _gcj02_to_wgs84(lng, lat)   # 统一为WGS84
                    self.cache[name] = [lat, lng]
                    return lat, lng
            except Exception:
                pass
        return WeatherTool.locate(spot["city"])   # 城市级兜底

    def order_route(self, spots, city):
        """
        同一天内按地理位置最近邻排序，减少来回奔波。
        起点取离城市中心最近的景点，之后每次选最近的未排景点。
        返回 (排好序的景点, 每段公里数列表, 总公里数)；坐标缺失时返回原顺序。
        coords: dict id -> (lat,lng)
        """
        coords = {s["id"]: self.locate_spot(s) for s in spots}
        center = WeatherTool.locate(city)
        if not all(coords.values()) or len(spots) <= 1:
            return spots, [0.0]*(len(spots)-1), 0.0
        remaining = list(spots)
        if center:
            first = min(remaining, key=lambda s: haversine_km(center, coords[s["id"]]))
        else:
            first = remaining[0]
        ordered = [first]
        remaining.remove(first)
        legs = []
        while remaining:
            cur = coords[ordered[-1]["id"]]
            nxt = min(remaining, key=lambda s: haversine_km(cur, coords[s["id"]]))
            legs.append(round(haversine_km(cur, coords[nxt["id"]]), 1))
            ordered.append(nxt)
            remaining.remove(nxt)
        return ordered, legs, round(sum(legs), 1)
