# -*- coding: utf-8 -*-
"""
====================================================================
行程罗盘 —— 本地持久化层
====================================================================
只做两件事，全部落在 data/ 目录，不依赖数据库：
  1. 行程存档：生成方案后落盘为 data/plans/<token>.json，
     供只读分享链接、日历导出、变化替换后重新加载使用；
  2. 偏好记忆：data/user_prefs.json 按浏览器匿名ID保存用户
     明确同意记住的偏好，可随时一键清除。

匿名ID仅为随机32位串，不含账号、手机号等任何身份信息。
====================================================================
"""
import json
import os
import threading
import uuid
from datetime import datetime

import config

DATA_DIR = os.path.join(config.BASE_DIR, "data")
PLAN_DIR = os.path.join(DATA_DIR, "plans")
COLLAB_DIR = os.path.join(DATA_DIR, "collab")
PREFS_PATH = os.path.join(DATA_DIR, "user_prefs.json")
_LOCK = threading.Lock()


def _ensure_dirs():
    os.makedirs(PLAN_DIR, exist_ok=True)


def new_token():
    return uuid.uuid4().hex


def save_plan(token, result):
    """覆盖写入某次行程（同一token反复采纳变更时保持分享链接不变）。
    先写临时文件再原子替换，避免进程中断留下半截 JSON。"""
    _ensure_dirs()
    path = os.path.join(PLAN_DIR, token + ".json")
    tmp = path + ".tmp"
    with _LOCK:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    return token


def load_plan(token):
    if not token or not token.isalnum():
        return None
    path = os.path.join(PLAN_DIR, token + ".json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def list_plans():
    """遍历全部行程存档，供定时播报批量扫描。
    读不出来的坏档直接跳过——一条脏数据不能把整批推送带崩。"""
    _ensure_dirs()
    items = []
    for name in sorted(os.listdir(PLAN_DIR)):
        if not name.endswith(".json"):
            continue
        token = name[:-5]
        if not token.isalnum():
            continue
        result = load_plan(token)
        if result:
            items.append((token, result))
    return items


def _atomic_write_json(path, data, indent=None):
    """先写临时文件再原子替换：多人同时提交投票时，不会读到半截 JSON。"""
    tmp = path + ".tmp"
    with _LOCK:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=indent, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)


def load_collab(token):
    """读取某条行程的协同记录（同行人日期与投票）。没有就返回空表，
    而不是 None——调用方不需要为「第一次有人参与」写特判。"""
    if not token or not token.isalnum():
        return {"members": {}}
    path = os.path.join(COLLAB_DIR, token + ".json")
    if not os.path.exists(path):
        return {"members": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
    except Exception:
        return {"members": {}}
    data.setdefault("members", {})
    return data


def save_collab(token, data):
    if not token or not token.isalnum():
        return None
    os.makedirs(COLLAB_DIR, exist_ok=True)
    data = dict(data or {})
    data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    _atomic_write_json(os.path.join(COLLAB_DIR, token + ".json"), data, indent=1)
    return data


def _read_prefs():
    if not os.path.exists(PREFS_PATH):
        return {}
    try:
        with open(PREFS_PATH, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _write_prefs(data):
    _ensure_dirs()
    with _LOCK:
        with open(PREFS_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)


def get_prefs(uid):
    """返回该浏览器已同意保存的偏好；无记录返回None"""
    if not uid:
        return None
    item = _read_prefs().get(uid)
    return item if item and item.get("consent") else None


def save_prefs(uid, data):
    all_prefs = _read_prefs()
    all_prefs[uid] = dict(
        prefs=list(data.get("prefs") or [])[:3],
        pace=data.get("pace") or "适中",
        companions=list(data.get("companions") or [])[:3],
        summary=str(data.get("summary") or "")[:40],
        consent=True,
        updated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )
    _write_prefs(all_prefs)
    return all_prefs[uid]


def delete_prefs(uid):
    if not uid:
        return
    all_prefs = _read_prefs()
    if uid in all_prefs:
        all_prefs.pop(uid)
        _write_prefs(all_prefs)
