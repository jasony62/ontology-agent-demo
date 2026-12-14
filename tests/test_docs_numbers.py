"""手册里的「运行快照」数字必须与**仓库基线**一致（#99 / #612）。

这些数字是某一版本的实测快照，不是契约；本体 / 规则层改动后容易忘记同步文档。
用子进程跑脚本，避免 /api/infer 对共享引擎的改动影响其它测试。

#612：校验基准固定为 `examples/agent_task` 的隔离 root，而不是「本机当前
安装的领域」——否则本机装了训练态副本，同样的代码会被误报 17 处过期。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from _helpers import py_subprocess_env

ROOT = Path(__file__).resolve().parents[1]


def _run(args, *, env=None, cwd=ROOT):
    """跑子进程并固定按 UTF-8 解码（Windows 父进程 locale 可能是 cp1252）。"""
    return subprocess.run(
        args, cwd=cwd, env=env or py_subprocess_env(),
        capture_output=True, text=True, encoding="utf-8",
    )


def test_docs_numbers_match_baseline(tmp_path):
    """#612：隔离 root 里装仓库基线，手册数字与它比对，不依赖本机装了什么。"""
    root = tmp_path / "domains"
    root.mkdir()
    shutil.copytree(
        ROOT / "examples" / "agent_task", root / "agent_task",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    env = py_subprocess_env(
        ONTOLOGY_DOMAINS_ROOT=str(root),
        ONTOLOGY_DOMAIN="agent_task",
        # 工作区根一并隔离：本机残留的导入态工作区不应影响「当前领域」判定。
        ONTOLOGY_WORKSPACES_ROOT=str(tmp_path / "workspaces"),
    )
    proc = _run([sys.executable, str(ROOT / "scripts" / "check_docs_numbers.py")], env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_imported_mode_returns_actionable_message(tmp_path):
    """#190：导入态没有领域规则层，脚本应返回 2 并提示切回默认领域，不抛 TypeError。"""
    env = py_subprocess_env(ONTOLOGY_WORKSPACES_ROOT=tmp_path)
    owl = ROOT / "examples" / "agent_task" / "agent_task_ontology.owl"
    prep = _run(
        [sys.executable, "-c",
         "from api import workspaces;"
         f"content = open({str(owl)!r}, 'rb').read();"
         "meta, _ = workspaces.create(content, 'demo.owl');"
         "workspaces.set_current(meta['id'], 'imported')"],
        env=env,
    )
    assert prep.returncode == 0, prep.stdout + prep.stderr

    proc = _run(
        [sys.executable, str(ROOT / "scripts" / "check_docs_numbers.py")],
        env=env,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "导入的本体" in proc.stdout
    assert "/api/domains/agent_task/activate" in proc.stdout
    assert "TypeError" not in proc.stderr
