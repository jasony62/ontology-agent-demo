"""`ontologyctl rules` 子命令测试（#590）。

只测 CLI 契约：退出码 0/1/3/5、`--min-coverage` 达标与不达标、manifest
缺失时的降级。数据来自 `examples/agent_task` 的 tmp 副本，不碰运行态。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

AGENT_TASK = ROOT / "examples" / "agent_task"


def _load_ctl():
    path = ROOT / "scripts" / "ontologyctl.py"
    spec = importlib.util.spec_from_file_location("ontologyctl_rules_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Cfg:
    def __init__(self, root: Path, default: str | None):
        self.root = str(root)
        self._default = default

    def effective_default(self):
        return self._default

    def installed(self):
        root = Path(self.root)
        if not root.is_dir():
            return []
        return sorted(
            p.name for p in root.iterdir()
            if p.is_dir() and (p / "__init__.py").is_file()
        )


@pytest.fixture
def ctl(tmp_path, monkeypatch):
    mod = _load_ctl()
    monkeypatch.setattr(mod, "PROJECT_ROOT", str(tmp_path))
    return mod


@pytest.fixture
def runtime(tmp_path):
    root = tmp_path / "domains"
    root.mkdir()
    shutil.copytree(
        AGENT_TASK, root / "agent_task",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    return root


@pytest.fixture
def cfg(ctl, runtime, monkeypatch):
    """把 CLI 的配置解析固定到 tmp 运行态。"""

    def install(default="agent_task"):
        monkeypatch.setattr(ctl, "_load_cfg", lambda args: _Cfg(runtime, default))

    install()
    return install


def _args(**kw):
    return argparse.Namespace(
        rules_action=kw.pop("rules_action", "check"),
        name=kw.pop("name", None),
        src=kw.pop("src", None),
        min_coverage=kw.pop("min_coverage", None),
        pretty=False,
        **kw,
    )


# ---------------------------------------------------------------- check


def test_check_clean(ctl, cfg):
    result = ctl.cmd_rules(_args())

    assert ctl.cli_contract.exit_code(result) == 0
    assert result["ok"] is True
    assert result["counts"] == {"declared": 9, "files": 7, "cases_refs": 8}


def test_check_reports_inconsistent_with_exit_1(ctl, cfg, runtime):
    path = runtime / "agent_task" / "rules" / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["rules"] = [r for r in data["rules"] if r["id"] != "R2a"]
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    result = ctl.cmd_rules(_args())

    assert ctl.cli_contract.exit_code(result) == 1
    assert result["ok"] is False
    assert result["error_code"] == "INCONSISTENT"
    assert any(d["kind"] == "missing_in_manifest" for d in result["diffs"])


def test_check_reports_undeclared_produces_with_exit_1(ctl, cfg, runtime):
    """P1 型扰动（#777）：文件 CONSTRUCT 出未登记谓词 → 非 0 退出。"""
    path = runtime / "agent_task" / "rules" / "R6a_can_review.ttl"
    path.write_text(
        path.read_text(encoding="utf-8") + """

demo:R6a_extra a sh:SPARQLRule ;
  sh:construct \"\"\"
    PREFIX demo: <http://ontology.localhost/agent-task#>
    CONSTRUCT { ?agent demo:undeclared_output ?this }
    WHERE { ?this demo:needs_second_review true . ?agent a demo:Agent . }
  \"\"\" .

demo:CanReviewShape sh:rule demo:R6a_extra .
""",
        encoding="utf-8",
    )

    result = ctl.cmd_rules(_args())

    assert ctl.cli_contract.exit_code(result) == 1
    assert result["ok"] is False
    assert result["error_code"] == "INCONSISTENT"
    assert any(d["kind"] == "undeclared_produces" for d in result["diffs"])


def test_check_reports_declared_not_produced_with_exit_1(ctl, cfg, runtime):
    """P2 型扰动（#777）：manifest 与文件实际产出错配 → 非 0 退出。"""
    path = runtime / "agent_task" / "rules" / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for rule in data["rules"]:
        if rule["id"] == "R6a":
            rule["produces"] = ["demo:can_own"]
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    result = ctl.cmd_rules(_args())

    assert ctl.cli_contract.exit_code(result) == 1
    assert result["ok"] is False
    assert result["error_code"] == "INCONSISTENT"
    assert any(d["kind"] == "declared_not_produced" for d in result["diffs"])


def test_unknown_domain_is_exit_5(ctl, cfg):
    result = ctl.cmd_rules(_args(name="nope"))

    assert ctl.cli_contract.exit_code(result) == 5
    assert result["error_code"] == "DOMAIN_NOT_FOUND"


def test_no_default_domain_is_exit_3(ctl, cfg, runtime):
    cfg(default=None)

    result = ctl.cmd_rules(_args())

    assert ctl.cli_contract.exit_code(result) == 3
    # #593：错误码统一为 DOMAIN_NOT_FOUND，提示 domain list；退出码仍按 #590 为 3。
    assert result["error_code"] == "DOMAIN_NOT_FOUND"
    assert "domain list" in result["fix"]


def test_from_resolves_source_package_not_default(ctl, cfg):
    """`--from` 必须解析到给定目录，不能回落到已安装的默认领域。"""
    result = ctl.cmd_rules(_args(src=str(AGENT_TASK)))

    assert ctl.cli_contract.exit_code(result) == 0
    assert Path(result["package"]) == AGENT_TASK.resolve()


def test_from_missing_dir_reports_path(ctl, cfg, tmp_path):
    missing = tmp_path / "not_here"
    result = ctl.cmd_rules(_args(src=str(missing)))

    assert ctl.cli_contract.exit_code(result) == 5
    assert result["error_code"] == "DOMAIN_NOT_FOUND"
    assert "not_here" in result["error"]


def test_core_api_is_importable_and_matches_cli(ctl, cfg):
    from domains import rules_catalog

    core = rules_catalog.check_rules(AGENT_TASK, domain="agent_task")
    cli = ctl.cmd_rules(_args(src=str(AGENT_TASK)))

    # CLI 只做薄封装：成功结果与核心函数逐字段一致。
    assert cli == core
    assert core["counts"] == {"declared": 9, "files": 7, "cases_refs": 8}
    # 旧导入路径仍可用（#590 已发布的调用名）。
    from domains import rules_manifest

    assert rules_manifest.check(AGENT_TASK)["counts"] == core["counts"]


def test_core_api_does_not_load_domain_module():
    code = (
        "import sys\n"
        f"import sys as _s; _s.path.insert(0, {str(ROOT)!r})\n"
        "from domains.rules_catalog import check_rules, coverage_rules\n"
        f"check_rules({str(AGENT_TASK)!r})\n"
        f"coverage_rules({str(AGENT_TASK)!r})\n"
        "print('domains.agent_task' in sys.modules)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, timeout=120, cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "False"


# ---------------------------------------------------------------- coverage


def test_coverage_clean(ctl, cfg):
    result = ctl.cmd_rules(_args(rules_action="coverage"))

    assert ctl.cli_contract.exit_code(result) == 0
    assert result["ok"] is True
    assert len(result["matrix"]) == 9
    assert result["coverage"]["any_positive"]["ratio"] == 0.778
    assert result["boundary_inferrable"] is False


@pytest.mark.parametrize(
    "spec, expected_exit",
    [
        ("any_positive=0.8", 1),   # 7/9 = 0.778 < 0.8
        ("any_positive=0.7", 0),
        ("all_three=0", 0),        # 边界值：0 不小于 0，不误报
        ("all_three=0.1", 1),
    ],
)
def test_min_coverage_threshold(ctl, cfg, spec, expected_exit):
    result = ctl.cmd_rules(_args(rules_action="coverage", min_coverage=spec))

    assert ctl.cli_contract.exit_code(result) == expected_exit
    assert result["min_coverage"]["met"] is (expected_exit == 0)


@pytest.mark.parametrize(
    "spec",
    ["", "nope=0.8", "any_positive", "any_positive=abc", "any_positive=1.5"],
)
def test_min_coverage_bad_spec_is_exit_5(ctl, cfg, spec):
    result = ctl.cmd_rules(_args(rules_action="coverage", min_coverage=spec))

    assert ctl.cli_contract.exit_code(result) == 5
    assert result["error_code"] == "INVALID_ARGUMENT"


# ---------------------------------------------------------------- 降级


def test_check_without_manifest(ctl, cfg, runtime):
    (runtime / "agent_task" / "rules" / "manifest.json").unlink()

    result = ctl.cmd_rules(_args())

    assert ctl.cli_contract.exit_code(result) == 1
    assert result["error_code"] == "INCONSISTENT"
    assert any("包内无 manifest" in d["detail"] for d in result["diffs"])


def test_coverage_without_manifest_still_runs(ctl, cfg, runtime):
    (runtime / "agent_task" / "rules" / "manifest.json").unlink()

    result = ctl.cmd_rules(_args(rules_action="coverage"))

    assert ctl.cli_contract.exit_code(result) == 0
    assert result["ok"] is True
    assert result["manifest_inconsistent"] is True


# ---------------------------------------------------------------- 结构性


def test_rules_command_is_registered_and_read_only(ctl):
    assert "rules" in ctl.SUBCOMMANDS
    assert "只读" in ctl.SUBCOMMANDS["rules"][1]
    # 只读入口都走 emit，整个脚本没有裸 print（与 test_cli_contract 同一口径）
    assert "print(" not in (ROOT / "scripts" / "ontologyctl.py").read_text(encoding="utf-8")
