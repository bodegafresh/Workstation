from __future__ import annotations

from .cli import cmd_doctor


def run_doctor() -> int:
    return cmd_doctor()
