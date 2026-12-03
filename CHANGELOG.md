# Changelog

本文件记录每次发布面向使用者的行为变化。版本与 `pyproject.toml` 保持一致；发布日期仅在正式发布时填写。

## [Unreleased]

### Added

- 待后续迭代记录。

## [0.1.1] - 2026-12-03

首次正式发布，PyPI 发行名为 `rapidkit-orm`；Python 导入名和 CLI 仍为 `rapidkit`。

### Added

- FastAPI 应用工厂、Settings、健康检查和请求日志。
- SQLModel 异步数据库、数据库 URL 构造、连接池与事务管理。
- Repository 字典 CRUD、嵌套条件、操作符、分页及批量新增更新。
- 数据库任务队列、Worker、重试、执行超时与租约恢复。
- JWT、本地用户、角色权限、审计字段和用户数据归属等可选功能。
- 可选模块化管理页及业务配置注册。
- 项目生成器、Alembic 迁移环境及完整中文接入示例。
- PyPI 元数据、构建检查、CI 与可信发布工作流。

### Known limitations

- 任务至少执行一次，业务处理器必须考虑重复执行。
- 数据归属不是数据库 RLS，直接查询需自行控制范围。
- PostgreSQL / MySQL 的真实服务端集成验证尚未完成。

## [0.1.0] (未发布)

曾以 `rapidkit` 作为发行名进行发布准备，但未成功上传到 PyPI；正式发行名改为 `rapidkit-orm`，首次发行版本为 `0.1.1`。
