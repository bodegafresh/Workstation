import subprocess, sys, os
from pathlib import Path


def test_cli_help():
    env = os.environ.copy()
    src = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = src + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    p = subprocess.run([sys.executable, "-m", "gopro_controller.cli", "--help"], capture_output=True, text=True, env=env)
    assert p.returncode == 0
    assert "horizontal" in p.stdout


def test_cli_config_path(tmp_path):
    env = os.environ.copy()
    src = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = src + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["XDG_CONFIG_HOME"] = str(tmp_path / "cfg")
    env["XDG_STATE_HOME"] = str(tmp_path / "state")
    env["XDG_RUNTIME_DIR"] = str(tmp_path / "run")
    p = subprocess.run([sys.executable, "-m", "gopro_controller.cli", "config", "path"], capture_output=True, text=True, env=env)
    assert p.returncode == 0
    assert "gopro-obs-controller/config.toml" in p.stdout
