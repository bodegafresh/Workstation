from pathlib import Path
import time
from gopro_controller.processes import start_process, load_managed, stop_process


def test_start_stop_process(tmp_path: Path):
    pid_file = tmp_path / "proc.pid"
    log_file = tmp_path / "proc.log"
    cmd = ["sleep", "30"]
    proc = start_process(cmd, pid_file, "horizontal", "udp://127.0.0.1:8557", log_file)
    assert proc.pid > 0
    loaded = load_managed(pid_file)
    assert loaded is not None
    assert stop_process(pid_file) is True
    assert load_managed(pid_file) is None
