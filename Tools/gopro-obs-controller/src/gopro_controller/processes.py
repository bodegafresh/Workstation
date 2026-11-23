from __future__ import annotations

import fcntl
import json
import os
import signal
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass, asdict
from pathlib import Path


@dataclass
class ManagedProcess:
    pid: int
    cmd: list[str]
    mode: str
    output_url: str
    started_at: float


class ProcessError(RuntimeError):
    pass


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def pid_cmdline(pid: int) -> str:
    try:
        data = Path(f"/proc/{pid}/cmdline").read_bytes()
        return data.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
    except Exception:
        return ""


def load_managed(pid_file: Path) -> ManagedProcess | None:
    data = _read_json(pid_file)
    if not data or not isinstance(data, dict):
        return None
    try:
        proc = ManagedProcess(
            pid=int(data["pid"]),
            cmd=list(data.get("cmd", [])),
            mode=str(data.get("mode", "")),
            output_url=str(data.get("output_url", "")),
            started_at=float(data.get("started_at", 0)),
        )
    except Exception:
        return None
    if not is_pid_running(proc.pid):
        return None
    cmdline = pid_cmdline(proc.pid)
    if proc.cmd and proc.cmd[0] not in cmdline:
        # stale PID reused
        return None
    return proc


def save_managed(pid_file: Path, proc: ManagedProcess) -> None:
    _write_json(pid_file, asdict(proc))


def clear_managed(pid_file: Path) -> None:
    try:
        pid_file.unlink()
    except FileNotFoundError:
        pass


@contextmanager
def _lock(lock_file: Path):
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with lock_file.open('w') as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        yield


def start_process(cmd: list[str], pid_file: Path, mode: str, output_url: str, log_file: Path) -> ManagedProcess:
    lock_file = pid_file.with_suffix('.lock')
    with _lock(lock_file):
        existing = load_managed(pid_file)
        if existing:
            raise ProcessError(f"Ya existe un proceso administrado (PID {existing.pid}, modo {existing.mode})")
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_f = log_file.open("ab")
        try:
            p = subprocess.Popen(
                cmd,
                stdout=log_f,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
        finally:
            log_f.close()
        proc = ManagedProcess(pid=p.pid, cmd=cmd, mode=mode, output_url=output_url, started_at=time.time())
        save_managed(pid_file, proc)
        return proc


def stop_process(pid_file: Path, timeout: float = 8.0) -> bool:
    proc = load_managed(pid_file)
    if not proc:
        clear_managed(pid_file)
        return False
    try:
        os.kill(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        clear_managed(pid_file)
        return False
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not is_pid_running(proc.pid):
            clear_managed(pid_file)
            return True
        time.sleep(0.2)
    try:
        os.kill(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    clear_managed(pid_file)
    return True
