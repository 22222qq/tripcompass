# -*- coding: utf-8 -*-
"""
行程罗盘 —— 知识库初始化脚本
1. 读取 data/全国著名景点知识库.csv（缺失时才用 data_source.py 内置数据生成）
2. 在 MySQL 中建表 travel_spots 并全量导入
3. 校验导入结果
运行：python init_db.py
"""
import csv
import os

import pymysql

from config import DB, DB_ENABLED
from data_source import SPOTS as ALL_SPOTS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(BASE_DIR, "data", "全国著名景点知识库.csv")

# CSV 是唯一权威数据源（667 条）；data_source.py 里的内置数据只有 282 条旧版，
# 只允许在明确知情时用于重建，避免换机器运行时静默把知识库退化成旧版。
MIN_CSV_ROWS = 600
ALLOW_REBUILD = os.environ.get("TC_ALLOW_REBUILD") == "1"

HEADERS = ["景点名称", "所在城市", "景区评分", "建议游玩时长(小时)", "门票", "参考票价(元)",
           "消费等级", "所属类型", "历史文化", "当地特色美食及由来", "推荐出行方式",
           "附近酒店参考(带价格)", "最佳游览季节", "非遗标签", "非遗体验", "非遗简介", "非遗图片",
           "图片来源", "图片来源链接"]

CREATE_SQL = """
CREATE TABLE IF NOT EXISTS travel_spots (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL COMMENT '景点名称',
    city VARCHAR(50) NOT NULL COMMENT '所在城市',
    rating FLOAT NOT NULL DEFAULT 0 COMMENT '景区评分(高德)',
    duration_hours FLOAT NOT NULL COMMENT '建议游玩时长(小时)',
    ticket_desc VARCHAR(200) COMMENT '门票说明(参考价)',
    ticket_price FLOAT NOT NULL DEFAULT 0 COMMENT '参考票价(元)',
    consume_level VARCHAR(10) COMMENT '消费等级:低/中/高',
    spot_type VARCHAR(10) COMMENT '所属类型:人文/山水/古镇',
    history TEXT COMMENT '历史文化',
    food TEXT COMMENT '当地特色美食及由来',
    transport VARCHAR(200) COMMENT '推荐出行方式',
    hotel TEXT COMMENT '附近酒店参考(带价格)',
    best_season VARCHAR(50) DEFAULT '四季皆宜' COMMENT '最佳游览季节',
    heritage_tag VARCHAR(100) DEFAULT '' COMMENT '非遗标签',
    heritage_info VARCHAR(500) DEFAULT '' COMMENT '非遗体验信息',
    heritage_desc VARCHAR(500) DEFAULT '' COMMENT '非遗技艺简介',
    heritage_img VARCHAR(200) DEFAULT '' COMMENT '非遗配图文件名',
    heritage_credit VARCHAR(200) DEFAULT '' COMMENT '图片来源署名',
    heritage_credit_url VARCHAR(300) DEFAULT '' COMMENT '图片来源链接'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='行程罗盘-景点知识库'
"""


def load_spots():
    """以 data 目录下的 CSV 为准；内置数据只能在 TC_ALLOW_REBUILD=1 时用于重建"""
    if os.path.exists(CSV_PATH):
        with open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))[1:]
        rows = [r for r in rows if len(r) == len(HEADERS) and r[0].strip()]
        if len(rows) < MIN_CSV_ROWS and not ALLOW_REBUILD:
            raise SystemExit(
                f"[错误] CSV 仅 {len(rows)} 条（应≥{MIN_CSV_ROWS}），疑似被截断或误删。\n"
                "       已中止，避免把不完整数据导入数据库。\n"
                "       确认要用现有 CSV 继续，请设置环境变量 TC_ALLOW_REBUILD=1。")
        return rows
    if not ALLOW_REBUILD:
        raise SystemExit(
            f"[错误] 未找到 {CSV_PATH}\n"
            f"       内置 data_source.py 只有 {len(ALL_SPOTS)} 条旧版数据，直接重建会让知识库缺 385 条。\n"
            "       请先恢复 CSV；确认要用内置数据重建，请设置环境变量 TC_ALLOW_REBUILD=1。")
    return [list(r) for r in ALL_SPOTS]


def save_csv():
    if os.path.exists(CSV_PATH):
        print(f"[1/3] 沿用现有CSV: {CSV_PATH}")
        return
    if not ALLOW_REBUILD:
        print(f"[1/3] 未找到CSV，且内置数据仅 {len(ALL_SPOTS)} 条（旧版）。"
              "为避免知识库退化，跳过重建；设置 TC_ALLOW_REBUILD=1 可强制用内置数据生成。")
        return
    os.makedirs(os.path.dirname(CSV_PATH), exist_ok=True)
    with open(CSV_PATH, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(HEADERS)
        writer.writerows(ALL_SPOTS)
    print(f"[1/3] CSV表格已生成: {CSV_PATH}（共{len(ALL_SPOTS)}条，旧版内置数据）")


def import_mysql():
    spots = load_spots()
    con = pymysql.connect(**DB)
    cur = con.cursor()
    cur.execute(CREATE_SQL)
    try:  # 旧表无 best_season 列时自动补齐
        cur.execute("ALTER TABLE travel_spots ADD COLUMN best_season VARCHAR(50) DEFAULT '四季皆宜' COMMENT '最佳游览季节'")
    except pymysql.err.OperationalError:
        pass
    try:  # 旧表无 rating 列时自动补齐
        cur.execute("ALTER TABLE travel_spots ADD COLUMN rating FLOAT NOT NULL DEFAULT 0 COMMENT '景区评分(高德)'")
    except pymysql.err.OperationalError:
        pass
    try:  # 旧表无非遗字段时自动补齐
        cur.execute("ALTER TABLE travel_spots ADD COLUMN heritage_tag VARCHAR(100) DEFAULT '' COMMENT '非遗标签'")
    except pymysql.err.OperationalError:
        pass
    try:
        cur.execute("ALTER TABLE travel_spots ADD COLUMN heritage_info VARCHAR(500) DEFAULT '' COMMENT '非遗体验信息'")
    except pymysql.err.OperationalError:
        pass
    try:
        cur.execute("ALTER TABLE travel_spots ADD COLUMN heritage_desc VARCHAR(500) DEFAULT '' COMMENT '非遗技艺简介'")
    except pymysql.err.OperationalError:
        pass
    try:
        cur.execute("ALTER TABLE travel_spots ADD COLUMN heritage_img VARCHAR(200) DEFAULT '' COMMENT '非遗配图文件名'")
    except pymysql.err.OperationalError:
        pass
    try:
        cur.execute("ALTER TABLE travel_spots ADD COLUMN heritage_credit VARCHAR(200) DEFAULT '' COMMENT '图片来源署名'")
    except pymysql.err.OperationalError:
        pass
    try:
        cur.execute("ALTER TABLE travel_spots ADD COLUMN heritage_credit_url VARCHAR(300) DEFAULT '' COMMENT '图片来源链接'")
    except pymysql.err.OperationalError:
        pass
    cur.execute("TRUNCATE TABLE travel_spots")
    sql = """INSERT INTO travel_spots
             (name, city, rating, duration_hours, ticket_desc, ticket_price,
              consume_level, spot_type, history, food, transport, hotel, best_season,
              heritage_tag, heritage_info, heritage_desc, heritage_img,
              heritage_credit, heritage_credit_url)
             VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"""
    cur.executemany(sql, spots)
    con.commit()

    cur.execute("SELECT COUNT(*) FROM travel_spots")
    total = cur.fetchone()[0]
    cur.execute("SELECT spot_type, COUNT(*) FROM travel_spots GROUP BY spot_type")
    type_stat = cur.fetchall()
    cur.execute("SELECT city, COUNT(*) FROM travel_spots GROUP BY city ORDER BY 2 DESC LIMIT 5")
    city_stat = cur.fetchall()
    con.close()
    print(f"[2/3] MySQL导入完成: travel_spots 表共 {total} 条")
    print(f"      类型分布: {dict(type_stat)}")
    print(f"      城市TOP5: {city_stat}")


def verify():
    con = pymysql.connect(**DB)
    cur = con.cursor()
    cur.execute("""SELECT COUNT(*) FROM travel_spots
                   WHERE spot_type NOT IN ('人文','山水','古镇')
                      OR ticket_price < 0 OR duration_hours <= 0
                      OR rating < 0 OR rating > 5
                      OR name IS NULL OR name = ''
                      OR best_season IS NULL OR best_season = ''""")
    bad = cur.fetchone()[0]
    cur.execute("SELECT id, name, city, ticket_price, spot_type, best_season "
                "FROM travel_spots ORDER BY id DESC LIMIT 3")
    rows = cur.fetchall()
    con.close()
    for row in rows:
        print("      样例:", row)
    print(f"[3/3] 数据校验: {'全部通过' if bad == 0 else f'发现{bad}条异常!'}")


if __name__ == "__main__":
    save_csv()
    if not DB_ENABLED:
        print("[跳过MySQL] 未在.env/环境变量中配置 TC_DB_PASSWORD。")
        print("         CSV离线库已更新，系统无需数据库也能运行；需要导入MySQL请先配置密码。")
    else:
        import_mysql()
        verify()
