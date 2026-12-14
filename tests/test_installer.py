"""P0-3 安装器测试：契约校验、路径逃逸、覆盖备份、失败不落盘。

原则：安装是"复制进运行态"的唯一入口，任何校验失败都不能在 root 下
留下目标目录或 staging 残留。
"""

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from domains.installer import (  # noqa: E402
    InstallError,
    install,
    tree_hash,
    validate_package,
)


def make_pkg(parent, name="src_pkg", *, creator=True, extra_init="", files=None,
             declare_name=True):
    pkg = parent / name
    pkg.mkdir(parents=True, exist_ok=True)
    lines = []
    if declare_name:
        lines.append(f"NAME = {name!r}")
    lines.append("DESCRIPTION = 'demo 领域'")
    if creator:
        lines += [
            "class _Adapter:",
            "    CAPABILITIES = ()",
            "",
            "",
            "def create_adapter_ctx(ctx):",
            "    return _Adapter()",
        ]
    lines.append(extra_init)
    (pkg / "__init__.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    # 说明文件是契约必填（安装期同样校验），本文件测安装流程本身。
    (pkg / "guide.json").write_text(json.dumps({
        "guide_version": "1",
        "display_name": name,
        "summary": "安装器测试用最小说明。",
        "scenarios": [],
        "covers": ["安装"],
        "not_covers": [],
        "capability_notes": {},
        "constraints": [],
        "examples": [],
        "integrations": [],
    }, ensure_ascii=False), encoding="utf-8")
    for rel, content in (files or {}).items():
        target = pkg / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return pkg


# ---------------- 正常安装 ----------------


def test_install_copies_and_records(tmp_path):
    src = make_pkg(tmp_path / "examples", "agent_task", files={"onto.owl": "<rdf/>"})
    root = tmp_path / "domains"

    result = install(src, root=root)

    assert result["installed"] is True
    assert result["name"] == "agent_task"
    assert (root / "agent_task" / "__init__.py").is_file()
    assert (root / "agent_task" / "onto.owl").is_file()

    record = json.loads((root / ".installed" / "agent_task.json").read_text(encoding="utf-8"))
    assert record["source"] == str(src.resolve())
    assert record["checksum"] == result["checksum"]
    assert record["installed_at"]


def test_install_excludes_pycache(tmp_path):
    src = make_pkg(tmp_path / "examples", "p", files={"__pycache__/x.pyc": "junk"})
    root = tmp_path / "domains"
    install(src, root=root)
    assert not (root / "p" / "__pycache__").exists()


def test_install_does_not_pollute_source_with_bytecode(tmp_path):
    """校验会 import 一次源包，这次 import 不许在源目录留下 `__pycache__`。

    安装器对外的承诺是"只读源、只改 root"。禁用字节码之前，它会把自己校验用的
    `__pycache__` 留进用户给的那个包（`examples/` 里就会多出目录），装完的副本
    也带着它——CI 的 test_install_excludes_pycache 正是这么红的。

    这条为什么在开发机上一直绿：WorkBuddy 注入的 sitecustomize 把
    `sys.dont_write_bytecode` 设成了 True，本地压根不产生 pyc。所以这里显式
    打开写字节码，否则这条断言等于没测。
    """
    src = make_pkg(tmp_path / "examples", "p")
    prev = sys.dont_write_bytecode
    sys.dont_write_bytecode = False        # 模拟普通环境（CI / 用户机器）
    try:
        install(src, root=tmp_path / "domains")
    finally:
        sys.dont_write_bytecode = prev

    assert not (src / "__pycache__").exists(), "安装器往源目录写了字节码"
    assert not (tmp_path / "domains" / "p" / "__pycache__").exists()


def test_install_with_explicit_name(tmp_path):
    """源目录名不合法（含横线）且包内未声明 NAME 时，用 --name 指定安装名。"""
    src = make_pkg(tmp_path / "src", "my-domain", declare_name=False)
    root = tmp_path / "domains"

    result = install(src, root=root, name="finance_ops")
    assert result["name"] == "finance_ops"
    assert (root / "finance_ops" / "__init__.py").is_file()


def test_missing_guide_file_rejected(tmp_path):
    """说明文件是契约必填：安装期就拒绝，不留到启动时才失败。"""
    src = make_pkg(tmp_path / "examples", "p")
    (src / "guide.json").unlink()

    with pytest.raises(InstallError, match="guide.json"):
        install(src, root=tmp_path / "domains")
    assert not (tmp_path / "domains" / "p").exists()


def test_invalid_guide_slot_rejected(tmp_path):
    src = make_pkg(tmp_path / "examples", "p")
    data = json.loads((src / "guide.json").read_text(encoding="utf-8"))
    del data["summary"]
    (src / "guide.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(InstallError, match="summary"):
        validate_package(src)


# ---------------- 冲突与覆盖 ----------------


def test_existing_target_requires_force(tmp_path):
    src = make_pkg(tmp_path / "examples", "p")
    root = tmp_path / "domains"
    install(src, root=root)

    with pytest.raises(InstallError, match="已存在"):
        install(src, root=root)


def test_force_backs_up_old_version(tmp_path):
    src = make_pkg(tmp_path / "examples", "p")
    root = tmp_path / "domains"
    install(src, root=root)

    (src / "extra.txt").write_text("v2", encoding="utf-8")
    result = install(src, root=root, force=True)

    assert result["replaced"] is True
    backup = Path(result["backup"])
    assert backup.is_dir()
    assert (backup / "__init__.py").is_file()
    assert not (backup / "extra.txt").exists()          # 备份里是旧版本
    assert (root / "p" / "extra.txt").is_file()          # 目标里是新版本


# ---------------- #577：覆盖降级信号 ----------------


def _write_seed(pkg: Path, version: int) -> None:
    (pkg / "cq_tests.json").write_text(json.dumps({
        "schema_version": 1,
        "content_version": version,
        "cases": [],
    }, ensure_ascii=False), encoding="utf-8")


def _add_derived(pkg: Path) -> None:
    (pkg / "releases").mkdir()
    (pkg / "releases" / "manifest.json").write_text("{}", encoding="utf-8")
    (pkg / "cq_ci").mkdir()
    (pkg / "cq_ci" / "cq_test.json").write_text("{}", encoding="utf-8")


def test_force_install_reports_content_downgrade(tmp_path):
    """运行副本题库 v2 + 派生物，源包 v1：必须报降级并给出真实备份路径。"""
    src = make_pkg(tmp_path / "src", "p")
    root = tmp_path / "domains"
    install(src, root=root)
    target = root / "p"
    _write_seed(target, 2)
    _add_derived(target)
    _write_seed(src, 1)

    result = install(src, root=root, force=True)

    downgrade = result["content_downgrade"]
    assert downgrade["seed_version"] == {"target": 2, "source": 1}
    assert downgrade["dropped_dirs"] == ["releases", "cq_ci"]
    assert downgrade["backup"] == result["backup"]
    backup = Path(downgrade["backup"])
    assert backup.is_dir()
    # 备份里保留的是被覆盖的 v2 副本（成果可恢复）。
    assert json.loads((backup / "cq_tests.json").read_text(encoding="utf-8"))["content_version"] == 2
    assert (backup / "releases").is_dir()
    assert (backup / "cq_ci").is_dir()
    # 运行副本确实被源包整体替换。
    assert json.loads((target / "cq_tests.json").read_text(encoding="utf-8"))["content_version"] == 1
    assert not (target / "releases").exists()


def test_force_install_upgrade_reports_no_downgrade(tmp_path):
    """目标 v1、源 v2（且源有派生物）：正常升级不报。"""
    src = make_pkg(tmp_path / "src", "p")
    root = tmp_path / "domains"
    install(src, root=root)
    _write_seed(root / "p", 1)
    _write_seed(src, 2)
    _add_derived(src)

    result = install(src, root=root, force=True)

    assert result["content_downgrade"] is None
    assert result["replaced"] is True


def test_first_install_reports_no_downgrade(tmp_path):
    """首次安装没有「被覆盖的更新副本」，键存在且为 null。"""
    src = make_pkg(tmp_path / "examples", "p")

    result = install(src, root=tmp_path / "domains")

    assert "content_downgrade" in result
    assert result["content_downgrade"] is None


def test_force_reinstall_from_running_copy_reports_no_downgrade(tmp_path):
    """从运行副本自身重装：派生物与题库都保留，不误报降级。"""
    src = make_pkg(tmp_path / "examples", "p")
    root = tmp_path / "domains"
    install(src, root=root)
    target = root / "p"
    _write_seed(target, 2)
    _add_derived(target)

    result = install(target, root=root, force=True)

    assert result["content_downgrade"] is None
    assert (target / "releases").is_dir()
    assert (target / "cq_ci").is_dir()
    assert json.loads((target / "cq_tests.json").read_text(encoding="utf-8"))["content_version"] == 2


# ---------------- #579：备份目录唯一化 ----------------


def _freeze_installer_clock(monkeypatch):
    """把 installer 的时钟钉在同一微秒，复现「连续重装」的命名冲突。"""
    from datetime import datetime as real_datetime

    import domains.installer as installer_mod

    class FrozenDatetime:
        @classmethod
        def now(cls, tz=None):
            return real_datetime(2026, 12, 13, 9, 39, 47, 123456, tzinfo=tz)

    monkeypatch.setattr(installer_mod, "datetime", FrozenDatetime)


def test_force_install_same_microsecond_keeps_both_backups(tmp_path, monkeypatch):
    """同一微秒内连续两次 --force：不崩，两份备份都在，内容各自正确。"""
    _freeze_installer_clock(monkeypatch)
    src = make_pkg(tmp_path / "src", "p")
    root = tmp_path / "domains"
    assert install(src, root=root)["backup"] is None

    (src / "v.txt").write_text("v1", encoding="utf-8")
    first = install(src, root=root, force=True)

    _write_seed(root / "p", 2)
    _write_seed(src, 1)
    (src / "v.txt").write_text("v2", encoding="utf-8")
    second = install(src, root=root, force=True)

    b1, b2 = Path(first["backup"]), Path(second["backup"])
    assert b1.is_dir() and b2.is_dir()
    assert b1 != b2
    assert b2.name == f"{b1.name}-2"
    # 各自备份的是被覆盖前的运行副本。
    assert not (b1 / "v.txt").exists()
    assert (b2 / "v.txt").read_text(encoding="utf-8") == "v1"
    assert json.loads((b2 / "cq_tests.json").read_text(encoding="utf-8"))["content_version"] == 2
    # #577 契约：降级信号指向同一份真实备份。
    assert second["content_downgrade"]["backup"] == str(b2)
    assert Path(second["content_downgrade"]["backup"]).is_dir()


def test_explicit_backup_dir_also_gets_unique_names(tmp_path, monkeypatch):
    """显式 `backup_dir` 与默认路径共用同一套唯一化。"""
    _freeze_installer_clock(monkeypatch)
    src = make_pkg(tmp_path / "src", "p")
    root = tmp_path / "domains"
    backups = tmp_path / "my-backups"
    install(src, root=root)

    first = install(src, root=root, force=True, backup_dir=backups)
    second = install(src, root=root, force=True, backup_dir=backups)

    b1, b2 = Path(first["backup"]), Path(second["backup"])
    assert b1.parent == backups
    assert b2.parent == backups
    assert b1.is_dir() and b2.is_dir()
    assert b1 != b2


# ---------------- 校验失败：都不该落盘 ----------------


def _assert_no_residue(root: Path, name: str):
    assert not (root / name).exists(), "目标目录不应被创建"
    staging = root / ".staging"
    leftovers = list(staging.iterdir()) if staging.is_dir() else []
    assert leftovers == [], f"staging 残留：{leftovers}"


def test_missing_init_py(tmp_path):
    src = tmp_path / "not_a_pkg"
    src.mkdir()
    root = tmp_path / "domains"

    with pytest.raises(InstallError, match="__init__.py"):
        install(src, root=root)
    _assert_no_residue(root, "not_a_pkg")


def test_missing_create_adapter_ctx(tmp_path):
    src = make_pkg(tmp_path / "examples", "p", creator=False)
    root = tmp_path / "domains"

    with pytest.raises(InstallError, match="create_adapter_ctx"):
        install(src, root=root)
    assert not (root / "p").exists()


def _write_adapter_pkg(src: Path, body: str) -> None:
    (src / "__init__.py").write_text(
        "NAME = 'p'\nDESCRIPTION = '探针'\n" + body + "\n", encoding="utf-8"
    )


def test_install_rejects_adapter_missing_contract(tmp_path):
    """#551：安装成功必须能被激活——缺契约方法在安装期就失败。"""
    src = make_pkg(tmp_path / "examples", "p", creator=False)
    _write_adapter_pkg(
        src,
        "def create_adapter_ctx(ctx):\n    return object()",
    )
    with pytest.raises(InstallError, match="契约校验|缺"):
        install(src, root=tmp_path / "domains")
    assert not (tmp_path / "domains" / "p").exists()


def test_install_rejects_dangling_capability(tmp_path):
    """#551：声明了能力却没有落点，不能装进去再等激活失败。"""
    src = make_pkg(tmp_path / "examples", "p", creator=False)
    _write_adapter_pkg(
        src,
        "class _Adapter:\n"
        "    CAPABILITIES = ('diagnose',)\n\n"
        "def create_adapter_ctx(ctx):\n"
        "    return _Adapter()",
    )
    with pytest.raises(InstallError, match="无法到达|诊断|diagnose"):
        install(src, root=tmp_path / "domains")


def test_install_rejects_capability_disagreement(tmp_path):
    """#551：模块与适配器都声明能力且不一致 → 两处各说各话，拒绝安装。"""
    src = make_pkg(tmp_path / "examples", "p", creator=False)
    _write_adapter_pkg(
        src,
        "CAPABILITIES = ('explain',)\n\n"
        "class _Adapter:\n"
        "    CAPABILITIES = ('graph_export',)\n"
        "    def explain(self):\n"
        "        return {}\n"
        "    def graph_export(self):\n"
        "        return {}\n\n"
        "def create_adapter_ctx(ctx):\n"
        "    return _Adapter()",
    )
    with pytest.raises(InstallError, match="能力声明不一致"):
        install(src, root=tmp_path / "domains")


def test_install_rejects_host_import(tmp_path):
    """#552：领域包 import 宿主模块 → 装机前拒绝。"""
    src = make_pkg(tmp_path / "examples", "p", extra_init="from reasoner.engine import local")
    with pytest.raises(InstallError, match="宿主模块"):
        install(src, root=tmp_path / "domains")
    assert not (tmp_path / "domains" / "p").exists()


def test_broken_import(tmp_path):
    src = make_pkg(tmp_path / "examples", "p", extra_init="raise RuntimeError('坏包')")
    root = tmp_path / "domains"

    with pytest.raises(InstallError, match="导入失败"):
        install(src, root=root)
    assert not (root / "p").exists()


def test_onto_file_escape_rejected(tmp_path):
    src = make_pkg(tmp_path / "examples", "p", extra_init="ONTO_FILE = '../../secret.owl'")
    (tmp_path / "secret.owl").write_text("<rdf/>", encoding="utf-8")
    root = tmp_path / "domains"

    with pytest.raises(InstallError, match="越界"):
        install(src, root=root)
    assert not (root / "p").exists()


def test_onto_file_absolute_outside_rejected(tmp_path):
    src = make_pkg(tmp_path / "examples", "p", extra_init="ONTO_FILE = '/etc/passwd'")
    with pytest.raises(InstallError, match="越界"):
        install(src, root=tmp_path / "domains")


def test_onto_file_absolute_inside_ok(tmp_path):
    """真实领域包常写 __file__ 派生的绝对路径，只要在包内就应放行。"""
    src = make_pkg(
        tmp_path / "examples", "p",
        extra_init=(
            "import os as _os\n"
            "ONTO_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'a.owl')"
        ),
        files={"a.owl": "<rdf/>"},
    )
    result = install(src, root=tmp_path / "domains")
    assert result["onto_file"] == "a.owl"


def test_onto_file_missing_rejected(tmp_path):
    src = make_pkg(tmp_path / "examples", "p", extra_init="ONTO_FILE = 'nope.owl'")
    with pytest.raises(InstallError, match="不存在"):
        install(src, root=tmp_path / "domains")


def test_onto_file_inside_ok(tmp_path):
    src = make_pkg(
        tmp_path / "examples", "p",
        extra_init="ONTO_FILE = 'onto/main.owl'",
        files={"onto/main.owl": "<rdf/>"},
    )
    result = install(src, root=tmp_path / "domains")
    assert result["onto_file"] == "onto/main.owl"


def test_name_mismatch_rejected(tmp_path):
    src = make_pkg(tmp_path / "examples", "p")
    with pytest.raises(InstallError, match="NAME 不一致"):
        install(src, root=tmp_path / "domains", name="another")


def test_illegal_name_rejected(tmp_path):
    src = make_pkg(tmp_path / "examples", "p")
    with pytest.raises(Exception):
        install(src, root=tmp_path / "domains", name="../escape")


# ---------------- validate / hash ----------------


def test_validate_does_not_modify(tmp_path):
    src = make_pkg(tmp_path / "examples", "p", files={"onto.owl": "<rdf/>"})
    before = tree_hash(src)
    info = validate_package(src)
    assert info["name"] == "p"
    assert tree_hash(src) == before


def test_tree_hash_changes_with_content(tmp_path):
    a = make_pkg(tmp_path / "a", "p")
    h1 = tree_hash(a)
    (a / "new.txt").write_text("x", encoding="utf-8")
    assert tree_hash(a) != h1


def test_tree_hash_stable_across_copies(tmp_path):
    src = make_pkg(tmp_path / "examples", "p", files={"x.txt": "same"})
    root = tmp_path / "domains"
    install(src, root=root)
    assert tree_hash(src) == tree_hash(root / "p")


def test_derived_signal_dirs_are_registry_constant():
    """#581：降级信号与漂移判据共用 registry 的唯一派生物口径。"""
    from domains import installer, registry

    assert installer.PACKAGE_DERIVED_DIRS is registry.PACKAGE_DERIVED_DIRS
    assert registry.PACKAGE_DERIVED_DIRS == ("releases", "cq_ci")


def test_same_version_with_derived_on_both_sides_reports_no_downgrade(tmp_path):
    """同版本且源包也有派生物：不算降级。"""
    src = make_pkg(tmp_path / "src", "p")
    root = tmp_path / "domains"
    install(src, root=root)
    _write_seed(src, 1)
    _write_seed(root / "p", 1)
    _add_derived(src)
    _add_derived(root / "p")

    result = install(src, root=root, force=True)

    assert result["content_downgrade"] is None


def test_same_version_dropping_derived_dirs_reports_downgrade(tmp_path):
    """同版本但运行副本有派生物、源包没有：按降级报，目录集合来自共用口径。"""
    src = make_pkg(tmp_path / "src", "p")
    root = tmp_path / "domains"
    install(src, root=root)
    _write_seed(src, 1)
    _write_seed(root / "p", 1)
    _add_derived(root / "p")

    result = install(src, root=root, force=True)

    downgrade = result["content_downgrade"]
    assert downgrade["seed_version"] == {"target": 1, "source": 1}
    assert downgrade["dropped_dirs"] == ["releases", "cq_ci"]
    assert Path(downgrade["backup"]).is_dir()


# ---------------- 规则清单（#594） ----------------

_RULE_TTL = """\
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix demo: <http://example.org/demo#> .
demo:{id}_rule a sh:SPARQLRule .
"""


def _rules(files: dict | None = None, *, rules: tuple[str, ...] = ("R1",)) -> dict:
    manifest = {
        "manifest_version": 1,
        "rules": [
            {
                "id": rid,
                "title": f"规则 {rid}",
                "home": "rules",
                "ref": f"{rid}_rule.ttl",
                "produces": [],
                "depends_on": [],
                "status": "active",
            }
            for rid in rules
        ],
    }
    payload = {
        "rules/manifest.json": json.dumps(manifest, ensure_ascii=False),
        **{
            f"rules/{rid}_rule.ttl": _RULE_TTL.format(id=rid)
            for rid in rules
        },
    }
    payload.update(files or {})
    return payload


def test_install_without_rules_manifest_warns_but_succeeds(tmp_path):
    """老包没有 rules/manifest.json：照装，结果里带一条 warn。"""
    src = make_pkg(tmp_path / "src", "p")
    result = install(src, root=tmp_path / "domains")

    assert result["installed"] is True
    assert result["rules_manifest"]["present"] is False
    assert result["rules_manifest"]["ok"] is True
    assert "manifest" in result["rules_manifest"]["warning"]


def test_install_with_valid_rules_manifest(tmp_path):
    src = make_pkg(tmp_path / "src", "p", files=_rules())
    result = install(src, root=tmp_path / "domains")

    assert result["rules_manifest"]["present"] is True
    assert result["rules_manifest"]["ok"] is True
    assert result["rules_manifest"]["warning"] is None
    assert result["rules_manifest"]["counts"]["declared"] == 1


def test_install_rejects_inconsistent_rules_manifest(tmp_path):
    """清单声明了规则、文件却没有：按 missing 语义拒绝装机，不落半成品。"""
    src = make_pkg(tmp_path / "src", "p", files=_rules())
    (src / "rules" / "R1_rule.ttl").unlink()
    root = tmp_path / "domains"

    with pytest.raises(InstallError, match="规则清单"):
        install(src, root=root)

    assert not (root / "p").exists()
    assert not list((root / ".staging").glob("*"))


def test_install_rejects_broken_rules_manifest(tmp_path):
    """清单本身解析不了：拒绝安装，并报出具体错误。"""
    src = make_pkg(
        tmp_path / "src", "p",
        files={"rules/manifest.json": "{not json"},
    )

    with pytest.raises(InstallError, match="规则清单"):
        install(src, root=tmp_path / "domains")


# ---------------- G3/G4 门禁素材提示（#619） ----------------

def test_install_without_gate_assets_warns_but_succeeds(tmp_path):
    """缺 gates_smoke.json / shapes：照装成功，结果里带非阻断提示。"""
    src = make_pkg(tmp_path / "src", "p")
    root = tmp_path / "domains"
    result = install(src, root=root)

    assert result["installed"] is True
    assert (root / "p" / "__init__.py").is_file()
    assets = result["gate_assets"]
    assert assets["complete"] is False
    assert assets["g3_smoke"]["present"] is False
    assert assets["g4_shapes"]["present"] is False
    joined = "\n".join(assets["warnings"])
    assert "本包未提供 G3 断言集" in joined
    assert "本包未提供 G4 形状" in joined
    assert "相关闸门将跳过" in joined


def test_install_with_gate_assets_reports_complete(tmp_path):
    """素材齐备时 gate_assets 为 complete，且 warnings 为空。"""
    src = make_pkg(tmp_path / "src", "p", files={
        "gates_smoke.json": json.dumps({
            "expected_derived": [
                {"predicate": "related_by", "min_count": 1, "label": "逆属性"},
            ],
        }, ensure_ascii=False),
        "shapes/p.ttl": "@prefix sh: <http://www.w3.org/ns/shacl#> .\n",
    })
    result = install(src, root=tmp_path / "domains")

    assets = result["gate_assets"]
    assert assets["complete"] is True
    assert assets["g3_smoke"]["present"] is True
    assert assets["g3_smoke"]["path"] == "gates_smoke.json"
    assert assets["g4_shapes"]["present"] is True
    assert assets["g4_shapes"]["path"] == "shapes/p.ttl"
    assert assets["warnings"] == []


def test_install_with_empty_smoke_or_unlocatable_shapes_still_warns(tmp_path):
    """空断言集 / 多份 shapes 文件都定位不到 → 仍照装，只是提示。"""
    src = make_pkg(tmp_path / "src", "p", files={
        "gates_smoke.json": json.dumps({"expected_derived": []}),
        "shapes/a.ttl": "@prefix sh: <http://www.w3.org/ns/shacl#> .\n",
        "shapes/b.ttl": "@prefix sh: <http://www.w3.org/ns/shacl#> .\n",
    })
    result = install(src, root=tmp_path / "domains")

    assert result["installed"] is True
    assets = result["gate_assets"]
    assert assets["complete"] is False
    assert assets["g3_smoke"]["present"] is False
    assert assets["g4_shapes"]["present"] is False
    assert "expected_derived" in assets["g3_smoke"]["warning"]
    assert len(assets["warnings"]) == 2
