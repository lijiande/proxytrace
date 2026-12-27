"""ProxyTrace 统一入口。

常用：
  双击 ProxyTrace管理.bat   启动、停止、打开面板和管理开机自启
  双击 启动.vbs   后台启动采集 + 网页面板，并自动打开浏览器
  双击 停止.vbs   停止采集并关闭网页

命令行：
  python run.py manage        打开管理菜单
  python run.py app           一体化运行（采集 + 网页面板，前台）
  python run.py stop          停止后台运行的 app
  python run.py report [...]   查看报表（默认今天 top20，详见 --help）
  python run.py collect        只启动采集（前台；Ctrl+C 停止）
  python run.py dashboard      只启动网页面板（前台）
  python run.py test           测试与 Clash 内核的连接
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _setup_output(background=False):
    """统一输出编码，后台运行时写入日志。"""
    if background or sys.stdout is None or sys.stderr is None:
        from proxytrace.config import project_root

        logdir = os.path.join(project_root(), "data")
        try:
            os.makedirs(logdir, exist_ok=True)
            f = open(os.path.join(logdir, "proxytrace.log"), "a", encoding="utf-8", buffering=1)
            if background or sys.stdout is None:
                sys.stdout = f
            if background or sys.stderr is None:
                sys.stderr = f
        except Exception:
            pass
        return
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _stop():
    from proxytrace.app import pid_file
    import signal
    pf = pid_file()
    if not os.path.exists(pf):
        print("未发现正在运行的 app（无 PID 文件）。")
        return
    try:
        with open(pf, encoding="utf-8") as f:
            pid = int(f.read().strip())
    except Exception as e:
        print(f"读取 PID 失败：{e}")
        return
    try:
        os.kill(pid, signal.SIGTERM)
        print(f"已停止 app（PID {pid}）。")
    except ProcessLookupError:
        print("该进程已不存在。")
    except Exception as e:
        print(f"停止失败：{e}")
    try:
        os.remove(pf)
    except Exception:
        pass


def _test_connection():
    from proxytrace.config import load_config
    from proxytrace.mihomo import MihomoClient
    client = MihomoClient(load_config())
    print("传输方式：", client.transport)
    try:
        print("内核版本：", client.get_version().get("version"))
        data = client.get_connections()
        conns = data.get("connections") or []
        print(f"当前活跃连接：{len(conns)} 条 | "
              f"累计下行 {data.get('downloadTotal')} B | 累计上行 {data.get('uploadTotal')} B")
        for c in conns[:8]:
            md = c.get("metadata") or {}
            host = md.get("host") or md.get("destinationIP")
            node = (c.get("chains") or ["?"])[0]
            print(f"  · {host}  ←  {md.get('process')}  via {node}")
        print("\n连接正常 ✔  可以双击 启动.vbs 开始记账。")
    except Exception as e:
        print(f"\n连接失败：{e}")
        print("请确认 Clash Verge Rev 正在运行；若用 TCP 方式，请在 config.json 配置 controller_url/secret。")


def _source_panel():
    import json
    from proxytrace.config import config_path

    with open(config_path(), encoding="utf-8") as stream:
        cfg = json.load(stream)
    port = cfg.get("dashboard_port") if isinstance(cfg, dict) else None
    if type(port) is not int:
        raise ValueError("请在源码目录的 config.json 中指定独立的 dashboard_port。")
    if not 1 <= port <= 65535 or port == 8788:
        raise ValueError("源码版禁止使用便携版端口 8788，请在 config.json 设置独立端口（如 18788）。")
    return f"http://127.0.0.1:{port}"


def _stop_source():
    import json
    from urllib.request import ProxyHandler, build_opener
    from proxytrace.app import pid_file

    try:
        url = _source_panel()
        with open(pid_file(), encoding="utf-8") as stream:
            pid = int(stream.read().strip())
        local = build_opener(ProxyHandler({}))
        with local.open(url + "/api/version", timeout=3) as response:
            info = json.load(response)
        if pid <= 0 or not isinstance(info, dict) or info.get("source_pid") != pid:
            print("目标实例与当前源码目录不匹配，已取消停止。")
            return 1
        with local.open(url + "/api/shutdown", timeout=5) as response:
            if not json.load(response).get("ok"):
                return 1
        print("已请求停止当前源码实例。")
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"无法确认源码实例，已取消停止：{exc}")
        return 1


def _manage():
    """由根目录批处理打开的 Windows 管理菜单。"""
    import json
    import subprocess
    import webbrowser
    from urllib.request import ProxyHandler, build_opener

    from proxytrace.config import load_config, project_root

    root = project_root()
    portable = getattr(sys, "frozen", False)
    if portable:
        print("1. 添加开机自启\n2. 移除开机自启")
    else:
        print("【源码版】开机自启由便携版管理，选项 1、2 已禁用。")
    print("""
3. 启动采集
4. 停止采集
5. 打开网页面板
6. 检查更新并升级（Windows 便携版）
0. 退出""")
    choice = input("请选择操作：").strip()
    if choice == "0":
        return 0
    if choice not in ("1", "2", "3", "4", "5", "6"):
        print("请输入 0 至 6。")
        return 1

    try:
        if not portable:
            if choice in ("1", "2"):
                print("源码版已禁止修改开机自启。")
                return 1
            if choice == "4":
                return _stop_source()
            if choice in ("3", "5"):
                panel_url = _source_panel()
        if choice == "6":
            from proxytrace.upgrade import check_update
            return check_update()

        launcher = os.path.join(root, "启动.vbs")
        system32 = os.path.join(os.environ["SystemRoot"], "System32")
        if choice in ("1", "2"):
            action = "install-autostart" if choice == "1" else "uninstall-autostart"
            return subprocess.call([os.path.join(system32, "cscript.exe"), "//NoLogo",
                                    launcher, action], cwd=root)
        if choice == "3":
            script_host = os.path.join(system32, "wscript.exe")
            subprocess.Popen([script_host, launcher], cwd=root,
                             creationflags=subprocess.CREATE_NO_WINDOW)
            print("已发出启动请求。面板就绪后会自动打开。")
            return 0

        if portable:
            panel_url = f"http://127.0.0.1:{int(load_config()['dashboard_port'])}"
        opener = build_opener(ProxyHandler({}))
        try:
            with opener.open(panel_url, timeout=3) as response:
                is_panel = b"<title>ProxyTrace" in response.read(1024)
        except OSError:
            print("无法连接 ProxyTrace 面板。需要启动时，请在菜单选 3。")
            return 1
        if not is_panel:
            print("当前端口的网页无法识别为 ProxyTrace 面板。")
            return 1
        if choice == "4":
            with opener.open(panel_url + "/api/shutdown", timeout=5) as response:
                if not json.load(response).get("ok"):
                    print("ProxyTrace 没有接受停止请求。")
                    return 1
            print("已请求停止采集。")
        elif webbrowser.open(panel_url):
            print(f"已打开网页面板 {panel_url}")
        else:
            print(f"无法打开默认浏览器，请访问 {panel_url}")
            return 1
        return 0
    except (OSError, ValueError) as exc:
        print(f"操作失败：{exc}")
        return 1


def main():
    args = sys.argv[1:]
    default_command = "manage" if getattr(sys, "frozen", False) else "help"
    cmd = args[0].lower() if args else default_command
    rest = args[1:]
    _setup_output(background=cmd == "app" and "--background" in rest)

    if cmd == "apply-update":
        from proxytrace.upgrade import worker
        raise SystemExit(worker(rest))
    if cmd == "manage":
        raise SystemExit(_manage())
    elif cmd == "app":
        from proxytrace import app
        app.run()
    elif cmd == "stop":
        if not getattr(sys, "frozen", False):
            raise SystemExit(_stop_source())
        _stop()
    elif cmd == "collect":
        from proxytrace import collector
        collector.run()
    elif cmd == "dashboard":
        from proxytrace import dashboard
        dashboard.run(rest)
    elif cmd == "report":
        from proxytrace import report
        report.run(rest)
    elif cmd in ("test", "version"):
        _test_connection()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
