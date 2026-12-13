# -*- coding: utf-8 -*-
"""知识库：MySQL 优先，连不上自动降级本地 CSV。

所有景点数据只能来自这里，大模型不允许新增景点。
"""

import csv
import logging
import time

import pymysql

from config import CSV_PATH, DB, DB_ENABLED

from .constants import SHANXI_CITIES, _CSV_MAP


_DB_STATE = {"online": None, "retry_at": 0.0}


_DB_RETRY_COOLDOWN = 60.0


_ALL_SPOTS = {"rows": None, "ts": 0.0, "source": ""}


_ALL_SPOTS_TTL = 300.0


def _raw_query(sql, args=None):
    con = pymysql.connect(**DB)
    try:
        with con.cursor() as cur:
            cur.execute(sql, args or ())
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        con.close()


def db_available():
    """三态探测 + 失败冷却：数据库不可达时 60 秒内直接走 CSV，不再逐请求白等超时。"""
    if not DB_ENABLED:
        return False
    now = time.time()
    if _DB_STATE["online"] is True:
        return True
    if _DB_STATE["online"] is False and now < _DB_STATE["retry_at"]:
        return False
    try:
        con = pymysql.connect(**DB)
        try:
            with con.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        finally:
            con.close()
        _DB_STATE["online"] = True
        return True
    except Exception as exc:
        _DB_STATE["online"] = False
        _DB_STATE["retry_at"] = now + _DB_RETRY_COOLDOWN
        logging.warning("MySQL 不可达，%.0f 秒内改用本地CSV兜底：%s", _DB_RETRY_COOLDOWN, exc)
        return False


def _mark_db_down(exc):
    _DB_STATE["online"] = False
    _DB_STATE["retry_at"] = time.time() + _DB_RETRY_COOLDOWN
    logging.warning("MySQL 查询失败，改用本地CSV兜底：%s", exc)


class KnowledgeBase:
    COLUMNS = ("id, name, city, rating, duration_hours, ticket_desc, ticket_price, "
               "consume_level, spot_type, history, food, transport, hotel, best_season, "
               "heritage_tag, heritage_info, heritage_desc, heritage_img, heritage_credit, heritage_credit_url")

    def __init__(self):
        self.source = "MySQL知识库" if DB_ENABLED else "本地CSV离线库"

    @staticmethod
    def _online_query(sql, args=None):
        return _raw_query(sql, args)

    @staticmethod
    def _csv_rows():
        """读取本地CSV兜底库（utf-8-sig，Excel导出的格式）"""
        rows = []
        with open(CSV_PATH, "r", encoding="utf-8-sig", newline="") as f:
            for i, r in enumerate(csv.DictReader(f), start=1):
                item = {"id": i}
                for cn, en in _CSV_MAP.items():
                    item[en] = r.get(cn, "")
                # 数值字段转型（CSV里都是字符串）
                try:
                    item["duration_hours"] = float(item["duration_hours"] or 0)
                except ValueError:
                    item["duration_hours"] = 0.0
                try:
                    item["ticket_price"] = float(item["ticket_price"] or 0)
                except ValueError:
                    item["ticket_price"] = 0.0
                try:
                    item["rating"] = float(item["rating"] or 0)
                except ValueError:
                    item["rating"] = 0.0
                rows.append(item)
        return rows

    def _offline_source(self):
        if not DB_ENABLED:
            return "本地CSV离线库（未配置TC_DB_PASSWORD）"
        return "本地CSV离线库（数据库不可达，已自动降级）"

    def _query(self, sql, args=None):
        """统一查询入口：MySQL可用走数据库，任何异常降级CSV并记录原因"""
        if db_available():
            try:
                rows = self._online_query(sql, args)
                self.source = "MySQL知识库"
                return rows
            except Exception as exc:
                _mark_db_down(exc)
        self.source = self._offline_source()
        return self._csv_rows()

    def get_cities(self):
        if db_available():
            try:
                cities = [r["city"] for r in self._online_query(
                    "SELECT DISTINCT city FROM travel_spots ORDER BY city")]
                self.source = "MySQL知识库"
                return cities
            except Exception as exc:
                _mark_db_down(exc)
        self.source = self._offline_source()
        return sorted({r["city"] for r in self._csv_rows()})

    def find_spots(self, city):
        c = (city or "").strip()
        if db_available():
            try:
                rows = self._online_query(
                    "SELECT " + self.COLUMNS + " FROM travel_spots "
                    "WHERE city LIKE CONCAT('%%', %s, '%%') ORDER BY id", c)
                self.source = "MySQL知识库"
                return rows
            except Exception as exc:
                _mark_db_down(exc)
        self.source = self._offline_source()
        return [r for r in self._csv_rows() if c in r["city"]]

    def all_spots(self):
        now = time.time()
        if _ALL_SPOTS["rows"] is not None and now - _ALL_SPOTS["ts"] < _ALL_SPOTS_TTL:
            self.source = _ALL_SPOTS["source"]
            return _ALL_SPOTS["rows"]
        rows = self._query("SELECT " + self.COLUMNS + " FROM travel_spots ORDER BY id")
        _ALL_SPOTS.update(rows=rows, ts=now, source=self.source)
        return rows


def city_base(name):
    """去掉“晋中(平遥)”这类括号后缀，得到地级市名"""
    return str(name or "").split("(")[0].split("（")[0].strip()


def is_shanxi(name):
    return city_base(name) in SHANXI_CITIES


def shanxi_spots(rows):
    return [r for r in rows if is_shanxi(r.get("city"))]
