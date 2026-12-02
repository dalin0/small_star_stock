# -*- coding: utf-8 -*-
"""自动化总开关：控制模拟盘自动交易与后台定时任务是否运行（网页服务本身不停）。"""
import datetime

from . import db

_KEY = "auto_engine"


def is_on():
    try:
        r = db.one("SELECT value FROM meta WHERE key=?", (_KEY,))
        if not r:
            db.run("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (_KEY, "1"))
            return True
        return str(r["value"]) != "0"
    except Exception:
        return True


def set_on(on):
    db.run("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (_KEY, "1" if on else "0"))
    db.run("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
           ("engine_changed_at", datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    return is_on()


def status():
    r = db.one("SELECT value FROM meta WHERE key='engine_changed_at'") or {}
    return {"on": is_on(), "changed_at": r.get("value") or ""}
