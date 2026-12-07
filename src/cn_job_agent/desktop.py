"""The desktop app: what the Start-menu icon of the installed version runs.

CNJobAgent.exe starts `runtime\\pythonw.exe -m cn_job_agent.desktop`, which

1. shows a small start-up window with progress (tkinter, part of the bundled Python),
2. starts the private PostgreSQL (cn_job_agent.bundle) and the web server in this process,
3. opens the interface in its own app window (Microsoft Edge in app mode: no tabs, no address
   bar, its own taskbar entry; the default browser when Edge is missing),
4. and when that window is closed, stops the web server and the database.

Starting it again while it runs only opens another window. Errors are shown in a dialog with
the log file's path (state/app.log); nothing needs a console.
"""
import ctypes
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from .config import PROJECT_ROOT

APP_NAME = "国内求职 Agent"
MUTEX_NAME = "CNJobAgentDesktopApp"      # installer.iss AppMutex: setup asks to close the app first
APP_ID = "Maxwell2048.CNJobAgent"
STATE = PROJECT_ROOT / "state"
LOG = STATE / "app.log"
LOCK = STATE / "app.json"
WEB_PORTS = range(8100, 8120)
EDGE_PATHS = (
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Edge/Application/msedge.exe",
)


def _log_to_file():
    """pythonw has no console: send print() and tracebacks to state/app.log."""
    STATE.mkdir(parents=True, exist_ok=True)
    stream = open(LOG, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - lives as long as the app
    stream.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} start\n")
    sys.stdout = sys.stderr = stream


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) != 0


def answers(port: int, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview", timeout=timeout) as r:
            return r.status == 200
    except OSError:
        return False


def running_instance():
    """The port of an already running copy of this app, or None."""
    try:
        port = int(json.loads(LOCK.read_text(encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return port if answers(port) else None


def edge_path():
    return next((p for p in EDGE_PATHS if p.is_file()), None)


def open_window(url: str):
    """Open the interface in an app window; returns the process to wait on, or None (browser tab)."""
    edge = edge_path()
    if edge is None:
        import webbrowser
        webbrowser.open(url)
        return None
    profile = STATE / "window"
    args = [str(edge), f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
            "--no-default-browser-check", "--disable-sync", "--disable-features=Translate", "--window-size=1360,900"]
    return subprocess.Popen(args, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Splash:
    """A small borderless window with the app name and the current step."""

    def __init__(self):
        import tkinter as tk
        self.tk = tk
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        icon = PROJECT_ROOT / "app.ico"
        if icon.is_file():
            try:
                self.root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        width, height = 420, 170
        x = (self.root.winfo_screenwidth() - width) // 2
        y = (self.root.winfo_screenheight() - height) // 2
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        frame = tk.Frame(self.root, bg="#111827", highlightthickness=1, highlightbackground="#374151")
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text=APP_NAME, fg="#f9fafb", bg="#111827",
                 font=("Microsoft YaHei UI", 18, "bold")).pack(pady=(30, 6))
        self.step = tk.StringVar(value="正在启动……")
        tk.Label(frame, textvariable=self.step, fg="#9ca3af", bg="#111827",
                 font=("Microsoft YaHei UI", 10)).pack()
        self.bar = tk.Canvas(frame, width=300, height=4, bg="#1f2937", highlightthickness=0)
        self.bar.pack(pady=(18, 0))
        self._dot = self.bar.create_rectangle(0, 0, 60, 4, fill="#60a5fa", width=0)
        self._x = 0
        # Tk belongs to the main thread: the start-up thread only puts messages in this queue.
        self._messages = queue.Queue()
        self.root.deiconify()
        self._tick()

    def _tick(self):
        self._x = (self._x + 6) % 360
        self.bar.coords(self._dot, self._x - 60, 0, self._x, 4)
        while True:
            try:
                kind, text = self._messages.get_nowait()
            except queue.Empty:
                break
            if kind == "close":
                self.root.destroy()
                return
            self.step.set(text)
        self.root.after(30, self._tick)

    def set(self, text: str):
        self._messages.put(("step", text))

    def error(self, text: str):
        from tkinter import messagebox
        self.root.withdraw()
        messagebox.showerror(APP_NAME, text, parent=self.root)

    def close(self):
        self._messages.put(("close", ""))


def single_instance() -> bool:
    """Hold a named mutex for the app's lifetime; False when another copy holds it."""
    if os.name != "nt":
        return True
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW(None, False, MUTEX_NAME)
    return kernel32.GetLastError() != 183          # ERROR_ALREADY_EXISTS


def run():
    _log_to_file()
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except (AttributeError, OSError):
            pass
    if not single_instance():
        port = running_instance()
        if port:
            open_window(f"http://127.0.0.1:{port}/")
        return 0

    splash = Splash()
    result = {}

    def boot():
        try:
            from . import bundle
            if bundle.is_bundled():
                first = not bundle.PG_DATA.joinpath("PG_VERSION").is_file()
                splash.set("第一次启动：正在初始化数据库（约 1 分钟）……" if first else "正在启动内置数据库……")
                # Idempotent: starts the database and brings the schema up to date after an upgrade.
                bundle.init()
            splash.set("正在加载检索模型和服务……")
            port = next((p for p in WEB_PORTS if port_free(p)), None)
            if port is None:
                raise RuntimeError(f"端口 {WEB_PORTS.start}-{WEB_PORTS.stop - 1} 都被占用")
            import uvicorn

            from . import setup_steps
            from .api import create_app
            from .config import get_settings
            settings = get_settings()
            server = uvicorn.Server(uvicorn.Config(create_app(settings), host="127.0.0.1", port=port,
                                                   log_level="warning"))
            thread = threading.Thread(target=server.run, name="web", daemon=True)
            thread.start()
            for _ in range(240):
                if answers(port, timeout=1.0):
                    break
                if not thread.is_alive():
                    raise RuntimeError("网页服务启动后立刻退出")
                time.sleep(0.5)
            else:
                raise RuntimeError("网页服务 2 分钟内没有就绪")
            LOCK.write_text(json.dumps({"port": port, "pid": os.getpid()}), encoding="utf-8")
            page = "/"
            try:
                if not setup_steps.status(settings)["ready"]:
                    page = "/setup"
            except Exception:  # noqa: BLE001 - the setup page shows the details itself
                page = "/setup"
            result.update(server=server, thread=thread, url=f"http://127.0.0.1:{port}{page}")
        except BaseException as exc:  # noqa: BLE001 - shown to the user
            import traceback
            traceback.print_exc()
            result["error"] = f"{exc}" if not isinstance(exc, SystemExit) else f"{exc.code}"
        finally:
            splash.close()

    threading.Thread(target=boot, name="boot", daemon=True).start()
    splash.root.mainloop()

    if "error" in result:
        splash = Splash()
        splash.error(f"启动失败：{result['error']}\n\n详细信息见：\n{LOG}")
        shutdown(None)
        return 1

    window = open_window(result["url"])
    if window is not None:
        window.wait()
        # Edge may hand the window to a process that was already running; keep serving while
        # any app window of ours is open (its profile folder stays locked).
        while _profile_in_use():
            time.sleep(2)
    else:
        _wait_for_tray_less_exit()
    shutdown(result.get("server"))
    return 0


def _profile_in_use() -> bool:
    lock = STATE / "window" / "lockfile"
    if not lock.exists():
        return False
    try:
        lock.unlink()            # Edge holds it open while running; deleting succeeds once it exits
        return False
    except OSError:
        return True


def _wait_for_tray_less_exit():
    """Without Edge the interface is a browser tab we cannot watch: ask when to stop."""
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showinfo(APP_NAME, "已在浏览器中打开。用完后点「确定」退出程序。", parent=root)
    root.destroy()


def shutdown(server):
    if server is not None:
        server.should_exit = True
    try:
        LOCK.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        from . import bundle
        if bundle.is_bundled():
            bundle.stop_database()
    except Exception:  # noqa: BLE001 - exiting anyway
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    sys.exit(run())
