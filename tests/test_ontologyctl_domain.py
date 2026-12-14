"""`ontologyctl domain` 子命令测试：list / uninstall / use。

安装（install）由 `tests/test_installer.py` 覆盖，这里只测运维侧的三件事：
    - list：已安装清单要能回答"装的是哪份、本体与形状文件在哪"；
    - list --scan：候选目录只读盘点，且能区分"装过"与"装的是这份"；
    - uninstall：先备份再移除，且拒绝把当前默认领域卸掉（否则服务起不来）；
    - use：写的是配置文件而不是内存——三个进程（API/MCP/CLI）都读它。

全部使用 tmp_path，不碰真实运行态 domains/。
"""

import argparse
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

AGENT_TASK = os.path.join(ROOT, "examples", "agent_task")
MINIMAL = os.path.join(ROOT, "examples", "_minimal")


def _load_ctl():
    """按路径加载 scripts/ontologyctl.py（scripts/ 不是包）。"""
    path = os.path.join(ROOT, "scripts", "ontologyctl.py")
    spec = importlib.util.spec_from_file_location("ontologyctl_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def ctl(tmp_path, monkeypatch):
    """CLI 模块 + 隔离的项目根（backups / config 都落在 tmp 里）。

    CI 干净检出时 `tests/conftest.py` 会设置 ONTOLOGY_DOMAINS_ROOT 指向临时
    领域副本；这里测的是 CLI 自己的配置解析，必须摘掉这两个环境变量，否则
    `_load_cfg` 会优先读 conftest 的临时 root。
    """
    mod = _load_ctl()
    monkeypatch.setattr(mod, "PROJECT_ROOT", str(tmp_path))
    monkeypatch.delenv("ONTOLOGY_DOMAINS_ROOT", raising=False)
    monkeypatch.delenv("ONTOLOGY_DOMAIN", raising=False)
    return mod


@pytest.fixture
def runtime(tmp_path):
    """两个领域已安装的运行态 root。"""
    root = tmp_path / "domains"
    root.mkdir()
    for src, name in ((AGENT_TASK, "agent_task"), (MINIMAL, "minimal")):
        shutil.copytree(src, root / name, ignore=shutil.ignore_patterns("__pycache__"))
    return root


def _args(**kw):
    return argparse.Namespace(**kw)


# ---------------------------------------------------------------- list

def test_list_reports_paths_and_default(ctl, runtime):
    r = ctl._domain_list(_args(to=str(runtime), scan=None))

    assert r["ok"] is True
    names = {d["name"] for d in r["domains"]}
    assert names == {"agent_task", "minimal"}
    entry = next(d for d in r["domains"] if d["name"] == "agent_task")
    assert entry["onto_file"].endswith("agent_task_ontology.owl")
    # 形状文件随领域包走（P3-1）：list 要能直接回答它在哪
    assert entry["shapes_file"].endswith(os.path.join("shapes", "agent_task.ttl"))
    # 没有配置默认领域时（临时 root），谁都不是默认
    assert r["default"] is None
    assert all(d["is_default"] is False for d in r["domains"])


def test_list_scan_marks_candidates(ctl, runtime, tmp_path):
    scan_src = tmp_path / "candidates"
    scan_src.mkdir()
    shutil.copytree(AGENT_TASK, scan_src / "agent_task",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(MINIMAL, scan_src / "brand_new",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (scan_src / "not_a_package").mkdir()          # 没有 __init__.py → 不算候选

    r = ctl._domain_list(_args(to=str(runtime), scan=str(scan_src)))
    cands = {c["name"]: c for c in r["scan"]["candidates"]}

    assert set(cands) == {"agent_task", "brand_new"}
    assert cands["agent_task"]["installed"] is True
    assert cands["agent_task"]["up_to_date"] is True    # 内容一致
    assert cands["brand_new"]["installed"] is False


def test_scan_detects_stale_copy(ctl, runtime, tmp_path):
    """装过 ≠ 装的是这份：内容变了要能看出来（重新装是最常见的需求）。"""
    scan_src = tmp_path / "candidates"
    scan_src.mkdir()
    shutil.copytree(AGENT_TASK, scan_src / "agent_task",
                    ignore=shutil.ignore_patterns("__pycache__"))
    with open(scan_src / "agent_task" / "config.json", "a", encoding="utf-8") as f:
        f.write("\n")

    r = ctl._domain_list(_args(to=str(runtime), scan=str(scan_src)))
    cand = next(c for c in r["scan"]["candidates"] if c["name"] == "agent_task")
    assert cand["installed"] is True
    assert cand["up_to_date"] is False


def test_scan_missing_dir_is_reported(ctl, runtime):
    r = ctl._domain_list(_args(to=str(runtime), scan="/nonexistent/dir"))
    assert "error" in r["scan"]["candidates"][0]


# ---------------------------------------------------------------- uninstall

def test_uninstall_backs_up_before_removing(ctl, runtime):
    r = ctl._domain_uninstall(_args(name="minimal", to=str(runtime), force=False))

    assert r["ok"] is True
    assert not (runtime / "minimal").exists()
    # 备份不是"删掉"而是"挪走"：装错了还能拿回来
    assert os.path.isdir(r["backup"])
    assert os.path.isfile(os.path.join(r["backup"], "__init__.py"))
    assert r["installed_domains"] == ["agent_task"]


def test_uninstall_refuses_default_domain(ctl, runtime, tmp_path):
    """默认领域卸掉会让服务起不来——默认拒绝，--force 才放行。"""
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "domain.json").write_text(
        json.dumps({"domains": {"root": str(runtime), "default": "agent_task"}}),
        encoding="utf-8",
    )

    blocked = ctl._domain_uninstall(_args(name="agent_task", to=str(runtime), force=False))
    assert blocked["ok"] is False
    assert "当前默认领域" in blocked["error"]
    assert (runtime / "agent_task").is_dir()

    forced = ctl._domain_uninstall(_args(name="agent_task", to=str(runtime), force=True))
    assert forced["ok"] is True


def test_uninstall_unknown_domain(ctl, runtime):
    r = ctl._domain_uninstall(_args(name="nope", to=str(runtime), force=False))
    assert r["ok"] is False
    assert "未安装" in r["error"]


# ---------------------------------------------------------------- use

def test_use_writes_default_to_config(ctl, runtime):
    r = ctl._domain_use(_args(name="minimal", to=str(runtime)))

    assert r["ok"] is True
    with open(r["config"], encoding="utf-8") as f:
        written = json.loads(f.read())
    assert written["domains"]["default"] == "minimal"
    # 以模板为基线：不能只写 default 一个字段，把 root/watch 顺手丢掉
    assert "root" in written["domains"]
    assert "MCP" in r["note"]                    # 明确告知 MCP 需重启


def test_use_rejects_unknown_domain(ctl, runtime):
    r = ctl._domain_use(_args(name="nope", to=str(runtime)))
    assert r["ok"] is False
    assert "未安装" in r["error"]


def test_use_preserves_existing_config_fields(ctl, runtime, tmp_path):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    cfg = cfg_dir / "domain.json"
    cfg.write_text(json.dumps({
        "domains": {"root": str(runtime), "default": "agent_task",
                    "watch": {"enabled": True, "interval": 5.0}},
        "servers": {"api_port": 8123},
    }), encoding="utf-8")

    ctl._domain_use(_args(name="minimal", to=str(runtime)))
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["domains"]["default"] == "minimal"
    assert data["domains"]["watch"] == {"enabled": True, "interval": 5.0}
    assert data["servers"]["api_port"] == 8123


# ---------------------------------------------------------------- ensure / 首次安装默认

def test_ensure_installs_first_domain_and_sets_default(ctl):
    """干净运行态：ensure 安装来源并写默认，后续启动不再需要手工 use。"""
    r = ctl._domain_ensure(_args(
        src=AGENT_TASK, name=None, to=None, force=False, no_default=False,
    ))

    assert r["ok"] is True, r
    assert r["action"] == "installed"
    assert (Path(ctl.PROJECT_ROOT) / "domains" / "agent_task" / "__init__.py").is_file()
    cfg = json.loads(
        (Path(ctl.PROJECT_ROOT) / "config" / "domain.json").read_text(encoding="utf-8")
    )
    assert cfg["domains"]["default"] == "agent_task"

    # 第二次执行是 no-op，不会重复安装
    again = ctl._domain_ensure(_args(
        src=AGENT_TASK, name=None, to=None, force=False, no_default=False,
    ))
    assert again["ok"] is True
    assert again["action"] == "none"


def test_ensure_ambiguous_multiple_domains_fails_with_actionable_hint(ctl, runtime):
    """多个领域 + 无 default：明确报歧义，不静默挑一个。"""
    r = ctl._domain_ensure(_args(
        src=AGENT_TASK, name=None, to=str(runtime), force=False, no_default=False,
    ))

    assert r["ok"] is False
    assert r["action"] == "ambiguous"
    assert "domain use" in r["error"]
    assert "未指定默认领域" in r["error"]


def test_second_install_does_not_override_existing_default(ctl):
    """首次安装写默认；再装第二个领域时不能把用户已有的默认改掉。"""
    first = ctl._domain_install(_args(
        src=AGENT_TASK, name=None, to=None, force=False, no_default=False,
    ))
    assert first["ok"] is True
    cfg_path = Path(ctl.PROJECT_ROOT) / "config" / "domain.json"
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["domains"]["default"] == "agent_task"

    second = ctl._domain_install(_args(
        src=MINIMAL, name=None, to=None, force=False, no_default=False,
    ))
    assert second["ok"] is True
    assert second.get("default") is None
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["domains"]["default"] == "agent_task"


def test_ensure_repairs_stale_default(ctl):
    """配置里的 default 指向已删除领域：ensure 安装后要改回可用领域。"""
    cfg_dir = Path(ctl.PROJECT_ROOT) / "config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "domain.json").write_text(
        json.dumps({"domains": {"root": "domains", "default": "gone"}}),
        encoding="utf-8",
    )

    r = ctl._domain_ensure(_args(
        src=AGENT_TASK, name=None, to=None, force=False, no_default=False,
    ))

    assert r["ok"] is True, r
    assert r["default"] == "agent_task"
    cfg = json.loads((cfg_dir / "domain.json").read_text(encoding="utf-8"))
    assert cfg["domains"]["default"] == "agent_task"


def test_install_surfaces_gate_asset_hints_without_blocking(ctl, tmp_path):
    """#619：安装缺素材的包时终端（JSON 输出）可见 G3/G4 提示，安装照常成功。"""
    src = tmp_path / "src" / "minimal"
    shutil.copytree(MINIMAL, src, ignore=shutil.ignore_patterns("__pycache__"))
    (src / "gates_smoke.json").unlink()
    shutil.rmtree(src / "shapes")
    root = tmp_path / "domains"

    r = ctl._domain_install(_args(
        src=str(src), name=None, to=str(root), force=False, no_default=True,
    ))

    assert r["ok"] is True
    assert r["installed"] is True
    assert r["gate_assets"]["complete"] is False
    assert (root / "minimal" / "__init__.py").is_file()
    rendered = json.dumps(r, ensure_ascii=False)
    assert "本包未提供 G3 断言集" in rendered
    assert "本包未提供 G4 形状" in rendered
    assert "相关闸门将跳过" in rendered


def test_install_warns_when_overwrite_downgrades_runtime(ctl, tmp_path):
    """#577：--force 覆盖更新的运行副本时，结果最前方带可读提示。"""
    src = tmp_path / "src" / "minimal"
    shutil.copytree(MINIMAL, src, ignore=shutil.ignore_patterns("__pycache__"))
    (src / "cq_tests.json").write_text(json.dumps({
        "schema_version": 1, "content_version": 1, "cases": [],
    }), encoding="utf-8")
    root = tmp_path / "domains"

    first = ctl._domain_install(_args(
        src=str(src), name=None, to=str(root), force=False, no_default=True,
    ))
    assert first["ok"] is True
    assert first["content_downgrade"] is None

    runtime = root / "minimal"
    (runtime / "cq_tests.json").write_text(json.dumps({
        "schema_version": 1, "content_version": 2, "cases": [],
    }), encoding="utf-8")
    (runtime / "releases").mkdir()
    (runtime / "cq_ci").mkdir()

    second = ctl._domain_install(_args(
        src=str(src), name=None, to=str(root), force=True, no_default=True,
    ))

    assert second["ok"] is True
    assert list(second)[0] == "warning"
    assert "v2" in second["warning"] and "v1" in second["warning"]
    assert "releases/" in second["warning"] and "cq_ci/" in second["warning"]
    assert second["content_downgrade"]["seed_version"] == {"target": 2, "source": 1}
    assert second["content_downgrade"]["backup"] in second["warning"]


def test_uninstall_same_microsecond_gets_unique_backup(ctl, runtime, tmp_path, monkeypatch):
    """#579：install + uninstall 落在同一微秒也不撞目录，不覆盖已有备份。"""
    from datetime import datetime as real_datetime

    import domains.installer as installer_mod

    class FrozenDatetime:
        @classmethod
        def now(cls, tz=None):
            return real_datetime(2026, 12, 13, 9, 39, 47, 123456, tzinfo=tz)

    monkeypatch.setattr(installer_mod, "datetime", FrozenDatetime)

    backups = tmp_path / "backups" / "domains"
    # 同时占住「秒级」与「微秒级」两种备份名：无论唯一化是否生效都要撞上。
    second_taken = backups / "minimal-20261213-093947"
    second_taken.mkdir(parents=True)
    (second_taken / "keep.txt").write_text("second-precision", encoding="utf-8")
    taken = backups / "minimal-20261213-093947-123456"
    taken.mkdir()
    (taken / "keep.txt").write_text("previous", encoding="utf-8")

    r = ctl._domain_uninstall(_args(name="minimal", to=str(runtime), force=False))

    assert r["ok"] is True
    assert Path(r["backup"]).name == "minimal-20261213-093947-123456-2"
    # 已有备份原样保留，新备份内容正确。
    assert (taken / "keep.txt").read_text(encoding="utf-8") == "previous"
    assert (second_taken / "keep.txt").read_text(encoding="utf-8") == "second-precision"
    assert (Path(r["backup"]) / "__init__.py").is_file()


# ---------------------------------------------------------------- export（#595）


def test_export_copies_package_and_leaves_runtime_untouched(ctl, runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(runtime))
    record_dir = runtime / ".installed"
    record_dir.mkdir()
    record = record_dir / "minimal.json"
    record.write_text(json.dumps({"source": "/somewhere/minimal"}), encoding="utf-8")
    before = sorted(p.relative_to(runtime).as_posix() for p in runtime.rglob("*"))
    out = tmp_path / "takeout"

    result = ctl._domain_export(_args(name="minimal", export_to=str(out), force=False))

    assert result["ok"] is True
    exported = out / "minimal"
    assert result["target"] == str(exported.resolve())
    assert (exported / "__init__.py").is_file()
    assert (exported / "guide.json").is_file()
    assert not (exported / "__pycache__").exists()
    # 运行态副本原样：export 不写回、不搬走、不改安装记录。
    after = sorted(p.relative_to(runtime).as_posix() for p in runtime.rglob("*"))
    assert after == before
    assert record.read_text(encoding="utf-8") == json.dumps({"source": "/somewhere/minimal"})


@pytest.mark.skipif(os.name == "nt", reason="POSIX 权限位")
def test_export_normalizes_restrictive_file_modes(ctl, runtime, tmp_path, monkeypatch):
    """验收 3 / 4：固化通道留下的 600 文件，导出后是可交付的 644；内容身份不变。"""
    from domains.registry import package_content_hash

    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(runtime))
    source = runtime / "agent_task"
    (source / "agent_task_ontology.owl").chmod(0o600)
    (source / "cq_tests.json").chmod(0o600)
    before_hash = package_content_hash(source)

    out = tmp_path / "takeout"
    result = ctl._domain_export(_args(name="agent_task", export_to=str(out), force=False))

    assert result["ok"] is True
    exported = out / "agent_task"
    assert {p.stat().st_mode & 0o777 for p in exported.rglob("*") if p.is_file()} == {0o644}
    assert {p.stat().st_mode & 0o777 for p in exported.rglob("*") if p.is_dir()} == {0o755}
    # 权限不参与内容身份：导出包内容哈希与源一致。
    assert package_content_hash(exported) == before_hash
    # 导出只改交付副本，运行态文件保持原权限。
    assert (source / "agent_task_ontology.owl").stat().st_mode & 0o777 == 0o600
    assert (source / "cq_tests.json").stat().st_mode & 0o777 == 0o600


def test_exported_package_can_be_installed(ctl, runtime, tmp_path, monkeypatch):
    from domains.installer import install

    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(runtime))
    out = tmp_path / "takeout"
    ctl._domain_export(_args(name="minimal", export_to=str(out), force=False))

    installed = install(out / "minimal", root=tmp_path / "other")

    assert installed["installed"] is True
    assert installed["name"] == "minimal"


def test_export_refuses_existing_target_without_force(ctl, runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(runtime))
    out = tmp_path / "takeout"
    existing = out / "minimal"
    existing.mkdir(parents=True)
    (existing / "keep.txt").write_text("mine", encoding="utf-8")

    result = ctl._domain_export(_args(name="minimal", export_to=str(out), force=False))

    assert result["ok"] is False
    assert result["error_code"] == "CONFLICT"
    assert "--force" in result["fix"]
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "mine"
    assert not (existing / "__init__.py").exists()


def test_export_force_replaces_existing_target(ctl, runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(runtime))
    out = tmp_path / "takeout"
    existing = out / "minimal"
    existing.mkdir(parents=True)
    (existing / "keep.txt").write_text("mine", encoding="utf-8")

    result = ctl._domain_export(_args(name="minimal", export_to=str(out), force=True))

    assert result["ok"] is True
    assert result["replaced"] is True
    assert not (existing / "keep.txt").exists()
    assert (existing / "__init__.py").is_file()


def test_export_requires_explicit_to(ctl, runtime, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(runtime))

    result = ctl._domain_export(_args(name="minimal", export_to=None, force=False))

    assert result["ok"] is False
    assert result["error_code"] == "INVALID_ARGUMENT"


def test_export_unknown_domain(ctl, runtime, tmp_path, monkeypatch):
    monkeypatch.setenv("ONTOLOGY_DOMAINS_ROOT", str(runtime))

    result = ctl._domain_export(_args(name="nope", export_to=str(tmp_path), force=False))

    assert result["ok"] is False
    assert result["error_code"] == "DOMAIN_NOT_FOUND"
