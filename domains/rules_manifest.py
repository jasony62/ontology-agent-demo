"""兼容层：规则登记核心已迁到 ``domains.rules_catalog``（#593）。

#590 首次落地时模块叫 ``rules_manifest``；#593 要求核心函数能被安装器 /
发布模块直接 import，因此改名为 ``rules_catalog`` 并提供 ``check_rules`` /
``coverage_rules`` 两个无 CLI 依赖的入口。旧导入路径继续可用，避免已发布
调用方与既有测试断掉。
"""

from domains.rules_catalog import *  # noqa: F401,F403
from domains.rules_catalog import __all__ as _catalog_all

__all__ = list(_catalog_all)
