"""Windows 便携版升级。只从指定 fork 下载公开发布的 ZIP。"""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener, urlopen

from . import __version__

REPO = "lijiande/proxytrace"
ASSET = re.compile(r"ProxyTrace-(?:v[0-9.]+-)?windows-x64\.zip")
FILES = ("ProxyTrace.exe", "_internal", "启动.vbs", "停止.vbs", "ProxyTrace管理.bat",
         "README.md", "README.en.md", "LICENSE", "LICENSE-Python.txt", "docs/screenshot.png")
MAX_SIZE = 256 * 1024 * 1024


def version(tag):
    if not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
        raise ValueError("无法识别发布版本")
    return tuple(map(int, tag.lstrip("v").split(".")))


def _public_release():
    """匿名 API 限流时读取同一仓库的正式发布页，缺失校验值则停止。"""
    base = f"https://github.com/{REPO}/releases"
    with urlopen(base + "/latest", timeout=20) as page:
        prefix = base + "/tag/"
        if not page.geturl().startswith(prefix):
            raise ValueError("发布页地址无效")
        tag = page.geturl()[len(prefix):]
        version(tag)
        html = page.read(2 * 1024 * 1024).decode("utf-8")
    hashes = re.findall(r"<p>SHA-256</p>\s*<p>([a-f0-9]{64})</p>", html)
    if len(hashes) != 1:
        raise ValueError("发布页缺少唯一的 SHA-256 校验值")
    name = f"ProxyTrace-{tag}-windows-x64.zip"
    return {"tag_name": tag, "assets": [{"name": name, "digest": "sha256:" + hashes[0],
            "browser_download_url": f"{base}/download/{tag}/{name}"}]}


def latest(*, include_current=False):
    request = Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                      headers={"User-Agent": "ProxyTrace/" + __version__})
    try:
        with urlopen(request, timeout=20) as response:
            release = json.load(response)
    except HTTPError as error:
        with error:
            if error.code != 429 and not (error.code == 403 and (
                    error.headers.get("X-RateLimit-Remaining") == "0" or
                    b"rate limit" in error.read(4096).lower())):
                raise
        release = _public_release()
    tag = release["tag_name"]
    if release.get("draft") or release.get("prerelease"):
        raise ValueError("无可用正式版本")
    if version(tag) <= version(__version__):
        return (tag, None, None) if include_current else None
    assets = [a for a in release["assets"] if ASSET.fullmatch(a["name"])]
    if len(assets) != 1:
        raise ValueError("找不到唯一的 Windows x64 便携包")
    asset = assets[0]
    expected_url = f"https://github.com/{REPO}/releases/download/{tag}/{asset['name']}"
    digest = asset.get("digest") or ""
    if asset["browser_download_url"] != expected_url or not re.fullmatch("sha256:[0-9a-f]{64}", digest):
        raise ValueError("下载地址或校验值无效")
    return tag, expected_url, digest[7:]


def download(url, digest, folder):
    archive = folder / "release.zip"
    checksum = hashlib.sha256()
    with urlopen(url, timeout=60) as stream, archive.open("xb") as output:
        while chunk := stream.read(1024 * 256):
            if output.tell() + len(chunk) > MAX_SIZE:
                raise ValueError("升级包过大")
            checksum.update(chunk)
            output.write(chunk)
    if checksum.hexdigest() != digest:
        raise ValueError("升级包 SHA-256 校验失败")
    with zipfile.ZipFile(archive) as z:
        if sum(entry.file_size for entry in z.infolist()) > MAX_SIZE:
            raise ValueError("解压后文件过大")
        seen = set()
        for entry in z.infolist():
            parts = entry.filename.replace(chr(92), "/").rstrip("/").split("/")
            if parts[0] != "ProxyTrace" or any(
                    part in ("", ".", "..") or ":" in part or part.endswith((" ", ".")) for part in parts):
                raise ValueError("压缩包路径异常")
            name = "/".join(parts[1:])
            if entry.is_dir():
                continue
            if name.casefold() in seen or not (name in FILES or name.startswith("_internal/")):
                raise ValueError("压缩包含意外文件")
            seen.add(name.casefold())
            z.extract(entry, folder)
    package = folder / "ProxyTrace"
    if not all((package / f).is_file() for f in FILES if f != "_internal") or not (
            package / "_internal" / "base_library.zip").is_file():
        raise ValueError("便携包缺少必要文件")
    return package


def snapshot(root, backup, db):
    config = root / "config.json"
    if config.exists():
        shutil.copy2(config, backup / "config.json")
    if db.exists() and not db.is_file():
        raise ValueError("数据库路径异常")
    if db.is_file():
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as src, \
                closing(sqlite3.connect(backup / "traffic.db")) as dest:
            src.backup(dest)
            if dest.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("数据库备份校验失败")


def replace_program(root, package):
    # 临时保留原文件，失败时按相反顺序恢复。
    old = package.parent.parent / "previous"
    old.mkdir()
    moved = []
    try:
        for name in FILES:
            target = root / name
            saved = old / name
            if target.is_symlink() or target.is_junction() or target.parent.is_junction() or target.parent.is_symlink():
                raise ValueError("程序目录中包含链接，请手动升级")
            if (target.is_file() and (package / name).is_file()
                    and target.read_bytes() == (package / name).read_bytes()):
                continue
            saved.parent.mkdir(exist_ok=True, parents=True)
            if target.exists():
                target.rename(saved)
            moved.append((target, saved))
            target.parent.mkdir(exist_ok=True, parents=True)
            (package / name).rename(target)
    except BaseException:
        for target, saved in reversed(moved):
            if target.exists():
                target.rename(package / target.relative_to(root))
            if saved.exists():
                saved.rename(target)
        raise


def stop_app(root, port):
    pid = root / "data" / "proxytrace.pid"
    local = build_opener(ProxyHandler({}))
    url = f"http://127.0.0.1:{int(port)}"
    try:
        with local.open(url, timeout=4) as response:
            valid = b"<title>ProxyTrace" in response.read(1024)
    except OSError:
        if pid.exists():
            raise RuntimeError("面板不可访问，请先手动停止采集。")
        return False
    if not valid or not pid.is_file() or not pid.read_text().strip().isdigit():
        raise RuntimeError("请先停止其他实例，确认当前安装目录。")
    # Confirm the PID belongs to this installation before stopping a local service.
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000 | 0x100000, False, int(pid.read_text().strip()))
    if not handle:
        raise RuntimeError("请先手动停止采集。")
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        if not kernel.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, buf, ctypes.byref(size)) or not (
                Path(buf.value).samefile(root / "ProxyTrace.exe")):
            raise RuntimeError("面板属于其他实例，请先手动停止采集。")
        with local.open(url + "/api/shutdown", timeout=5) as response:
            if not json.load(response).get("ok"):
                raise RuntimeError("无法停止采集")
        if kernel.WaitForSingleObject(wintypes.HANDLE(handle), 30000) != 0:
            raise RuntimeError("停止超时，请检查采集状态。")
        return True
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


def install(root, package, backup):
    config = root / "config.json"
    cfg = json.loads(config.read_text(encoding="utf-8-sig")) if config.exists() else {}
    db = Path(cfg.get("db_path", "data/traffic.db"))
    if not db.is_absolute():
        db = root / db
    if (root / "_internal").resolve() in db.resolve().parents or db.resolve() in {
            (root / name).resolve() for name in FILES}:
        raise ValueError("数据库位于程序文件中，请先迁移数据库。")
    running = stop_app(root, cfg.get("dashboard_port", 8788))
    try:
        snapshot(root, backup, db)
        replace_program(root, package)
    finally:
        if running:
            subprocess.Popen([str(root / "ProxyTrace.exe"), "app", "--background"],
                             cwd=root, creationflags=subprocess.CREATE_NO_WINDOW,
                             env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))


def check_update():
    if not getattr(sys, "frozen", False):
        print("当前为源码版，请使用 Git 更新。此菜单适用于 Windows 便携版。")
        return 1
    print(f"当前版本 v{__version__}，正在检查 GitHub Releases…")
    release = latest()
    if not release:
        print("当前已是最新版本。")
        return 0
    tag, _, digest = release
    if input(f"发现 {tag}，将备份配置和流量库并升级。按 Y 确认：").strip().lower() != "y":
        return 0
    launch_worker(tag, digest)
    print("升级将在新窗口继续，请查看该窗口中的结果。")
    return 0


def launch_worker(tag, digest):
    if not getattr(sys, "frozen", False):
        raise ValueError("仅允许便携版升级")
    root = Path(sys.executable).parent
    if (root / "backups").is_symlink() or (root / "backups").is_junction():
        raise ValueError("备份目录不能为链接")
    backup = root / "backups" / time.strftime("%Y%m%d-%H%M%S")
    helper = backup / "program"
    helper.mkdir(parents=True)
    for name in FILES:
        file = root / name
        if file.is_file():
            (helper / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(file, helper / name)
    shutil.copytree(root / "_internal", helper / "_internal")
    return subprocess.Popen([str(helper / "ProxyTrace.exe"), "apply-update", tag, digest],
                     cwd=helper, creationflags=subprocess.CREATE_NEW_CONSOLE,
                     env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))


def worker(args):
    backup = Path(sys.executable).parent.parent
    root = backup.parent.parent
    if (not getattr(sys, "frozen", False) or backup.parent.name != "backups"
            or not re.fullmatch(r"\d{8}-\d{6}", backup.name)
            or not (root / "ProxyTrace.exe").is_file()):
        return 1
    try:
        import msvcrt
        (root / "data").mkdir(exist_ok=True)
        with (root / "data" / "upgrade.lock").open("a+b") as lock:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            release = latest()
            if not release or [release[0], release[2]] != args:
                raise ValueError("版本信息已变化，请重新检查。")
            tag, url, digest = release
            print(f"正在下载并校验 {tag}…")
            with tempfile.TemporaryDirectory(dir=backup) as temp:
                package = download(url, digest, Path(temp))
                print(f"正在备份配置和数据库到 {backup}")
                install(root, package, backup)
        print(f"升级完成：{tag}。备份目录：{backup}")
        return 0
    except Exception as exc:
        print(f"升级未完成：{exc}。请检查程序状态和备份目录 {backup}")
        return 1
    finally:
        input("按回车关闭窗口。")
