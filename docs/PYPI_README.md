# RapidKit

RapidKit 是基于 **FastAPI + SQLModel** 的异步 Python 应用开发底座，面向需要快速启动业务项目、统一事务和数据访问方式的开发者。要求 Python **3.12+**。

## 能力

- 根据数据库类型和常用配置生成异步 URL，支持 SQLite、PostgreSQL、MySQL及连接池。
- 通用 Repository：字典 CRUD、嵌套 AND/OR 条件、操作符、分页、批量新增和更新。
- 由业务控制事务边界，Repository 只 flush，不自行提交。
- 数据库持久化任务队列，支持重试、超时和租约恢复。
- 可选 JWT、本地用户、Argon2 密码哈希、角色权限及用户数据归属。
- 可选模块化管理页，静态资源随包安装，运行时无需 Node 或 CDN。
- Alembic 迁移环境、审计模型基类、项目生成器及健康检查。

业务项目单向依赖核心包，核心包不依赖商品订单示例。认证、用户、权限、归属和管理页均默认关闭。

## 安装与创建项目

以下命令使用 Linux Bash，需预先安装 uv。命令中的包名、版本以实际发布为准。

```bash
uvx --from 'rapidkit-orm==0.1.1' rapidkit new ./my-service
cd my-service
uv add 'rapidkit-orm==0.1.1'
cp .env.example .env

# 生成并检查当前项目的初始迁移，再执行升级
uv run alembic revision --autogenerate -m initial
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

也可以在已有虚拟环境中通过 pip 安装：

```bash
python -m pip install 'rapidkit-orm==0.1.1'
```

## 可选依赖

```bash
uv add 'rapidkit-orm[auth]==0.1.1'            # 仅 JWT
uv add 'rapidkit-orm[users]==0.1.1'           # 本地用户，已包含 JWT
uv add 'rapidkit-orm[users,postgres]==0.1.1'  # PostgreSQL + 用户
uv add 'rapidkit-orm[users,mysql]==0.1.1'     # MySQL + 用户
```

安装 extra 只提供依赖，相应功能仍需通过 `RAPIDKIT_*` 配置启用。权限、归属和管理页使用 `users` extra，无需单独的 extra。

## 最小应用

```python
from rapidkit import Settings, create_app

app = create_app(Settings(db_type="sqlite", db_name="./service.db"))
```

## Repository 与事务

```python
from rapidkit import BaseModel, Database, Repository, Settings
from sqlmodel import Field

class Document(BaseModel, table=True):
    title: str = Field(max_length=120)

async def create_document(database: Database):
    async with database.transaction() as session:
        repo = Repository(Document, session)
        document = await repo.add({"title": "第一份文档"})
        return document.id

# database = Database.from_settings(Settings())
# 先通过迁移创建 Document 表，再调用 create_document；脚本退出时 dispose。
```

Repository 条件示例：

```python
filters = {
    "id": {"gte": 1},
    "or": [
        {"title": {"contains": "方案"}},
        {"title": {"op": "like", "value": "草稿%"}},
    ],
}
# items, total = await Repository(Document, session).page(filters, limit=20)
```

## 完整中文文档与可运行示例

接入指南和笔记管理示例包含在安装包中，无需额外获取源码。在已接入的项目中导出：

```bash
uv run python - <<'PY'
from importlib.resources import files
from pathlib import Path

package = files("rapidkit")
for name in ("docs/INTEGRATION.zh-CN.md", "docs/examples/notes_main.py", "README.md"):
    destination = Path("rapidkit-docs") / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(package.joinpath(name).read_bytes())
print("打开 rapidkit-docs/docs/INTEGRATION.zh-CN.md")
PY
```

## 使用边界

当前为早期版本。任务队列采用至少一次执行语义，处理器需要幂等；归属控制覆盖 Repository 路径，直接 SQL 或 Session 查询需显式控制范围。数据库迁移由应用维护，不会在启动时自动执行。SQLite 为主要实测数据库，PostgreSQL / MySQL 的真实部署链路需在目标环境验证。

## 作者与许可证

作者：songjian。许可证：MIT。

- [代码仓库](https://github.com/songjian28/rapidkit)
- [问题反馈](https://github.com/songjian28/rapidkit/issues)
- [更新记录](https://github.com/songjian28/rapidkit/blob/main/CHANGELOG.md)
