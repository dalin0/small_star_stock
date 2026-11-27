"""本地配置。

优先读环境变量 TUSHARE_TOKEN；也可以在 app/config_local.py 中填写（该文件已 gitignore）。
"""
import os

try:
    from .config_local import TUSHARE_TOKEN as _LOCAL
except Exception:
    _LOCAL = ""

TUSHARE_TOKEN = os.getenv("TUSHARE_TOKEN", _LOCAL)
