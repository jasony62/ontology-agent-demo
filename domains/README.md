# 运行态领域目录

本目录存放**实际生效**的领域包，由 `ontologyctl domain install` 创建。

目录下的子目录**不入库**（`.gitignore` 中的 `domains/*/`），因为它们是可重建的
安装产物；本文件与 `__init__.py`、`registry.py`、`installer.py` 属于框架代码，正常入库。

## 常用命令

```bash
# 安装示例领域到运行态
python scripts/ontologyctl.py domain install --from ./examples/agent_task

# 覆盖已安装版本（旧版本先备份到 backups/domains/）
python scripts/ontologyctl.py domain install --from ./examples/agent_task --force

# 从任意路径安装，并指定安装名
python scripts/ontologyctl.py domain install --from ../my-domain --name finance_ops
```

首次安装且尚未配置 `domains.default` 时，`install` 会自动把新领域写为默认；
再安装第二个领域不会覆盖已有默认。`domain ensure --from <path>` 可在启动脚本中
幂等地完成这一步；多领域且无默认时它会返回可操作的错误。

## 加载根如何决定

优先级（高 → 低）：

1. CLI 参数（`--domains-root` / `--domain`）
2. 环境变量 `ONTOLOGY_DOMAINS_ROOT` / `ONTOLOGY_DOMAIN`
3. `config/domain.json`（本地部署配置，不入库）
4. `config/domain.example.json`（随仓库分发的模板）
5. 内置默认（`root=domains`，`default=null`）

`domains.default` 为 `null` 时：本目录下恰好一个已安装领域则自动选用，
零个或多个则要求显式指定。

## 安装记录与漂移

每次安装会在 `domains/.installed/<name>.json` 写入来源、时间与内容哈希（包目录
`tree_hash`：相对路径 + 内容，忽略 `__pycache__`）。`extensions/` 也在包目录里，
所以 `persist=true` 写入的增量同样会改变哈希——它确实是运行态副本的一部分。

- `GET /api/domains` 与 `GET /api/health` 会拿安装记录里的 `checksum` 与当前磁盘
  `tree_hash` 比对，给出 `drift`：`true` 表示运行态副本已被改动、`false` 表示一致、
  `null` 表示没有安装记录（老部署 / 手工拷贝的临时目录，不误报为漂移）。
- 默认只观测、**不阻断**加载。若希望漂移即拒绝启动（例如生产环境要求只跑安装过的版本），
  在 `config/domain.json` 设 `domains.require_pristine = true`；此时加载被改过的副本会
  直接失败，提示重新安装或关闭该开关。
- 同一个 `tree_hash` 也是跨进程同步判据 `epoch = <domain>:<content_hash>`：API 与 MCP
  据此判断是否跑在同一份包内容上，避免「同名不同版本」被误判为已同步。

## 诊断 / 闸门 / 骨架 / 回放（#554–#558）

```bash
# 只读诊断：安装记录 / 漂移 / 契约与能力 / MCP 同步 / 生效版本
python scripts/ontologyctl.py domain doctor <name>

# 六任务闸门：--task T1..T6（可重复）或 --all；result ∈ pass/fail/manual
python scripts/ontologyctl.py domain check --all

# 从零生成骨架（自检通过才落盘；不复制任何样例业务）
python scripts/ontologyctl.py domain scaffold <name> [--dir 父目录]

# 领域工具调用留痕回放（默认离线 FakeEngine；--online 用真实引擎）
python scripts/ontologyctl.py domain replay --from <run-id> [--compare <run-id>]
```

`doctor` / `check` / `replay` 的退出码统一：`0` 全过、`1` 有失败、`2` 有不可判定项。

留痕默认关闭，设 `ONTOLOGY_DOMAIN_TRACE=1` 后写入
`<workspaces root>/<domain>/tool_trace/<run-id>.jsonl`（`ONTOLOGY_WORKSPACES_ROOT`
兼容）；`ONTOLOGY_DOMAIN_TRACE_RUN` 可固定 run-id。留痕落在工作区，不写
`examples/` 与 `domains/`，与产物仓的单向导出职责分开。离线回放只覆盖入参校验、
处理器路由与结果形状，**未含推理结论**；要验证推理结论用 `--online`。
