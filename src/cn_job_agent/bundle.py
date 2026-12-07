"""The Windows installer's self-contained runtime.

setup.exe ships Python with every dependency (runtime/), PostgreSQL with pgvector
(runtime/Library/bin, from conda-forge), the E5 embedding model (models/) and the built web UI,
so the user installs nothing else: no Python, no Docker, no downloads.

    runtime\\cn-agent.cmd bundle init     after install or upgrade: .env, database, schema, seed
    runtime\\cn-agent.cmd bundle start    start the private database (the desktop app does this)
    runtime\\cn-agent.cmd bundle stop     stop the web server and the database (uninstall does this)
    runtime\\cn-agent.cmd bundle status

The database lives in pgdata/ next to the program and listens on 127.0.0.1 only. Uninstalling
removes the program files and keeps pgdata/, .env, state/, experiences/ and outputs/.
"""
import argparse
import os
import re
import secrets
import socket
import string
import subprocess
import sys
import time
from pathlib import Path

from .config import PROJECT_ROOT

RUNTIME = PROJECT_ROOT / "runtime"
PG_BIN = RUNTIME / "Library" / "bin"
PG_DATA = PROJECT_ROOT / "pgdata"
PG_LOG = PROJECT_ROOT / "state" / "postgres-tools.log"     # initdb / pg_ctl output
SERVER_LOG = PROJECT_ROOT / "state" / "postgres.log"      # the database server itself
INIT_LOG = PROJECT_ROOT / "state" / "install.log"
ENV_FILE = PROJECT_ROOT / ".env"
USER = "cn_agent"
DATABASE = "cn_job_agent"
PORTS = range(5434, 5450)          # 5433 is the Docker setup's port; stay clear of it
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_bundled() -> bool:
    return (PG_BIN / "pg_ctl.exe").is_file()


def log(message: str):
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}"
    print(message, flush=True)
    try:
        INIT_LOG.parent.mkdir(parents=True, exist_ok=True)
        with INIT_LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- .env
def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) != 0


def env_text(example: str, password: str, port: int) -> str:
    """.env for the bundle: the example with a random password, the private port and no external RAG core."""
    url = f"postgresql+psycopg://{USER}:{password}@127.0.0.1:{port}/{DATABASE}"
    out = []
    for line in example.splitlines():
        if line.startswith("POSTGRES_PASSWORD="):
            line = f"POSTGRES_PASSWORD={password}"
        elif line.startswith("CN_DATABASE_URL="):
            line = f"CN_DATABASE_URL={url}"
        elif line.startswith("CN_JOB_RAG_HOME="):
            line = "# CN_JOB_RAG_HOME=   (the installed version ships it in vendor/job_rag)"
        out.append(line)
    return "\n".join(out) + "\n"


def read_env(path: Path = ENV_FILE) -> dict:
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            match = re.match(r"\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*?)\s*$", line)
            if match and not line.lstrip().startswith("#"):
                values[match.group(1)] = match.group(2)
    return values


def db_port(values: dict) -> int:
    match = re.search(r"@[^:/]+:(\d+)/", values.get("CN_DATABASE_URL", ""))
    return int(match.group(1)) if match else PORTS[0]


def ensure_env() -> dict:
    if ENV_FILE.is_file():
        values = read_env()
        log(f"保留已有的 .env（数据库端口 {db_port(values)}）")
        return values
    port = next((p for p in PORTS if port_free(p)), None)
    if port is None:
        raise SystemExit(f"端口 {PORTS.start}-{PORTS.stop - 1} 都被占用，无法启动内置数据库")
    password = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(24))
    example = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    ENV_FILE.write_text(env_text(example, password, port), encoding="utf-8")
    log(f"已生成 .env：数据库密码随机生成，端口 {port}")
    return read_env()


# ---------------------------------------------------------------- PostgreSQL
def _run(args, **kwargs):
    """Run a PostgreSQL tool. Its output goes to the log file, never to a pipe: pg_ctl's server
    keeps inherited handles open, and reading a pipe would wait for the server to exit."""
    PG_LOG.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PATH=os.pathsep.join([str(PG_BIN), str(RUNTIME), os.environ.get("PATH", "")]))
    with PG_LOG.open("a", encoding="utf-8", errors="replace") as out:
        out.write(f"\n$ {' '.join(str(a) for a in args)}\n")
        out.flush()
        return subprocess.run([str(a) for a in args], stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                              env={**env, **kwargs.pop("env", {})}, creationflags=NO_WINDOW, **kwargs).returncode


def running() -> bool:
    return PG_DATA.joinpath("PG_VERSION").is_file() and _run([PG_BIN / "pg_ctl.exe", "status", "-D", PG_DATA]) == 0


def initdb(password: str):
    if PG_DATA.joinpath("PG_VERSION").is_file():
        log("数据库目录已存在：pgdata")
        return
    pwfile = PROJECT_ROOT / "state" / ".initdb-pw"
    pwfile.parent.mkdir(parents=True, exist_ok=True)
    pwfile.write_text(password, encoding="utf-8")
    try:
        log("初始化数据库目录……")
        code = _run([PG_BIN / "initdb.exe", "-D", PG_DATA, "-U", USER, "--pwfile", pwfile,
                     "-A", "scram-sha-256", "-E", "UTF8", "--no-locale"])
    finally:
        pwfile.unlink(missing_ok=True)
    if code:
        raise SystemExit(f"initdb 失败，详见 {PG_LOG}")


def start(values: dict | None = None):
    values = values or read_env()
    if running():
        log("内置数据库已在运行")
        return
    port = db_port(values)
    if not port_free(port):
        raise SystemExit(f"端口 {port} 被其他程序占用；关掉它，或在 .env 的 CN_DATABASE_URL 里换一个端口")
    log(f"启动内置数据库（127.0.0.1:{port}）……")
    code = _run([PG_BIN / "pg_ctl.exe", "start", "-D", PG_DATA, "-w", "-t", "60", "-l", SERVER_LOG,
                 "-o", f"-p {port} -c listen_addresses=127.0.0.1"])
    if code:
        raise SystemExit(f"内置数据库启动失败，详见 {SERVER_LOG} 和 {PG_LOG}")


def stop_database():
    if running():
        log("停止内置数据库……")
        _run([PG_BIN / "pg_ctl.exe", "stop", "-D", PG_DATA, "-m", "fast", "-w"])


def create_database(values: dict):
    import psycopg
    from sqlalchemy.engine import make_url
    url = make_url(values["CN_DATABASE_URL"])
    conninfo = dict(host=url.host, port=url.port, user=url.username, password=url.password, dbname="postgres")
    with psycopg.connect(**conninfo, autocommit=True) as conn:
        if not conn.execute("select 1 from pg_database where datname = %s", (DATABASE,)).fetchone():
            conn.execute(f'CREATE DATABASE "{DATABASE}" ENCODING \'UTF8\' TEMPLATE template0')
            log(f"已创建数据库 {DATABASE}")


# ---------------------------------------------------------------- web server
def listening_pids(port: int) -> list[int]:
    try:
        text = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                              creationflags=NO_WINDOW, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_netstat(text, port)


def parse_netstat(text: str, port: int) -> list[int]:
    pids = []
    for line in text.splitlines():
        parts = line.split()
        # The state column is localised on some Windows editions ("LISTENING", "侦听", "ABHÖREN"):
        # a listening socket is the one whose remote address is the wildcard.
        listening = parts[2] in ("0.0.0.0:0", "[::]:0") if len(parts) >= 5 else False
        if listening and parts[0] == "TCP" and parts[1].endswith(f":{port}"):
            pid = int(parts[4])
            if pid and pid not in pids:
                pids.append(pid)
    return pids


def app_server():
    """(pid, port) of this install's running desktop app, from the lock file it writes; else None.
    Only that process is ever stopped, never another program that happens to use the port."""
    import json
    try:
        lock = json.loads((PROJECT_ROOT / "state" / "app.json").read_text(encoding="utf-8"))
        pid, port = int(lock["pid"]), int(lock["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return (pid, port) if pid in listening_pids(port) else None


def stop_web():
    found = app_server()
    if found:
        log(f"停止网页服务（进程 {found[0]}）")
        subprocess.run(["taskkill", "/PID", str(found[0]), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    (PROJECT_ROOT / "state" / "app.json").unlink(missing_ok=True)


# ---------------------------------------------------------------- commands
def experiences_folder():
    """The experiences folder with a short guide and the template (setup.exe creates the empty folder)."""
    folder = PROJECT_ROOT / "experiences"
    folder.mkdir(exist_ok=True)
    guide = folder / "说明.txt"
    if not guide.exists():
        guide.write_text(
            "把你的项目、实习、课程作业写成 Markdown 文件（.md）放在这个文件夹，一个项目一个文件。\n"
            "写法参考同目录的 写法模板.txt，以及安装目录 demo\\experiences\\ 里的虚构示例。\n"
            "放好后在网页「设置」页点「重新入库」。这个文件夹只在你的电脑上，不会上传。\n", encoding="utf-8-sig")
        log("已在经历库文件夹放入说明")
    template = PROJECT_ROOT / "vendor" / "job_rag" / "project_template.md"
    target = folder / "写法模板.txt"
    if template.is_file() and not target.exists():
        target.write_text(template.read_text(encoding="utf-8"), encoding="utf-8-sig")


def init():
    from . import setup_steps, ui_settings
    from .config import Settings
    log(f"===== 初始化 v{setup_steps.version()}：{PROJECT_ROOT}")
    values = ensure_env()
    initdb(values["POSTGRES_PASSWORD"])
    start(values)
    create_database(values)
    settings = ui_settings.apply(Settings())
    log("升级数据库结构……")
    setup_steps.migrate(settings)
    log("导入校招资料……")
    setup_steps.seed(settings)
    experiences_folder()
    log("初始化完成")


def status():
    values = read_env()
    print(f"内置运行环境：{'是' if is_bundled() else '否'}")
    print(f"数据库目录：{PG_DATA}（{'已初始化' if PG_DATA.joinpath('PG_VERSION').is_file() else '未初始化'}）")
    print(f"数据库：{'运行中' if running() else '未运行'}，端口 {db_port(values)}")
    found = app_server()
    print(f"程序：{f'运行中（进程 {found[0]}，端口 {found[1]}）' if found else '未运行'}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cn-agent bundle", description="安装版的内置数据库和初始化")
    parser.add_argument("action", choices=["init", "start", "stop", "status"])
    args = parser.parse_args(argv)
    if args.action != "status" and not is_bundled():
        print("这里不是安装版（没有 runtime\\Library\\bin\\pg_ctl.exe）；源码方式请用 Docker：docker compose up -d db")
        return 2
    try:
        if args.action == "init":
            init()
        elif args.action == "start":
            start()
        elif args.action == "stop":
            stop_web()
            stop_database()
        else:
            status()
    except SystemExit as exc:
        if isinstance(exc.code, str):
            log(f"失败：{exc.code}")
            return 1
        raise
    except Exception as exc:  # noqa: BLE001 - the installer shows this line and the log path
        log(f"失败：{exc.__class__.__name__}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
