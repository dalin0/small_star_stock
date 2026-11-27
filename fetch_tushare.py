"""命令行同步：python3 fetch_tushare.py --days 130"""
import argparse

from app import db, tushare_source

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=130)
    a = p.parse_args()
    db.init_db()
    tushare_source.sync(a.days)
    print(tushare_source.STATUS)
