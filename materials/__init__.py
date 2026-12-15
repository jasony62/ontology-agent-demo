"""资料管理框架模块（#622）：业务文档统一入口与双轨转换。

与 `advice/`、`cq/` 平级：领域包只能碰 SDK，宿主通过这里管理
`domains/<name>/materials/` 运行态资产。

    store.py     台账读写、幂等判重、生命周期事件与 publish 指纹
    transfer.py  扩展名 + magic bytes 嗅探与双轨转换（inline 直读 / convert 转 Markdown）
"""

from __future__ import annotations

from materials import store, transfer

__all__ = ["store", "transfer"]
