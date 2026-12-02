# -*- coding: utf-8 -*-
"""Tick → 分钟线合成（借鉴 vnpy BarGenerator）

用法：
    bg = BarGenerator(on_bar=lambda bar: ...)
    bg.update("600000.SH", "09:31:05", price=10.2, volume=1200, amount=12240)
每分钟结束（时间跨分钟）时回调一次 bar。
"""
import datetime


class BarGenerator:
    def __init__(self, on_bar=None, window=1):
        self.on_bar = on_bar
        self.window = window
        self._cur = {}      # (code, minute) -> bar

    @staticmethod
    def _minute(ts):
        """支持 'HH:MM:SS' 或 'YYYY-MM-DD HH:MM:SS'，返回 'YYYY-MM-DD HH:MM'。"""
        if len(ts) <= 8:
            return datetime.date.today().strftime("%Y-%m-%d ") + ts[:5]
        return ts[:16]

    def update(self, code, ts, price, volume=0.0, amount=0.0):
        if not price or price <= 0:
            return None
        minute = self._minute(ts)
        key = (code, minute)
        bar = self._cur.get(key)
        if bar is None:
            # 上一分钟收尾
            for k in [k for k in self._cur if k[0] == code and k[1] != minute]:
                b = self._cur.pop(k)
                if self.on_bar:
                    self.on_bar(b)
            bar = {"code": code, "minute": minute, "open": price, "high": price,
                   "low": price, "close": price, "volume": 0.0, "amount": 0.0}
            self._cur[key] = bar
        bar["high"] = max(bar["high"], price)
        bar["low"] = min(bar["low"], price)
        bar["close"] = price
        bar["volume"] += float(volume or 0)
        bar["amount"] += float(amount or 0)
        return bar

    def flush(self):
        bars = list(self._cur.values())
        self._cur.clear()
        if self.on_bar:
            for b in bars:
                self.on_bar(b)
        return bars
