"""skills/ 目录防漂移校验（方案 018）：frontmatter / 死链 / 子命令级命令比对 / 行数上限。

技能内容引用的 make 目标与 CLI 子命令以源码为唯一事实源，此处静态比对，
抓「脚本还在但命令改名了」这类存在性断言抓不到的漂移。零执行开销、确定性。
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = ROOT / "skills"
SKILL_FILES = sorted(SKILLS_DIR.glob("*/SKILL.md"))
ENTRY = SKILLS_DIR / "README.md"


def _frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    fields = {}
    for line in text[4:end].splitlines():
        m = re.match(r"^(name|description):\s*(.+)$", line.strip())
        if m:
            fields[m.group(1)] = m.group(2).strip()
    return fields


def _extract_commands(text: str) -> list[tuple[str, str]]:
    """从 ```bash 围栏里抽取 (工具, 令牌) 对：make 目标 / ontologyctl·query.py 子命令。"""
    pairs = []
    for block in re.findall(r"```bash\n(.*?)```", text, re.S):
        for line in block.splitlines():
            line = line.strip()
            if line.startswith("#"):
                continue
            m = re.search(
                r"(?:^|/|\s)(ontologyctl\.py)\s+([a-z][a-z-]*)(?:\s+([a-z][a-z-]*))?", line
            )
            if m:
                pairs.append((m.group(1), m.group(2)))
                if m.group(2) == "domain" and m.group(3):  # domain 叶子动作
                    pairs.append((m.group(1), m.group(3)))
                continue
            m = re.search(r"(?:^|\s)query\.py\s+([a-z][a-z-]*)", line)
            if m:
                pairs.append(("query.py", m.group(1)))
                continue
            m = re.search(r"(?:^|\s)make\s+([a-z][a-z-]*)", line)
            if m:
                pairs.append(("make", m.group(1)))
    return pairs


def _known_commands() -> dict[str, set]:
    known: dict[str, set] = {"make": set(), "ontologyctl.py": set(), "query.py": set()}
    mk = (ROOT / "Makefile").read_text(encoding="utf-8")
    for m in re.finditer(r"^([a-zA-Z][a-zA-Z_-]*):(?!=)", mk, re.M):
        known["make"].add(m.group(1))
    for script in ("scripts/ontologyctl.py", "scripts/query.py"):
        src = (ROOT / script).read_text(encoding="utf-8")
        subs = set(re.findall(r'add_parser\(\s*"([a-z][a-z-]+)"', src))
        subs.update(re.findall(r'"([a-z][a-z-]+)":\s*\(cmd_', src))  # ontologyctl SUBCOMMANDS
        subs.update(
            w
            for m in re.finditer(r"for name in \(([^)]*)\)", src)  # query.py 元组注册
            for w in re.findall(r'"([a-z][a-z-]+)"', m.group(1))
        )
        known[Path(script).name] = subs
    return known


def test_frontmatter_and_size_limits():
    assert SKILL_FILES, "skills/*/SKILL.md 一个都没有"
    for path in SKILL_FILES:
        text = path.read_text(encoding="utf-8")
        fm = _frontmatter(text)
        assert fm.get("name") == path.parent.name, f"{path}: name 必须等于目录名"
        assert len(fm.get("description", "")) >= 20, f"{path}: description 不能为空或过短"
        assert len(text.splitlines()) <= 300, f"{path}: 超过 300 行上限（防膨胀）"
    assert ENTRY.exists(), "skills/README.md 入口缺失"
    assert len(ENTRY.read_text(encoding="utf-8").splitlines()) <= 150, "入口索引超过 150 行上限"


def test_relative_links_resolve():
    targets = SKILL_FILES + [ENTRY]
    assert targets
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"\]\((?!https?://|#|mailto:)([^)#\s]+)", text):
            rel = m.group(1)
            candidates = [ROOT / rel, path.parent / rel]
            assert any(c.exists() for c in candidates), f"{path}: 死链 {rel}"


def test_inline_commands_exist():
    known = _known_commands()
    assert known["make"], "Makefile 目标解析失败（测试自身问题）"
    checked = 0
    for path in SKILL_FILES + [ENTRY]:
        for tool, token in _extract_commands(path.read_text(encoding="utf-8")):
            assert token in known[tool], (
                f"{path}: 命令漂移 —— {tool} {token} 不在源码注册表中"
            )
            checked += 1
    assert checked >= 10, f"命令抽取量异常（{checked} < 10），测试覆盖不足"


# ---------------------------------------------------------------- 语义漂移（#556）
#
# 命令存在性断言抓不到「能力已经具备、文档还按旧边界教」。这里把技能里的
# 能力边界标记与**从路由代码导出**的 manifest 比对，并禁止已被证伪的旧表述。

CAPABILITY_MARKER = re.compile(r"<!--\s*capability:\s*(.*?)\s*-->")

# 失效口径：代码已支持热切换，任何「不热切换 / 需重启 MCP」的说法都会误导
# 智能体做多余的重启。断言按行报位置，避免只给一句"文档过期"。
STALE_CLAIMS = (
    "不热切换",
    "需重启 MCP",
    "重启 MCP Server",
)

CORRECT_WORDING = (
    "MCP 支持 /control/switch-domain（不中断换域）与 /control/reload-domain"
    "（同包重载）；API 的 L2/L3 会自动通知 MCP 跟随。"
)


def _load_manifest():
    import importlib.util

    path = ROOT / "scripts" / "capability_manifest.py"
    spec = importlib.util.spec_from_file_location("capability_manifest_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build_manifest()


def _skill_texts() -> list[tuple[Path, str]]:
    files = sorted(SKILLS_DIR.rglob("*.md"))
    assert files, "skills/ 下没有任何 Markdown"
    return [(path, path.read_text(encoding="utf-8")) for path in files]


def _line_of(text: str, needle: str) -> int:
    for lineno, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return lineno
    return 1


def _parse_markers(text: str) -> dict[str, str]:
    facts = {}
    for raw in CAPABILITY_MARKER.findall(text):
        for pair in raw.split(","):
            pair = pair.strip()
            if not pair:
                continue
            key, _, value = pair.partition("=")
            facts[key.strip()] = value.strip()
    return facts


def test_capability_markers_match_manifest():
    manifest = _load_manifest()
    code_facts = manifest["facts"]
    assert code_facts, "capability manifest 为空（解析路由源码失败）"
    assert code_facts["mcp.control.switch_domain"] == "yes", (
        "manifest 未发现 /control/switch-domain；检查 mcp/mcp_server.py 的控制路由"
    )

    checked = 0
    for path, text in _skill_texts():
        for key, claimed in _parse_markers(text).items():
            assert key in code_facts, (
                f"{path}: 未知能力标记 {key}（可选：{', '.join(sorted(code_facts))}）"
            )
            actual = code_facts[key]
            assert claimed == actual, (
                f"{path}:{_line_of(text, key)}: 能力边界漂移 —— 文档声称 {key}={claimed}，"
                f"代码事实是 {actual}（来源：{manifest['sources'].get(key, '路由源码')}）。"
                f"正确口径：{CORRECT_WORDING}"
            )
            checked += 1
    assert checked >= 2, f"能力标记过少（{checked} < 2），无法防语义漂移"


def test_no_stale_mcp_hot_switch_claims():
    problems = []
    for path, text in _skill_texts():
        for phrase in STALE_CLAIMS:
            if phrase in text:
                problems.append(
                    f"{path}:{_line_of(text, phrase)}: 过期表述「{phrase}」"
                )
    assert not problems, (
        "技能仍在教已失效的 MCP 边界：\n  " + "\n  ".join(problems)
        + f"\n正确口径：{CORRECT_WORDING}"
    )
