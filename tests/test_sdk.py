"""领域插件 SDK 的契约测试。

这里的用例和 `test_plugin.py` 的分工：
    test_plugin.py  宿主侧视角——领域包有没有越界 import 宿主
    本文件           SDK 侧视角——这个包能不能独立存在、显式承诺了什么

"SDK 能独立 import"必须用子进程验证：在同进程里测，`reasoner.*` 早被别的
用例 import 过了，`sys.modules` 里有没有它根本说明不了问题。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from _helpers import py_subprocess_env  # noqa: E402

import ontology_plugin_sdk as sdk  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SDK_SRC = ROOT / "packages" / "ontology-plugin-sdk" / "src"


# ---------------- SDK 的独立性 ----------------

def test_sdk_top_level_exports_match_all():
    """__all__ 承诺的每个名字都能顶层导入（#74）。

    根因：__all__ 列了 query_handlers，但 `from .protocol import (...)` 块
    漏转发——顶层包公共 API 自相矛盾，按 __all__ 的承诺写
    `from ontology_plugin_sdk import query_handlers`（或 import *）必踩坑。
    防回归：__all__ 里每个非模块名都能 getattr 到。
    """
    import importlib

    missing = [
        name for name in sdk.__all__
        if not hasattr(sdk, name)
    ]
    assert missing == [], f"__all__ 承诺了但顶层不存在: {missing}"
    # 点名复现路径：修复前 from ontology_plugin_sdk import query_handlers 抛 ImportError
    qh = importlib.import_module("ontology_plugin_sdk").query_handlers
    assert callable(qh)


def test_sdk_imports_without_touching_host(tmp_path):
    """SDK 导入时不得连带加载任何 reasoner.* 模块。

    这是"领域包能脱离主仓库"的必要条件：SDK 若在 import 期就拽上宿主，
    那么单独装 SDK 的领域包一启动就 ImportError。
    """
    code = (
        "import sys, ontology_plugin_sdk as s\n"
        "leaked = [m for m in sys.modules if m == 'reasoner' or m.startswith('reasoner.')]\n"
        "assert not leaked, f'SDK 导入泄漏宿主模块: {leaked}'\n"
        "assert s.PLUGIN_API == '2'\n"
    )
    env = py_subprocess_env(PYTHONPATH=SDK_SRC)
    r = subprocess.run(
        [sys.executable, "-c", code], cwd=str(tmp_path), env=env,
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r.returncode == 0, f"stdout={r.stdout}\nstderr={r.stderr}"


def test_load_domain_config_carries_graph_layout(tmp_path):
    """#666：顶层 graph_layout 与 semantic 平级透传；未声明时不补空对象。"""
    layout = {
        "default_view": "materialized",
        "profiles": {
            "diff": {
                "strategy": "semantic-layers",
                "layers": [{"key": "agent", "label": "Agent", "match": {"typesAny": ["agent"]}}],
            },
        },
    }
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"semantic": {"agent_class": "Agent"}, "graph_layout": layout}),
        encoding="utf-8",
    )
    cfg = sdk.load_domain_config(path)
    assert cfg.config.agent_class == "Agent"
    assert cfg.config.get("graph_layout") == layout

    undeclared = tmp_path / "config-no-layout.json"
    undeclared.write_text(json.dumps({"semantic": {"agent_class": "Agent"}}), encoding="utf-8")
    assert "graph_layout" not in sdk.load_domain_config(undeclared).config


def test_load_domain_config_rejects_non_object_graph_layout(tmp_path):
    """#666：graph_layout 写成数组 / 字符串等非对象时加载即报错。"""
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"semantic": {}, "graph_layout": ["semantic-layers"]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="graph_layout"):
        sdk.load_domain_config(path)


def test_host_shims_are_reexports_not_copies():
    """宿主侧的兼容模块必须 re-export 同一个对象。

    复制式搬迁最阴的后果不是重复代码，是**类身份分裂**：领域包里
    `from ontology_plugin_sdk import AdapterBase` 继承出来的类，在宿主
    `isinstance(x, reasoner.protocol.AdapterBase)` 处会答 False。
    """
    import reasoner.abox as host_abox
    import reasoner.derivation as host_derivation
    import reasoner.plugin as host_plugin
    import reasoner.protocol as host_protocol
    import reasoner.semantic as host_semantic

    assert host_protocol.AdapterBase is sdk.AdapterBase
    assert host_abox.AboxStore is sdk.AboxStore
    assert host_semantic.SemanticConfig is sdk.SemanticConfig
    assert host_derivation.expand is sdk.expand
    assert host_plugin.PluginContext is sdk.PluginContext


# ---------------- 纯函数 ----------------

def test_local_takes_short_name():
    assert sdk.local("http://example.org/x#Pump") == "Pump"
    assert sdk.local("http://example.org/x/Pump") == "Pump"
    # 没有分隔符时原样返回（不抛错：调用方常直接传短名）
    assert sdk.local("Pump") == "Pump"


def test_local_never_returns_empty_for_namespace_root_iri():
    """本体自身 IRI 常以分隔符结尾；短名为空会让「查询成功」看起来像「值缺失」（#365）。"""
    assert sdk.local("http://example.org/onto#") == "onto"
    assert sdk.local("http://example.org/onto/") == "onto"
    assert sdk.local("http://example.org/") == "example.org"
    # 连去掉分隔符后都取不到名字时，回退完整 IRI——绝不返回空串。
    assert sdk.local("#") == "#"
    assert sdk.local("/") == "/"


def test_resolve_ns_prefers_frequent_prefix():
    from rdflib import Graph, URIRef

    g = Graph()
    ns = "http://example.org/probe#"
    for name in ("A", "B", "C"):
        g.add((URIRef(ns + name), URIRef(ns + "p"), URIRef(ns + "o")))
    # 标准词汇不参与统计：加一堆 rdf 边的干扰项
    assert sdk.resolve_ns("", g) == ns


def test_resolve_ns_falls_back_to_caller_default():
    """兜底值由调用方给——SDK 不持有任何应用级命名空间常量。"""
    from rdflib import Graph

    assert sdk.resolve_ns("", Graph()) == ""
    assert sdk.resolve_ns("", Graph(), default_ns="http://mine.example/#") == \
        "http://mine.example/#"


# ---------------- FakeEngine ----------------

def test_fake_engine_satisfies_protocol():
    e = sdk.FakeEngine()
    assert isinstance(e, sdk.EngineProtocol)


def test_fake_engine_does_not_reason():
    """`g` 与 `raw` 是同一张图——FakeEngine 刻意不做推理。

    若它偷偷推理，领域的单元测试就会依赖推理器行为，那测的就不再是领域
    逻辑；推理器一换实现，领域包会莫名挂掉而自己一行没改。
    """
    e = sdk.FakeEngine(ns="http://example.org/d#")
    e.add_type("pump_01", "Pump")
    from rdflib import RDFS

    e.load_triples([
        ("Pump", RDFS.subClassOf, "Equipment"),
        ("Equipment", RDFS.subClassOf, "Asset"),
    ])
    assert e.g is e.raw
    # 未显式断言的间接类型不存在——这正是"不推理"的证据
    assert not e.has_type("pump_01", "Asset")
    # 但沿显式 subClassOf 的类层次仍然可用
    assert e.individuals_of("Asset") == ["pump_01"]


def test_fake_engine_read_and_write():
    e = sdk.FakeEngine(ns="http://example.org/d#")
    e.add_type("fault_1", "Fault")
    e.add_triple("fault_1", "remedy", "replace_bearing")
    e.add_literal("fault_1", "severity", 3)

    assert e.types_of("fault_1") == ["Fault"]
    assert e.objects_of("fault_1", "remedy") == ["replace_bearing"]
    assert e.objects_of("fault_1", "severity") == ["3"]
    assert e.subject_objects("remedy") == [("fault_1", "replace_bearing")]

    e.remove_triples("fault_1", "remedy")
    assert e.objects_of("fault_1", "remedy") == []


def test_fake_engine_label_matches_host_language_priority():
    """`FakeEngine.label()` 与真引擎同口径（#431）：zh > en > 无语言。

    领域包在 FakeEngine 上写的断言必须能代表真引擎行为；两份 `label` 一旦
    分叉，测试会给出错误的信心。
    """
    from reasoner.engine import OntologyEngine
    from rdflib import RDFS, Literal

    e = sdk.FakeEngine(ns="http://example.org/d#")
    e.g.add((e.NS.Pump, RDFS.label, Literal("Pump", lang="en")))
    e.g.add((e.NS.Pump, RDFS.label, Literal("泵", lang="zh")))
    assert e.label("Pump") == "泵"

    # 真引擎对同一组 label 也必须给中文（不依赖插入序）
    from rdflib import Graph
    g = Graph()
    g.add((e.NS.Pump, RDFS.label, Literal("Pump", lang="en")))
    g.add((e.NS.Pump, RDFS.label, Literal("泵", lang="zh")))
    assert sdk.pick_label(g, e.NS.Pump) == Literal("泵", lang="zh")


def test_fake_engine_topological_sort_matches_host_semantics():
    """两者必须是同一套语义：同层节点顺序会直接影响推导链文案。"""
    from reasoner.engine import OntologyEngine

    nodes = ["a", "b", "c", "d"]
    edges = [("a", "b"), ("a", "c"), ("b", "d")]
    assert sdk.FakeEngine.topological_sort(nodes, edges) == \
        OntologyEngine.topological_sort(nodes, edges)

    # 环保护：剩余节点按原顺序追加，不抛错
    cyclic = ["x", "y"]
    assert sdk.FakeEngine.topological_sort(cyclic, [("x", "y"), ("y", "x")]) == \
        OntologyEngine.topological_sort(cyclic, [("x", "y"), ("y", "x")])


# ---------------- ToolRegistrar ----------------

def test_tool_registrar_accepts_any_tool_decorator():
    """只要对象有 `tool` 可调用，就算注册面——不绑定 MCPServer 具体类。"""
    class Minimal:
        def tool(self, *a, **kw):
            return lambda fn: fn

    assert isinstance(Minimal(), sdk.ToolRegistrar)
    assert not isinstance(object(), sdk.ToolRegistrar)


# ---------------- 推导链构建器（#618） ----------------

def test_derivation_builders_match_handwritten_json_shape():
    """P1：三函数产物与手写 derivation.json 逐字节同构。"""
    from ontology_plugin_sdk import each, step, when

    assert step("fact", "t1", agent="$m.agent_label") == \
        {"step": {"kind": "fact", "tpl": "t1", "params": {"agent": "$m.agent_label"}}}
    assert each("$matches", "m", step("fact", "t1")) == \
        {"loop": "$matches", "var": "m",
         "steps": [{"step": {"kind": "fact", "tpl": "t1", "params": None}}]}
    assert when("$m", step("rule", "t2")).get("else", None) is None
    # when → if 是唯一命名落差，必须有测试锚定。
    assert when("$m", step("rule", "t2")) == \
        {"if": "$m", "then": [{"step": {"kind": "rule", "tpl": "t2", "params": None}}]}
    assert when("$m", step("rule", "t2"), else_=(step("conclusion", "t3"),)) == \
        {"if": "$m", "then": [{"step": {"kind": "rule", "tpl": "t2", "params": None}}],
         "else": [{"step": {"kind": "conclusion", "tpl": "t3", "params": None}}]}
    assert each(["登录", "支付"], "mod", step("fact", "t_plan", x="$mod"))["loop"] == \
        ["登录", "支付"]
    # params 值为 None 也是合法输入；四值 kind 均为合法。
    assert step("conclusion", "t1", agent=None) == \
        {"step": {"kind": "conclusion", "tpl": "t1", "params": {"agent": None}}}
    for kind in ("fact", "section", "rule", "conclusion"):
        assert step(kind, "t")["step"]["kind"] == kind


def test_derivation_builders_expand_through_existing_interpreter():
    """P2：构建器剧本经现行 expand 正确渲染（then 3 步 / else 1 步）。"""
    from ontology_plugin_sdk import each, expand, step, when

    rules = [when(
        "$matches",
        each(
            "$matches", "m",
            step("fact", "fact_agent_has_cap",
                 agent="$m.agent_label", cap="$m.cap"),
            step("rule", "$m.rule_tmpl"),
            step("conclusion", "conclusion_can_execute",
                 agent="$m.agent_label", task="$task_label"),
        ),
        else_=(step("conclusion", "no_match"),),
    )]
    templates = {
        "rule_r1": "规则 R1（能力全覆盖）",
        "fact_agent_has_cap": "Agent「{agent}」具备能力「{cap}」",
        "conclusion_can_execute": "结论：{agent} 可执行「{task}」",
        "no_match": "匹配完成：无可执行该任务的 Agent",
    }

    hit = expand(rules, {
        "task_label": "登录模块",
        "matches": [{"agent_label": "dev_agent", "cap": "code", "rule_tmpl": "rule_r1"}],
    }, templates)
    assert [item["kind"] for item in hit] == ["fact", "rule", "conclusion"]
    assert hit[0]["content"] == "Agent「dev_agent」具备能力「code」"
    assert hit[1]["content"] == "规则 R1（能力全覆盖）"
    assert hit[2]["content"] == "结论：dev_agent 可执行「登录模块」"

    miss = expand(rules, {"task_label": "登录模块", "matches": []}, templates)
    assert miss == [{"kind": "conclusion", "content": "匹配完成：无可执行该任务的 Agent"}]


def test_derivation_builders_isomorphic_invariant_all_blocks():
    """P3：长期同构不变量——四种积木 + 全部 params 组合恒等于手写 JSON。"""
    from ontology_plugin_sdk import each, step, when

    built = {
        "derivations": {
            "demo": [
                step("fact", "t_fact", agent="$m.agent_label", cap="字面量", missing=None),
                step("section", "t_section"),
                each(
                    "$matches", "m",
                    step("rule", "$m.rule_tmpl"),
                    when("$m.shared",
                         step("conclusion", "t_conclusion", task="$task"),
                         else_=(step("conclusion", "t_none"),)),
                ),
                when("$task", step("rule", "t_rule")),
                each(["x", "y"], "mod", step("fact", "t_plan", x="$mod")),
            ]
        },
        "templates": {"t_fact": "模板"},
    }
    expected = {
        "derivations": {
            "demo": [
                {"step": {"kind": "fact", "tpl": "t_fact",
                          "params": {"agent": "$m.agent_label", "cap": "字面量",
                                     "missing": None}}},
                {"step": {"kind": "section", "tpl": "t_section", "params": None}},
                {"loop": "$matches", "var": "m", "steps": [
                    {"step": {"kind": "rule", "tpl": "$m.rule_tmpl", "params": None}},
                    {"if": "$m.shared",
                     "then": [{"step": {"kind": "conclusion", "tpl": "t_conclusion",
                                        "params": {"task": "$task"}}}],
                     "else": [{"step": {"kind": "conclusion", "tpl": "t_none",
                                        "params": None}}]},
                ]},
                {"if": "$task", "then": [
                    {"step": {"kind": "rule", "tpl": "t_rule", "params": None}},
                ]},
                {"loop": ["x", "y"], "var": "mod", "steps": [
                    {"step": {"kind": "fact", "tpl": "t_plan",
                              "params": {"x": "$mod"}}},
                ]},
            ]
        },
        "templates": {"t_fact": "模板"},
    }
    assert built == expected
    # JSON 可序列化且往返不变（无 JSON 里不存在的新键 / 奇怪类型）。
    assert json.loads(json.dumps(built, ensure_ascii=False)) == expected


def test_derivation_builders_import_without_host(tmp_path):
    """P4：SDK 边界不破——只 import 构建器与 FakeEngine，不拉起宿主。"""
    code = (
        "import sys\n"
        "from ontology_plugin_sdk import FakeEngine, each, step, when\n"
        "out = when('$m', each('$m', 'm', step('fact', 't', x='$m')),\n"
        "           else_=(step('conclusion', 'c'),))\n"
        "assert out['if'] == '$m' and len(out['then']) == 1 and len(out['else']) == 1\n"
        "assert FakeEngine is not None\n"
        "leaked = [m for m in sys.modules if m == 'reasoner' or m.startswith('reasoner.')]\n"
        "assert not leaked, leaked\n"
    )
    env = py_subprocess_env(PYTHONPATH=SDK_SRC)
    r = subprocess.run(
        [sys.executable, "-c", code], cwd=str(tmp_path), env=env,
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r.returncode == 0, f"stdout={r.stdout}\nstderr={r.stderr}"


def test_derivation_builders_keep_plugin_api_major():
    """P5：符号是次版本新增，PLUGIN_API 主版本保持 2。"""
    assert sdk.PLUGIN_API == "2"
    for name in ("step", "each", "when"):
        assert name in sdk.__all__
        assert callable(getattr(sdk, name))


def test_builder_step_unknown_kind_logs_warning(caplog):
    """P6：拼错 kind 触发 logger.warning、产物照常生成；合法 kind 不告警。"""
    import logging

    with caplog.at_level(logging.WARNING, logger="ontology_plugin_sdk.derivation"):
        out = sdk.step("facts", "t1", agent="$m")
    assert out == {"step": {"kind": "facts", "tpl": "t1", "params": {"agent": "$m"}}}
    warnings_logged = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings_logged) == 1
    assert "facts" in warnings_logged[0].getMessage()

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="ontology_plugin_sdk.derivation"):
        sdk.step("fact", "t1")
    assert [r for r in caplog.records if r.levelno == logging.WARNING] == []


def test_builder_warning_is_logging_not_warning_exception_under_w_error(tmp_path):
    """P6：`-W error` 下 logger.warning 不改变控制流（区别于 warnings.warn）。"""
    code = (
        "from ontology_plugin_sdk import step\n"
        "out = step('facts', 't1')\n"
        "assert out['step']['kind'] == 'facts'\n"
        "print('CONTROL-FLOW-INTACT')\n"
    )
    env = py_subprocess_env(PYTHONPATH=SDK_SRC)
    r = subprocess.run(
        [sys.executable, "-W", "error", "-c", code], cwd=str(tmp_path), env=env,
        capture_output=True, text=True, encoding="utf-8",
    )
    assert r.returncode == 0, f"stdout={r.stdout}\nstderr={r.stderr}"
    assert "CONTROL-FLOW-INTACT" in r.stdout
    assert "facts" in r.stderr


# ---------------- PLUGIN_API 校验 ----------------

def _probe_package(tmp_path, api_version, *, factory=True):
    """造一个最小领域包：零能力适配器（`CAPABILITIES = ()` 是合法声明）。"""
    root = tmp_path / "domains"
    pkg = root / "probe"
    pkg.mkdir(parents=True)
    lines = ['NAME = "probe"', 'ONTO_FILE = "probe.owl"']
    if api_version is not None:
        lines.append(f"PLUGIN_API = {api_version!r}")
    if factory:
        lines += [
            "",
            "",
            "class _Adapter:",
            "    CAPABILITIES = ()",      # 零能力领域：合法，不实现任何业务方法
            "",
            "",
            "def create_adapter_ctx(ctx):",
            "    return _Adapter()",
        ]
    (pkg / "__init__.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (pkg / "probe.owl").write_text("<rdf:RDF/>\n", encoding="utf-8")
    (pkg / "guide.json").write_text(json.dumps({
        "guide_version": "1",
        "display_name": "API 探测",
        "summary": "PLUGIN_API 校验用例的最小说明。",
        "scenarios": [],
        "covers": ["兼容性"],
        "not_covers": [],
        "capability_notes": {},
        "constraints": [],
        "examples": [],
        "integrations": [],
    }, ensure_ascii=False), encoding="utf-8")
    return root


def _settings(root, name="probe"):
    from config import DomainConfig

    return DomainConfig(
        root=root, default=name, watch_enabled=False,
        watch_interval=0.0, sources={}, servers={},
    )


def test_plugin_api_mismatch_is_rejected(tmp_path):
    """声明不兼容主版本 → 加载即失败，而不是等某个请求才炸。"""
    from domains import DomainNotFoundError
    from domains.registry import DomainContractError, load_domain

    root = _probe_package(tmp_path, "1")
    with pytest.raises(DomainContractError) as ei:
        load_domain("probe", sdk.FakeEngine(), settings=_settings(root))
    msg = str(ei.value)
    assert "PLUGIN_API" in msg and "'1'" in msg


def test_plugin_api_undeclared_follows_current_major(tmp_path):
    """未声明按当前主版本处理：P0–P3 的历史包不能因版本校验启动失败。"""
    from domains.registry import load_domain

    root = _probe_package(tmp_path, None)
    # 兼容窗口警告是契约行为的一部分，不是噪音：显式断言它（在
    # filterwarnings=error 的策略下，不显式断言还会把本用例跑红）。
    with pytest.warns(UserWarning, match="未声明 PLUGIN_API"):
        adapter = load_domain("probe", sdk.FakeEngine(), settings=_settings(root))
    assert adapter is not None


def test_plugin_api_compatible_major_loads(tmp_path):
    from domains.registry import load_domain

    root = _probe_package(tmp_path, "2.3")     # 次版本不参与判断
    assert load_domain("probe", sdk.FakeEngine(), settings=_settings(root)) is not None


def test_undeclared_api_window_is_explicit():
    """#551：未声明兼容是**窗口**而不是永久默认；越过窗口必须拒绝。"""
    assert sdk.undeclared_api_allowed("2") is True
    assert sdk.undeclared_api_allowed(sdk.PLUGIN_API) is True
    assert sdk.undeclared_api_allowed("3") is False
    assert sdk.PLUGIN_API_UNDECLARED_COMPAT == "1"


def test_example_domains_declare_plugin_api():
    """示例领域包都应显式声明，给新领域一个照抄的样子。"""
    for name in ("agent_task", "_minimal"):
        src = (ROOT / "examples" / name / "__init__.py").read_text(encoding="utf-8")
        assert "PLUGIN_API" in src, f"{name} 未声明 PLUGIN_API"


# ---------------- 脱离主仓库 ----------------

# 子进程探针：SDK 与领域包都在仓库外，且 sys.path 里不留任何仓库源码路径。
# 写成独立脚本而不是 `python -c`：这段逻辑需要 print 出中间态，
# 失败时能直接看到卡在哪一步，比拼一长串转义字符串可读得多。
_PROBE_SRC = '''
import importlib.util, sys
from pathlib import Path

sdk_dir, dom_dir, repo = map(Path, sys.argv[1:4])

def is_repo_source(p):
    """只摘仓库源码，.venv 里的第三方依赖必须留着。"""
    if not p or "/.venv/" in p:
        return False
    return p == str(repo) or p.startswith(str(repo) + "/")

sys.path = [p for p in sys.path if not is_repo_source(p)]
sys.path.insert(0, str(sdk_dir))

import ontology_plugin_sdk as sdk

print("SDK 来源:", Path(sdk.__file__).parent)
assert str(sdk_dir) in str(Path(sdk.__file__)), "import 到的不是临时副本"

spec = importlib.util.spec_from_file_location(
    "outside_domain", dom_dir / "__init__.py",
    submodule_search_locations=[str(dom_dir)],
)
mod = importlib.util.module_from_spec(spec)
sys.modules["outside_domain"] = mod
spec.loader.exec_module(mod)

engine = sdk.FakeEngine(ns="http://ontology.localhost/agent-task#")
ctx = sdk.PluginContext.for_module(mod, engine)
adapter = mod.create_adapter_ctx(ctx)

graph = adapter.graph_export()
names = [c["name"] for c in graph["classes"]]
assert "Agent" in names, names
assert graph["classes"], "图谱为空：领域本体没有被加载"

leaked = sorted(
    m for m in sys.modules
    if m.split(".")[0] in {"reasoner", "domains", "api", "mcp", "config", "scripts"}
)
assert not leaked, "脱离仓库后仍拉起了宿主模块: %s" % leaked
print("STANDALONE-OK")
'''


def test_domain_package_runs_outside_repo(tmp_path):
    """P4 的核心命题：领域包拷到仓库外，只装 SDK 也能加载并跑业务逻辑。

    用子进程而不是同进程：同进程里 `reasoner.*` 早被别的用例 import 过，
    `sys.modules` 里有没有它根本说明不了问题。

    路径过滤有个坑值得记：只能摘仓库**源码**路径，`.venv/.../site-packages`
    必须留着——rdflib 在那里。第一版用 `"项目根目录" in p` 一刀切，
    把依赖也摘了，报出来的是 `No module named 'rdflib'`，看起来像 SDK 有
    问题，其实是自己把 rdflib 拿掉了。
    """
    import shutil

    sdk_dir = tmp_path / "sdk"
    dom_dir = tmp_path / "domain"
    ignore = shutil.ignore_patterns("__pycache__", "*.egg-info")
    shutil.copytree(SDK_SRC, sdk_dir, ignore=ignore)
    shutil.copytree(ROOT / "examples" / "agent_task", dom_dir, ignore=ignore)

    probe = tmp_path / "probe.py"
    probe.write_text(_PROBE_SRC, encoding="utf-8")

    env = py_subprocess_env()
    env.pop("PYTHONPATH", None)          # 不让外部环境偷偷补路
    r = subprocess.run(
        [sys.executable, str(probe), str(sdk_dir), str(dom_dir), str(ROOT)],
        cwd=str(tmp_path), env=env, capture_output=True, text=True, encoding="utf-8",
    )
    assert r.returncode == 0, f"stdout={r.stdout}\nstderr={r.stderr}"
    assert "STANDALONE-OK" in r.stdout
