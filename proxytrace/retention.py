"""面板和采集线程共用的历史保留策略。"""

import datetime
import json
import os
import tempfile
import threading

from .config import config_path
from .storage import Storage

_lock = threading.Lock()


def cutoff(days):
    if type(days) is not int or not 0 <= days <= 36500:
        raise ValueError("保留天数请输入 0 到 36500 之间的整数。")
    if days:
        return (datetime.date.today() - datetime.timedelta(days=days - 1)).isoformat()


def _read():
    with open(config_path(), encoding="utf-8-sig") as stream:
        cfg = json.load(stream)
    if not isinstance(cfg, dict):
        raise ValueError("配置文件格式错误")
    return cfg


def usage(path):
    sizes = {}
    for name, suffix in (("db", ""), ("wal", "-wal"), ("shm", "-shm")):
        try:
            sizes[name] = os.path.getsize(path + suffix)
        except FileNotFoundError:
            sizes[name] = 0
    with _lock:
        days = _read().get("retention_days", 0)
        return dict(sizes=sizes, days=days, cutoff=cutoff(days))


def update(path, days, confirmed):
    with _lock:
        before = cutoff(days)
        if before != confirmed:
            raise ValueError("清理日期已变化，请重新确认。")
        cfg = _read()
        cfg["retention_days"] = days
        target = config_path()
        tmp = tempfile.NamedTemporaryFile(dir=os.path.dirname(target), delete=False)
        try:
            with tmp:
                tmp.write(json.dumps(cfg, indent=2, ensure_ascii=False).encode("utf-8"))
            os.replace(tmp.name, target)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)
        if before:
            storage = Storage(path)
            try:
                storage.prune(before)
            finally:
                storage.close()


def prune_expired(storage):
    with _lock:
        before = cutoff(_read().get("retention_days", 0))
        if before:
            storage.prune(before)
