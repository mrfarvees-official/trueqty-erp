import ctypes
import json
import os
import socket
import subprocess
import sys
import time
import traceback
from pathlib import Path

import httpx
import psutil

HOST = "127.0.0.1"
APP_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "erp"
PIDFILE = APP_DIR / "api.pid.json"
LOGFILE = APP_DIR / "api.log"
LAUNCHER_LOG = APP_DIR / "launcher.log"
LOCK_PORT = 49371
_LOCK_SOCKET: socket.socket | None = None
API_STARTED = False


def acquire_instance_lock() -> bool:
    """Hold a localhost socket for this process to prevent duplicate launches."""
    global _LOCK_SOCKET
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        lock.bind((HOST, LOCK_PORT))
    except OSError:
        lock.close()
        return False
    _LOCK_SOCKET = lock
    return True


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def kill_tree(proc: psutil.Process, timeout: float = 5) -> None:
    try:
        processes = proc.children(recursive=True) + [proc]
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return
    for child in processes:
        try:
            child.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass
    try:
        _, alive = psutil.wait_procs(processes, timeout=timeout)
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return
    for child in alive:
        try:
            child.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass


def stop_previous() -> None:
    """Stop only the process whose PID and creation time we recorded."""
    global API_STARTED
    try:
        info = json.loads(PIDFILE.read_text())
        process = psutil.Process(info["pid"])
        if abs(process.create_time() - float(info["created"])) < 1:
            kill_tree(process)
    except (FileNotFoundError, ValueError, TypeError, KeyError, psutil.NoSuchProcess,
            psutil.AccessDenied, psutil.ZombieProcess):
        pass
    try:
        PIDFILE.unlink(missing_ok=True)
    except OSError:
        pass
    API_STARTED = False


def start_api() -> tuple[subprocess.Popen, str]:
    global API_STARTED
    from erp.config import load_config, resolve_env_file

    APP_DIR.mkdir(parents=True, exist_ok=True)
    stop_previous()
    # Resolve .env before changing the child process's working directory.
    load_config()
    env = os.environ.copy()
    env_file = resolve_env_file()
    if env_file:
        env["ERP_ENV_FILE"] = str(env_file)
    package_root = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = package_root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    port = free_port()
    python = Path(sys.prefix) / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        python = Path(sys.executable).with_name("python.exe") if os.name == "nt" else Path(sys.executable)
    log = open(LOGFILE, "wb")
    try:
        process = subprocess.Popen(
            [str(python), "-m", "uvicorn", "erp.api:app", "--host", HOST, "--port", str(port)],
            stdout=log,
            stderr=log,
            cwd=str(APP_DIR),
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    finally:
        log.close()
    PIDFILE.write_text(json.dumps({
        "pid": process.pid,
        "created": psutil.Process(process.pid).create_time(),
        "port": port,
    }))
    API_STARTED = True
    return process, f"http://{HOST}:{port}"


def wait_ready(process: subprocess.Popen, url: str, timeout: float = 20) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if process.poll() is not None:
            return False
        try:
            if httpx.get(url + "/health", timeout=1).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    return False


def error_box(title: str, message: str) -> None:
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
    else:
        print(title, message, file=sys.stderr)


def _main() -> int:
    if not acquire_instance_lock():
        return 0
    try:
        from erp.ui.main import main as ui_main
        return ui_main() or 0
    finally:
        if API_STARTED:
            stop_previous()


def main() -> int:
    try:
        return _main()
    except Exception as exc:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        details = traceback.format_exc()
        try:
            LAUNCHER_LOG.write_text(details, encoding="utf-8")
        except OSError:
            pass
        error_box("ERP launcher error", f"{exc}\n\nSee {LAUNCHER_LOG} for details.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
