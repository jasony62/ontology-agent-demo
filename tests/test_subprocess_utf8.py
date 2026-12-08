"""子进程 UTF-8 契约（Windows CI 回归，#515 引入 Windows job 后长红）。

Windows 的 Python 子进程默认按 locale（cp1252）输出，脚本 / probe 一 print
中文就 `UnicodeEncodeError`；父进程 `subprocess.run(text=True)` 也按 cp1252
解码。这里钉住 `py_subprocess_env` 总是覆盖父环境里的编码设置，并且子进程
输出的中文能按 UTF-8 原样解回来。
"""

from __future__ import annotations

import subprocess
import sys

from _helpers import py_subprocess_env


def test_py_subprocess_env_forces_utf8_over_parent_locale(monkeypatch):
    # 模拟一个把编码钉成 ASCII 的父进程（Windows 上等价于 cp1252）。
    monkeypatch.setenv("PYTHONIOENCODING", "ascii")
    monkeypatch.setenv("PYTHONUTF8", "0")

    env = py_subprocess_env()
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert env["PYTHONUTF8"] == "1"

    proc = subprocess.run(
        [sys.executable, "-c", "print('导入的本体：中文')"],
        env=env, capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "导入的本体：中文"
