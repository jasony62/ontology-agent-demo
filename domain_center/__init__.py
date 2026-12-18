"""领域包中心：DomainProject、发布/安装闭环、双 token 鉴权与 authoring 读面。

本包是 #679–#685 的后端实现：
    - `auth`      双 token / principal / 路由权限矩阵 / agent token 存储
    - `store`     DomainProject 存储、artifact/validate/review/release/install、
                  packages 注册表、审计与 timeline、外部来源只读快照
    - `authoring` 契约、最小模板与兼容矩阵（不冒充 T1–T6 gate）
    - `router`    FastAPI 路由薄封装（逐端点调用 store，不复制安装逻辑）
"""
