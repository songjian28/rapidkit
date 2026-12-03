# RapidKit 接入与使用指南

适用于 RapidKit **0.1.1**，根据当前实现编写，按 **PyPI 发布后的安装方式**说明。命令以 **Linux Bash** 和 `uv` 为例，要求 Python **3.12+**；HTTP 调用示例另外使用 `curl` 和 `jq`。本文以发行名 `rapidkit-orm`、版本 `0.1.1` 为例，请按实际发布名称和版本替换；使用前请确认该版本已在 PyPI 发布。Python 导入名和 CLI 仍为 `rapidkit`。使用者无需下载源码仓库或手动获取 wheel。源码和问题反馈见 [GitHub 仓库](https://github.com/songjian28/rapidkit)。

配套文件：[完整笔记示例](examples/notes_main.py)。它包含模型、输入输出 Schema、CRUD、事务内任务投递、异步摘要处理和可选管理页配置，可复制到新项目后运行。

## 目录

1. [架构与接入方式](#1-架构与接入方式)
2. [安装与初始化](#2-安装与初始化)
3. [完整示例接入流程](#3-完整示例接入流程)
4. [配置、数据库与连接池](#4-配置数据库与连接池)
5. [模型、审计字段与迁移](#5-模型审计字段与迁移)
6. [Session 与事务管理](#6-session-与事务管理)
7. [Repository 增删改查与批量操作](#7-repository-增删改查与批量操作)
8. [嵌套条件字典与操作符](#8-嵌套条件字典与操作符)
9. [持久化异步任务](#9-持久化异步任务)
10. [可选 JWT 与本地用户](#10-可选-jwt-与本地用户)
11. [可选访问权限](#11-可选访问权限)
12. [可选数据归属控制](#12-可选数据归属控制)
13. [可选模块化管理页](#13-可选模块化管理页)
14. [错误、健康检查与运行部署](#14-错误健康检查与运行部署)
15. [现有项目接入与验证](#15-现有项目接入与验证)
16. [常见问题](#16-常见问题)
17. [安装包内文档与代码索引](#17-安装包内文档与代码索引)

## 1. 架构与接入方式

RapidKit 在 FastAPI、SQLModel、SQLAlchemy 之上提供可复用能力。业务依赖核心包，核心包不导入示例应用：

```text
你的业务项目 / 仓库中的 app 示例
  ├─ 业务模型、Schema、Service、路由
  ├─ 任务处理器、管理页注册配置
  └─ 业务迁移
            ↓ 依赖
        rapidkit
  ├─ Settings / Database / Repository
  ├─ 应用工厂、事务与任务队列
  └─ 可选认证、用户、权限、数据归属、管理页
            ↓
  FastAPI / SQLModel / SQLAlchemy
```

- `src/rapidkit/` 是分发的核心包；`app/` 是商品订单示例，不进入 wheel。
- 新项目不需要复制商品、订单或回执代码，可以使用自己的 Python 包名。
- `rapidkit new` 生成的 `app` 名称及 Worker 默认的 `app.tasks:registry` 是约定；包名改变后同步修改启动、迁移和任务注册路径。
- 管理页面按配置调用你的 API；注册页面不会自动生成业务 API。

可选能力默认全部关闭，依赖关系如下：

| 能力 | 开关 | 依赖条件 |
|---|---|---|
| JWT 认证 | `auth_enabled` | 安装 `rapidkit[auth]`，配置签名密钥 |
| 本地用户与密码登录 | `users_enabled` | JWT 已开启，安装 `rapidkit[users]`，迁移用户表 |
| 角色访问权限 | `permissions_enabled` | 本地用户已开启 |
| 用户数据归属 | `ownership_enabled` | 本地用户已开启，业务采用 `OwnedModel` 和受控 Session |
| 浏览器管理页 | `admin_enabled` | 本地用户已开启；业务 RBAC 可单独选择是否开启 |

单独使用数据库、事务、Repository 或任务队列，不要求开启以上能力。

## 2. 安装与初始化

### 2.1 从 PyPI 创建项目

已安装 `uv` 后，在你的工作目录执行。`uvx` 会在隔离的工具环境中从 PyPI 获取指定版本的生成器：

```bash
uvx --from 'rapidkit-orm==0.1.1' rapidkit new ./my-service
cd ./my-service
uv add 'rapidkit-orm[users]==0.1.1'
cp .env.example .env
```

完整示例使用本地用户功能，因此安装 `users` extra，它已包含 JWT 与密码哈希依赖。`uv add` 会把版本和 extras 写入项目依赖，创建或更新 `uv.lock`，并同步虚拟环境。后续统一使用 `uv run ...`，无需激活虚拟环境，也无需 `--no-project`。

只需要基础数据库、Repository 和任务能力时，使用 `uv add 'rapidkit-orm==0.1.1'`。只生成最小应用后，也可以直接 `uv sync`，此时使用生成器的基础依赖范围 `rapidkit-orm>=0.1,<0.2`。

完整示例项目的依赖配置形如：

```toml
[project]
name = "my-service"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["rapidkit-orm[users]==0.1.1"]
```

PyPI 接入不需要 `tool.uv.sources` 的本地路径配置。如果项目由源码开发环境生成，先移除其中 RapidKit 的本地 editable 来源，再执行 `uv add` 或 `uv sync`，避免继续依赖开发者的源码目录。

### 2.2 按需安装可选依赖

以下按用途选择一条命令；extras 只安装依赖，功能仍需通过 `.env` 开关启用：

```bash
# 仅 JWT
uv add 'rapidkit-orm[auth]==0.1.1'

# 本地用户、密码登录；也支持权限、归属和管理页功能
uv add 'rapidkit-orm[users]==0.1.1'

# PostgreSQL + 本地用户
uv add 'rapidkit-orm[users,postgres]==0.1.1'

# MySQL + 本地用户
uv add 'rapidkit-orm[users,mysql]==0.1.1'
```

没有独立的 `admin`、`permissions` 或 `ownership` extra；这些功能使用 `users` extra 和对应配置开关。SQLite 异步驱动已包含在基础依赖中。

不使用 uv 的项目可以采用标准 pip，在自己的虚拟环境中安装：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install 'rapidkit-orm[users]==0.1.1'
```

这种方式下，后文的 `uv run alembic`、`uv run uvicorn`、`uv run rapidkit`、`uv run python` 分别替换为激活环境中的 `alembic`、`uvicorn`、`rapidkit`、`python`。pip 安装不会替你维护项目依赖和锁文件，需按团队约定记录版本。

### 2.3 生成的目录

```text
my-service/
  app/
    __init__.py
    main.py          应用入口
    models.py        业务表定义入口
    tasks.py         任务注册入口
  migrations/
    env.py           导入业务模型并调用 rapidkit.migrations.run
    versions/        当前项目自己的迁移版本
    script.py.mako
  alembic.ini
  .env.example
  pyproject.toml
  README.md
```

生成器只接受新目录或空目录。不要把当前仓库的 `migrations/versions` 原样复制到新业务项目；其中包含商品和订单示例表。

### 2.4 版本固定、复现与升级

建议将 `pyproject.toml` 和 `uv.lock` 一起提交到业务项目。其他开发者或部署环境使用：

```bash
uv sync --locked
```

本文用 `==0.1.1` 固定接入版本。后续升级时，把依赖中的版本改为目标发布版本并保留所需 extras，例如通过 `uv add 'rapidkit-orm[users]==目标版本'` 更新；其中“目标版本”需替换为实际版本号。然后检查兼容性、生成并审查必要迁移、运行项目测试，再部署。

如果业务项目选择 `rapidkit-orm[users]>=0.1,<0.2` 这样的范围依赖，可通过 `uv lock --upgrade-package rapidkit-orm` 在范围内更新锁文件，再执行 `uv sync --locked`。仅运行 `uv sync` 不意味着主动升级已锁定的包。生成器工具版本与业务运行版本分别管理，建议使用同一发布版本。

## 3. 完整示例接入流程

下面的顺序可跑通“创建笔记 → 事务提交 → Worker 生成摘要 → 管理页查看”。

### 3.1 放入示例代码

安装 `rapidkit[users]` 后，在新项目目录直接从安装包导出示例，无需克隆仓库：

```bash
uv run python - <<'PY'
from importlib.resources import files
from pathlib import Path

destination = Path('app/main.py')
destination.write_bytes(files('rapidkit').joinpath('docs/examples/notes_main.py').read_bytes())
print(f'示例已写入 {destination}')
PY
```

此命令会替换生成器创建的默认 `app/main.py`；仅在新项目中执行。`.env` 已在第 2.1 节复制，继续编辑即可，不要覆盖已有真实配置。

完整示例为方便复制，将模型、路由、任务注册和管理页配置放在同一个文件。正式业务可拆成 `models.py`、`schemas.py`、`services.py`、`routes.py`、`tasks.py`、`admin.py`；调用方式不变。

### 3.2 配置环境

先生成随机密钥：

```bash
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

将生成结果填写到 `.env`，不要使用示意字符串作为真实密钥：

```dotenv
RAPIDKIT_APP_NAME=笔记工作空间
RAPIDKIT_DB_TYPE=sqlite
RAPIDKIT_DB_NAME=./notes.db
RAPIDKIT_AUTH_ENABLED=true
RAPIDKIT_AUTH_SECRET_KEY='填写刚生成的随机密钥'
RAPIDKIT_USERS_ENABLED=true
RAPIDKIT_PERMISSIONS_ENABLED=true
RAPIDKIT_OWNERSHIP_ENABLED=true
RAPIDKIT_ADMIN_ENABLED=true
```

### 3.3 创建数据库表

本示例的 `Note` 定义在 `app/main.py`，因此把生成的 `migrations/env.py` 改为：

```python
from app.main import Note  # 注册笔记表元数据
from rapidkit.migrations import run

run()
```

然后执行：

```bash
uv run alembic revision --autogenerate -m initial_notes
# 检查生成的 versions/*.py 后执行
uv run alembic upgrade head
uv run rapidkit create-admin --username admin
```

创建管理员时会隐藏输入并要求确认密码，长度为 12–128 个字符。没有默认管理员或默认密码。迁移会纳入通用任务表以及用户、角色和关联表；关闭功能开关不会自动删除这些表。

### 3.4 启动 API 与 Worker

第一个终端：

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

第二个终端，在同一个项目目录、使用同一个 `.env`：

```bash
# 此示例将 registry 放在 main.py，因此必须覆盖默认 registry 路径
uv run rapidkit worker --registry app.main:registry
```

访问：

- 管理页：`http://127.0.0.1:8000/admin`
- API 文档：`http://127.0.0.1:8000/docs`
- 就绪检查：`http://127.0.0.1:8000/health/ready`

使用刚创建的管理员登录，进入“笔记管理”，新建一条笔记。Worker 运行后，刷新列表或点击“查看摘要”。未启动 Worker 时，笔记可以创建，摘要会一直等待生成。

### 3.5 用 HTTP 验证

在 Bash 中交互读取密码，使用 `jq` 正确编码 JSON，使用 `curl` 调用 API。确保已安装 `curl` 和 `jq`，并使用 UTF-8 终端：

```bash
read -r -s -p '管理员密码: ' preview_password
printf '\n'
login_response=$(
  printf '%s' "$preview_password" \
    | jq -Rs '{username: "admin", password: .}' \
    | curl --fail-with-body --silent --show-error \
        http://127.0.0.1:8000/auth/login \
        -H 'Content-Type: application/json' --data-binary @-
)
unset preview_password
access_token=$(printf '%s' "$login_response" | jq -er '.access_token')

note=$(
  curl --fail-with-body --silent --show-error http://127.0.0.1:8000/notes \
    -H "Authorization: Bearer $access_token" \
    -H 'Content-Type: application/json; charset=utf-8' \
    --data-binary '{"title":"第一条笔记","body":"验证事务、后台任务和管理页面。"}'
)
note_id=$(printf '%s' "$note" | jq -er '.id')
printf '%s\n' "$note" | jq .

curl --fail-with-body --silent --show-error http://127.0.0.1:8000/notes \
  -H "Authorization: Bearer $access_token" | jq .
# Worker 处理后执行；摘要尚未生成时为 404
curl --fail-with-body --silent --show-error \
  "http://127.0.0.1:8000/notes/$note_id/summary" \
  -H "Authorization: Bearer $access_token" | jq .
```

摘要示例只是截取当前正文前 160 个字符，便于在无外部服务的情况下验证任务链路。

## 4. 配置、数据库与连接池

### 4.1 Settings 的读取方式

```python
from rapidkit import Settings, create_app

settings = Settings()  # 默认读取当前工作目录 .env 和 RAPIDKIT_* 环境变量
app = create_app(settings)

# 测试或脚本中可明确跳过 .env：
isolated = Settings(_env_file=None, db_name=":memory:")
```

直接传入构造参数优先于环境变量，环境变量优先于 `.env`，最后使用默认值。`_env_file=None` 只跳过文件，仍会读取环境变量。不要在创建 `Settings` 后修改分项数据库字段来期待 URL 自动重算，应重新创建 Settings。

### 4.2 数据库连接配置

| 配置名，统一加 `RAPIDKIT_` 前缀 | 默认值 | 说明 |
|---|---|---|
| `DB_TYPE` | `sqlite` | `sqlite` / `postgresql` / `mysql`，`postgres` 为 PostgreSQL 别名 |
| `DB_HOST` | `localhost` | 网络数据库主机 |
| `DB_PORT` | 随数据库类型 | PostgreSQL 5432；MySQL 3306 |
| `DB_NAME` | SQLite 使用 `./rapidkit.db` | SQLite 文件路径或 `:memory:`；网络数据库填写库名 |
| `DB_USERNAME` | 未设置 | PostgreSQL / MySQL 必填 |
| `DB_PASSWORD` | 未设置 | 原始密码，由 URL 构造器处理特殊字符 |
| `DB_QUERY` | `{}` | JSON 查询参数，值为字符串或字符串列表 |
| `DATABASE_URL` | 自动构造 | 非空时优先于所有分项连接配置 |
| `SQL_ECHO` | `false` | 是否打印 SQL |

PostgreSQL 示例，需要安装 `rapidkit[postgres]` 或组合 extras：

```dotenv
RAPIDKIT_DB_TYPE=postgresql
RAPIDKIT_DB_HOST=127.0.0.1
RAPIDKIT_DB_PORT=5432
RAPIDKIT_DB_NAME=my_service
RAPIDKIT_DB_USERNAME=my_service
RAPIDKIT_DB_PASSWORD='原始密码，不用手动进行URL编码'
```

MySQL 示例，需要安装 `rapidkit[mysql]`：

```dotenv
RAPIDKIT_DB_TYPE=mysql
RAPIDKIT_DB_HOST=127.0.0.1
RAPIDKIT_DB_PORT=3306
RAPIDKIT_DB_NAME=my_service
RAPIDKIT_DB_USERNAME=my_service
RAPIDKIT_DB_PASSWORD='原始密码'
RAPIDKIT_DB_QUERY='{"charset":"utf8mb4"}'
```

也可以直接配置异步 URL：

```dotenv
RAPIDKIT_DATABASE_URL=sqlite+aiosqlite:///./notes.db
# PostgreSQL: postgresql+asyncpg://user:password@host:5432/dbname
# MySQL: mysql+aiomysql://user:password@host:3306/dbname
```

直接编写完整 URL 时，需自行正确编码 URL 中的凭据。切换回分项配置前，应删除或清空旧 `DATABASE_URL`。SQLite 不使用 host、port 或用户名；文件父目录需要提前创建。

`settings.database_url` 可以访问完整连接串，但该字段不出现在 Settings 的 repr 和 `model_dump()` 中。不要自行把连接串打印到日志。

### 4.3 连接池

```dotenv
RAPIDKIT_DB_POOL_ENABLED=true
RAPIDKIT_DB_POOL_SIZE=5
RAPIDKIT_DB_POOL_MAX_OVERFLOW=10
RAPIDKIT_DB_POOL_TIMEOUT=30
RAPIDKIT_DB_POOL_RECYCLE=1800
RAPIDKIT_DB_POOL_PRE_PING=true
RAPIDKIT_DB_POOL_USE_LIFO=true
```

| 参数 | 含义 |
|---|---|
| `ENABLED` | `true` 使用异步队列池；`false` 使用 `NullPool` |
| `SIZE` | 池中可保留连接数，至少 1，按需创建 |
| `MAX_OVERFLOW` | 临时溢出连接数，至少 0 |
| `TIMEOUT` | 池耗尽后等待可用连接的秒数，不是 SQL 执行超时 |
| `RECYCLE` | 在下次取用时回收超过指定年龄的连接；`-1` 禁用 |
| `PRE_PING` | 复用连接前检测存活 |
| `USE_LIFO` | 优先复用最近归还的连接 |

默认每个进程最多借用 `5 + 10 = 15` 个连接。4 个 API 进程和 2 个 Worker 进程的理论上限为 `6 × 15 = 90`，还需给迁移和其他客户端留容量。不要每个请求创建一个 Database。

```python
from rapidkit import Database, Settings

database = Database.from_settings(Settings(db_pool_size=10, db_pool_max_overflow=5))
print(database.pool_status())
# 独立脚本结束时：await database.dispose()
```

Session 退出后归还连接，未提交事务回滚；由 `create_app` 创建的应用关闭时释放连接池。SQLite 内存库自动使用单连接 `StaticPool`，不能关闭连接池，不适合并发共享事务；独立 API 与 Worker 不能共享同一个私有内存库。SQLite 文件库增加连接也不能消除单写者限制。迁移使用 `NullPool`。

## 5. 模型、审计字段与迁移

### 5.1 选择模型基类

```python
from rapidkit import BaseModel, OwnedModel
from sqlmodel import Field

class Category(BaseModel, table=True):
    __tablename__ = "categories"
    name: str = Field(max_length=120)

class PrivateDocument(OwnedModel, table=True):
    __tablename__ = "private_documents"
    title: str = Field(max_length=120)
```

| 基类 | 包含字段 | 使用场景 |
|---|---|---|
| `rapidkit.BaseModel` | 整数主键 `id`、`created_by`、`updated_by`、`created_at`、`updated_at` | 共享资源及需要审计的普通业务表 |
| `rapidkit.OwnedModel` | BaseModel 全部字段，加 `owner_id` | 按用户归属隔离的业务表 |
| `sqlmodel.SQLModel` | 自己定义 | UUID、复合主键或完全自定义表结构 |

`created_by`、`updated_by` 和 `owner_id` 为最长 128 字符的字符串，可保存本地用户 ID；未确定身份时允许为空。审计时间采用带时区的 UTC datetime，RapidKit 的受控 Session 在新增和更新时维护审计值。`BaseModel` 本身不是数据库表，也不是 Pydantic 的同名基类。

需要自定义主键但复用审计或归属时，可从 `rapidkit.models` 导入 `AuditFields`、`OwnershipFields` 组合自己的非表基类。核心用户和任务模型有自己的字段设计：用户/任务 `created_at` 为 Unix 时间戳，任务 ID 和用户 ID 为字符串，不应假定全部表都使用整数 ID 或 datetime。

业务输入 Schema 应只列出允许客户端写入的字段，输出 Schema 单独定义。不要直接把任意请求字典传入 Repository；即使字段存在，也未必应允许调用者修改。

### 5.2 Alembic 迁移

正常拆分项目的 `migrations/env.py`：

```python
from app import models  # 导入全部业务表；多模型模块应在此汇总导入
from rapidkit.migrations import run

run()
```

```bash
uv run alembic revision --autogenerate -m add_documents
uv run alembic upgrade head
uv run alembic current
uv run alembic check
```

先检查自动生成的迁移，再升级数据库。应用工厂不会自动建表或执行迁移；新项目的迁移历史由新项目维护。通用迁移环境会注册任务和用户相关模型，因此即使功能暂时关闭，自动生成的迁移也可能包含它们。

已有表引入基类时，重点审查主键、非空时间列、索引以及历史数据如何回填。历史 owner 为空的数据，开启隔离后普通用户不可见；超级管理员可以访问。关闭开关不会删除表、审计字段或归属值。

## 6. Session 与事务管理

核心约定：**Repository 只执行和 flush，不 commit；外层业务决定事务边界。**

### 6.1 方式一：Service 管理事务

```python
from typing import Annotated
from fastapi import Depends
from sqlmodel.ext.asyncio.session import AsyncSession
from rapidkit.api import get_session
from rapidkit import Repository

Session = Annotated[AsyncSession, Depends(get_session)]

async def create_note_service(session, values):
    async with session.begin():
        note = await Repository(Note, session).add(values)
        # 在同一个事务内执行其他 Repository 操作或 enqueue
    return note
```

`get_session` 只提供 Session，退出时没有提交的写入会回滚。把相关查询和写入放在 `session.begin()` 内；SQLAlchemy 查询也可能触发 autobegin，如果先查后再次 begin，可能出现“事务已经开始”。

### 6.2 方式二：请求级事务依赖

适合简单接口；完整笔记示例采用此方式：

```python
from rapidkit.api import get_transaction

WriteSession = Annotated[AsyncSession, Depends(get_transaction, scope="function")]

@app.post("/notes")
async def create_note(data: NoteCreate, session: WriteSession):
    return await Repository(Note, session).add(data.model_dump())
```

正常完成时提交，异常时回滚。`scope="function"` 让依赖在响应发送前退出，以便提交失败时返回错误。Service 不要再执行 `session.begin()`、`commit()` 或开启另一个独立事务。两种方式按用例选择，不要在同一个调用链叠加。

### 6.3 独立脚本与跨表事务

```python
from rapidkit import Database, Settings, Repository, DataContext

database = Database.from_settings(Settings())
try:
    async with database.transaction(context=DataContext(actor_id="import-job")) as session:
        notes = Repository(Note, session)
        await notes.add({"title": "导入项", "body": "示例"})
        # 这里抛出异常，整个事务回滚
finally:
    await database.dispose()
```

这是 async 函数内的代码；独立脚本可用 `asyncio.run(main())` 调用。开启归属时请按第 12 节提供可信身份上下文。多个 Repository 共享同一个 Session 才能实现同一事务；不要让每个 Repository 自己创建 Session。

不要在事务内吞掉数据库异常后继续正常返回；应让异常传出事务块完成回滚，再映射为业务错误。不要在持有数据库事务期间等待长时间外部网络操作，可改为事务内投递任务。

## 7. Repository 增删改查与批量操作

以下示例假定已经在合适的事务或只读 Session 中，且 `Note` 为笔记示例模型。

```python
repo = Repository(Note, session)

# 新增：完整字典校验，也支持 Note 实例
note = await repo.add({"title": "需求记录", "body": "支持字典写入"})

# 按主键查询，找不到为 None
note = await repo.get(1)
note = await repo.get({"title": "需求记录"})

# 列表、单条、数量、存在性
rows = await repo.find({"title": {"contains": "需求"}}, limit=50, order_by="-id")
first = await repo.find_one({"title": "需求记录"})
total = await repo.count({"summary": {"is_null": False}})
exists = await repo.exists({"id": 1})

# 分页返回二元组，不是 Page 对象
items, total = await repo.page(offset=0, limit=20, order_by=["-updated_at", "id"])

# 部分更新：主键或条件字典；返回影响数量
affected = await repo.update(1, {"title": "需求记录 v2"})
affected = await repo.update({"summary": {"is_null": True}}, {"body": "等待整理"})

# 删除：主键或条件字典；返回影响数量
affected = await repo.delete(1)
affected = await repo.delete({"title": "待删除"})
```

| 方法 | 返回值 | 关键说明 |
|---|---|---|
| `add(model_or_dict)` | 模型 | flush 后主键可用，不提交 |
| `add_many(items)` | 模型列表 | 输入顺序，一次 flush |
| `get(key_or_dict)` | 模型或 None | 字典匹配多条时取主键排序第一条 |
| `find(...)` | 模型列表 | 默认 limit 100 |
| `find_one(...)` | 模型或 None | 主键排序第一条 |
| `count(...)` / `exists(...)` | int / bool | 应用相同归属条件 |
| `page(...)` | `(items, total)` | 默认 limit 20，分别查询总数和列表 |
| `update(target, data)` | int | 条件可以匹配多条 |
| `update_many(items, ...)` | int | 各次影响数之和 |
| `delete(target)` | int | 兼容 `delete(model)`，该形式返回 None |

`find/page` 的 offset、limit、order_by 是关键字参数：`offset >= 0`，`1 <= limit <= 100`。默认主键升序；自定义排序也会追加主键保证稳定顺序。排序字段前 `-` 表示降序。复合主键 `get` 可传主键元组，更新和删除使用主键条件字典。

### 7.1 批量新增

```python
async with database.transaction(context=context) as session:
    notes = await Repository(Note, session).add_many([
        {"title": "笔记 A", "body": "A"},
        {"title": "笔记 B", "body": "B"},
    ])
    ids = [note.id for note in notes]
```

先校验全部输入，再添加并 flush；空列表返回 `[]`。数据库约束错误需要由外层事务回滚。数据量大时由业务按批次控制内存和事务长度；接口没有自动分块或自动逐批提交。

### 7.2 按主键批量更新

```python
affected = await repo.update_many([
    {"id": 1, "title": "笔记 A 更新"},
    {"id": 2, "body": "笔记 B 正文更新"},
])
```

默认 `by="primary_key"`，每项必须携带全部非空主键，且至少有一个要更新的业务字段。

### 7.3 按条件批量更新

```python
affected = await repo.update_many([
    {"where": {"title": {"startswith": "草稿"}}, "data": {"body": "待处理"}},
    {"where": {"id": {"in": [3, 4]}}, "data": {"summary": None}},
], by="filters")
```

条件模式每项只能包含 `where` 和 `data`。按输入顺序逐条执行；重叠条件可能重复影响同一行，返回值是每次影响数之和，不是去重行数。它不是数据库原生的单条 bulk upsert；当前没有内置 upsert。

### 7.4 写入限制

- `update/delete` 的空条件 `None` 或 `{}` 默认拒绝，全范围操作要明确 `allow_all=True`。
- 即使 `allow_all=True`，开启的数据归属限制仍生效，只作用于当前可访问范围。
- 更新不能修改主键；Repository 字典写入不能设置审计和归属字段。
- 字典只接受当前模型的映射列，不自动创建关联对象或联表更新。
- 新增完整校验模型；部分更新只验证字段类型和注解约束，不运行模型的自定义 `field_validator` / `model_validator`。业务规则应在输入 Schema 和 Service 中校验。
- 条件更新/删除走批量 SQL，不触发逐对象 ORM mapper 事件及 ORM 级联；数据库约束仍执行。需要逐对象行为时，应先加载对象并使用 ORM 操作。

## 8. 嵌套条件字典与操作符

### 8.1 默认等于、默认 AND

```python
{"title": "方案", "id": 1}
# title = '方案' AND id = 1

{"title": {"value": "方案"}}
# 显式 value，没有 op 时仍是 eq

{"title": {"op": "like", "value": "%方案%"}}
# 显式操作符

{"id": {"gte": 10, "lt": 20}}
# 同字段多个操作符也采用 AND
```

### 8.2 OR 与嵌套分组

```python
filters = {
    "id": {"gte": 1},
    "or": [
        {"title": {"contains": "方案"}},
        {"and": [
            {"title": {"startswith": "草稿"}},
            {"summary": {"is_null": True}},
        ]},
    ],
}
rows = await repo.find(filters)
# id >= 1 AND (title 包含方案 OR (title 以草稿开头 AND summary IS NULL))
```

`and/or` 大小写不敏感，可以接字典或字典列表。建议复杂分组始终使用列表，避免 Python 字典重复 key 被覆盖。嵌套分组不能为空，嵌套超过 32 层会拒绝。

“字典可嵌套”指逻辑分组及列的操作符字典，不表示自动沿 ORM 关系跨表查询，也不表示自动解析 JSON 子路径。

### 8.3 内置操作符速查

| 操作符 | 别名 / 说明 | 示例 |
|---|---|---|
| `eq` | `=`、`==` | `{"id": {"eq": 1}}` |
| `ne` | `!=`、`<>` | `{"id": {"ne": 1}}` |
| `gt` / `gte` | `>` / `ge`、`>=` | `{"id": {"gte": 10}}` |
| `lt` / `lte` | `<` / `le`、`<=` | `{"id": {"lt": 20}}` |
| `in` / `not_in` | 列表、元组或集合 | `{"id": {"in": [1, 2]}}` |
| `like` / `not_like` | `%`、`_` 为 SQL 通配符 | `{"title": {"like": "%方案%"}}` |
| `ilike` / `not_ilike` | 不区分大小写的 LIKE 语义 | `{"title": {"ilike": "%rapid%"}}` |
| `contains` / `icontains` | 字面包含，自动转义通配符 | `{"title": {"contains": "100%"}}` |
| `startswith` / `endswith` | 字面前缀 / 后缀 | `{"title": {"startswith": "草稿"}}` |
| `between` | 包含边界的两元素范围 | `{"id": {"between": [1, 10]}}` |
| `is_null` | 必须传布尔值 | `{"summary": {"is_null": True}}` |

`{"summary": None}` 也表示空值判断。`contains` 适用于字符串包含，不是集合成员运算；集合成员判断使用 `in`。字符串大小写行为还受到具体数据库及排序规则影响。

### 8.4 自定义操作符

```python
def longer_than(column, value):
    from sqlalchemy import func
    return func.length(column) > int(value)

repo = Repository(Note, session, operators={"longer_than": longer_than})
rows = await repo.find({"title": {"op": "longer_than", "value": 10}})
```

操作符注册只作用于当前 Repository 实例，处理器必须返回 SQLAlchemy 条件表达式。值通过绑定参数执行，列名必须属于当前表，未知列或操作符抛出 `ValueError`。对外提供查询 API 时仍需做业务字段白名单、请求体大小及复杂度限制；不要把原始 SQL 当自定义操作符接收。

## 9. 持久化异步任务

### 9.1 注册处理器

常规项目的 `app/tasks.py`：

```python
from rapidkit.tasks import TaskRegistry

registry = TaskRegistry()

@registry.task("reports.build")
async def build_report(context, payload):
    # 必须是 async 函数；结果为可 JSON 序列化的字典或 None
    async with context.transaction() as session:
        # 处理器可在这里查询和写入自己的业务表
        pass
    return {"report_id": payload["report_id"], "ready": True}
```

任务名不可重复。处理器不共享请求的 Session；`context.transaction()` 创建自己的事务，审计人为 `system`，新建归属数据使用队列记录保存的提交人。

### 9.2 与业务写入同事务投递

```python
from rapidkit.tasks import enqueue

async with database.transaction(context=context) as session:
    report = await Repository(Report, session).add(report_values)
    task = await enqueue(
        session, "reports.build", {"report_id": report.id},
        max_attempts=3, delay_seconds=0,
    )
    task_id = task.id
```

业务写入和任务插入同时提交或回滚；`enqueue` 不会另起事务、不会立即执行任务。payload 和结果需能 JSON 序列化；不要传 Session、模型实例、Token、密码或文件对象。

### 9.3 Worker 与配置

```bash
uv run rapidkit worker --registry app.tasks:registry
# 尝试处理最多一个当前可领取任务后退出；不是清空所有排队任务
uv run rapidkit worker --registry app.tasks:registry --once
```

| 配置项，统一加 `RAPIDKIT_` | 默认值 | 说明 |
|---|---|---|
| `WORKER_POLL_SECONDS` | 1 | 没有任务时的轮询间隔 |
| `TASK_TIMEOUT_SECONDS` | 60 | 单次处理器超时 |
| `TASK_LEASE_SECONDS` | 90 | 领取租约，必须大于处理器超时 |

任务状态为 `queued`、`running`、`succeeded`、`failed`。处理失败会按指数退避再次排队，重试间隔最多 300 秒，达到 `max_attempts` 后失败。Worker 崩溃导致租约过期后可被重新领取；当前实现没有自动续租，长任务需同时调整超时和租约。

队列提供“至少执行一次”语义。处理器应幂等：例如使用业务唯一键、幂等键或条件更新。HTTP 调用成功后 Worker 崩溃，可能再次调用；租约令牌只约束任务完成确认，不能替代外部副作用的幂等控制。

一个 Worker 循环逐个执行任务，可按需启动多个进程。CPU 密集代码或阻塞调用不能直接长时间阻塞 async 事件循环。业务需要任务详情或管理列表时，由应用提供受保护的 API；核心包不会因为有队列模型就自动提供通用 `/tasks` 业务接口。

## 10. 可选 JWT 与本地用户

### 10.1 仅使用 JWT

安装 `rapidkit[auth]`，配置：

```dotenv
RAPIDKIT_AUTH_ENABLED=true
RAPIDKIT_AUTH_SECRET_KEY='至少32字节的随机密钥'
RAPIDKIT_AUTH_ISSUER=rapidkit
RAPIDKIT_AUTH_AUDIENCE=rapidkit-api
RAPIDKIT_AUTH_TOKEN_EXPIRE_MINUTES=30
```

采用 HS256。开启后业务路由默认要求 Bearer Token，健康检查保持公开。此模式没有内置密码登录或用户数据库；在自己的登录流程确认身份后签发：

```python
from rapidkit.auth import create_access_token

token = create_access_token(settings, "external-user-123", claims={"source": "my-login"})
```

自定义 claims 不能覆盖 `sub`、`exp`、`iat`、`nbf`、`iss`、`aud`、`jti`。仅 JWT 模式不会把任意 claims 自动转换为本地超级管理员或 RBAC 权限。当前没有内置 OIDC/JWKS 或 refresh token 流程。

```python
from rapidkit.auth import CurrentUser, public_endpoint

@app.get("/whoami")
async def whoami(user: CurrentUser):
    return {"subject": user.subject if user else None}

@app.get("/public-info")
@public_endpoint
async def public_info():
    return {"service": "notes"}
```

`@public_endpoint` 放在 FastAPI 路由装饰器下面。关闭认证时 `CurrentUser` 为 None。公开接口不要再依赖一个强制读取身份的依赖函数，否则仍会要求身份。

### 10.2 开启本地用户

安装 `rapidkit[users]`，在 JWT 配置基础上加：

```dotenv
RAPIDKIT_USERS_ENABLED=true
```

完成迁移后创建管理员：

```bash
uv run rapidkit create-admin --username admin
```

密码采用 Argon2 哈希。用户名长度 3–64，会去除首尾空格并转小写，只允许小写字母、数字和 `_.@+-`。创建及修改密码要求 12–128 字符。

### 10.3 用户与角色 API

| 接口 | 请求或用途 | 访问要求 |
|---|---|---|
| `POST /auth/login` | JSON `username`、`password` | 公开，仅用户功能开启时存在 |
| `GET /auth/me` | Token 身份 subject | 已登录，JWT 开启时存在 |
| `GET /users/me` | 用户详情、角色、权限 | 已登录 |
| `POST /users/me/password` | `current_password`、`new_password` | 已登录 |
| `GET /users` | offset / limit 分页 | 超级管理员 |
| `POST /users` | `username`、`password`、可选 `display_name` | 超级管理员 |
| `GET /users/{id}` | 用户详情 | 超级管理员 |
| `PATCH /users/{id}` | `display_name`、`is_active`、`password` | 超级管理员 |
| `DELETE /users/{id}` | 删除普通用户 | 超级管理员 |
| `GET /permissions` | 核心权限目录 | RBAC 开启且超级管理员 |
| `GET /roles`、`POST /roles` | 角色分页、创建 | RBAC 开启且超级管理员 |
| `GET /roles/{id}`、`PATCH /roles/{id}`、`DELETE /roles/{id}` | 角色管理 | RBAC 开启且超级管理员 |
| `GET /users/{id}/roles`、`PUT /users/{id}/roles` | 查询、完整替换角色 | RBAC 开启且超级管理员 |

登录响应：

```json
{"access_token": "...", "token_type": "bearer", "expires_in": 1800}
```

请求头：`Authorization: Bearer <access_token>`。本地用户模式每次请求检查账号状态和 Token 版本；禁用用户、修改或重置密码会让旧 Token 失效。修改角色或角色权限在后续请求生效。管理 API 不允许禁用或删除超级管理员，也不允许用普通用户创建接口直接指定超级管理员。

`rapidkit token --subject ...` 是可信本地维护命令；本地用户模式必须传有效用户 **ID**，不是用户名，命令会附带当前 Token 版本。它不能对普通用户暴露为无需验证的签发接口。

## 11. 可选访问权限

```dotenv
RAPIDKIT_PERMISSIONS_ENABLED=true
```

权限回答“是否允许执行这个业务动作”；归属回答“允许操作哪些记录”，两者独立。

### 11.1 在业务接口声明权限

```python
from fastapi import APIRouter, Depends
from rapidkit.permissions import permissions, require_permissions

@app.get("/exports/notes")
@permissions("notes:read")
async def export_notes():
    return {"status": "allowed"}  # 在此调用自己的导出业务

# 或在路由 / router 上使用依赖形式
router = APIRouter(dependencies=[Depends(require_permissions("notes:read"))])
```

完整 CRUD 接口代码见配套示例。

- 装饰器必须位于路由装饰器下面，多个权限采用 AND。
- 超级管理员绕过业务权限检查；普通用户权限为分配角色权限的并集。
- 没有声明权限的业务接口只要求身份，不会自动推断权限代码。
- 关闭 `permissions_enabled` 后，业务权限声明不执行 RBAC 检查。
- 用户、角色管理 API 仍要求超级管理员，不受业务 RBAC 开关关闭的影响。
- 权限与公开接口标记不能同时使用。

### 11.2 创建角色并授权

创建角色：

```http
POST /roles
Authorization: Bearer <admin_token>
Content-Type: application/json

{"name":"note-editor","description":"维护自己的笔记","permissions":["notes:read","notes:write"]}
```

给用户分配角色：

```http
PUT /users/<user_id>/roles
Authorization: Bearer <admin_token>
Content-Type: application/json

{"role_ids":["<role_id>"]}
```

角色分配采用完整替换，传 `[]` 表示移除全部角色。角色更新的 permissions 列表也是完整替换。权限代码格式为 `模块:动作`，没有隐式通配符；角色名创建后不可通过修改接口改名。

当前核心 `/permissions` 仅内置 `tasks:read`，不会自动收集项目中所有权限装饰器。角色可直接保存符合格式的业务权限代码；管理页还会合并已注册模块的读写权限供选择，也支持手工输入自定义代码。

## 12. 可选数据归属控制

### 12.1 开启与作用范围

```dotenv
RAPIDKIT_OWNERSHIP_ENABLED=true
```

业务表继承 `OwnedModel`，HTTP 接口通过 `get_session` 或 `get_transaction` 获取 Session。它们会把服务器验证后的用户身份传入数据上下文。

| 场景 | 行为 |
|---|---|
| 普通用户查询 OwnedModel | 自动追加 `owner_id = 当前用户` |
| 普通用户更新、删除 | 同样追加归属条件 |
| 新增归属数据 | 自动填写 owner_id、审计人和时间 |
| 超级管理员 | 可访问全部归属数据 |
| BaseModel 共享表 | 不受 owner 过滤 |
| 开启归属但无可信身份 | 受控归属操作拒绝执行 |
| 普通用户访问别人记录 | 按主键查询为 None；条件更新 / 删除通常为 0 |

Repository 的 get/find/page/count/exists/update/delete 及批量操作使用相同归属范围。归属条件始终与业务条件采用 AND，不能用业务 OR 把归属限制覆盖掉。

### 12.2 脚本中的身份上下文

```python
from rapidkit import DataContext

context = DataContext(actor_id="真实用户ID", ownership_enabled=True)
async with database.transaction(context=context) as session:
    await Repository(Note, session).add({"title": "我的笔记", "body": "..."})
```

可信维护任务可以显式使用系统上下文：

```python
context = DataContext.system(owner_id="真实用户ID")
async with database.transaction(context=context) as session:
    # 系统可访问全部记录；新建记录归属给上面的用户，审计人为 system
    ...
```

不要从请求体、查询参数或任务 payload 直接接受 `is_admin` / `is_system` 等特权值。Worker 的 `context.transaction()` 已使用系统上下文，并从数据库任务记录取提交人。

### 12.3 控制边界

当前是 **Repository 层的数据范围控制**，不是数据库 RLS，也没有自动处理组织、部门或租户层级。直接 `session.exec(select(...))`、`session.get(...)`、原生 SQL、联表查询、Core bulk DML 等需要业务显式添加归属条件。

RapidKit 的 ManagedSession 对普通 ORM flush 维护审计并检查部分归属写入，但它不能代替所有查询路径的过滤。普通 SQLAlchemy Session 不具备这些受控行为。Repository 不提供修改 owner 的接口；转移归属需要单独设计可信维护流程。

## 13. 可选模块化管理页

### 13.1 启用

```dotenv
RAPIDKIT_ADMIN_ENABLED=true
```

在本地用户和 JWT 已启用、迁移完成并创建管理员后访问 `/admin`。默认关闭时 `/admin`、模块清单和静态资源路由均不存在。

静态资源随 wheel 提供，运行时无需 Node 或 CDN。Token 仅保存在页面内存，刷新页面需要重新登录。登录壳公开，业务数据和模块清单需要认证。管理页显示哪些菜单和按钮由服务器权限元数据决定，真实授权仍由业务 API 检查。

### 13.2 注册业务模块

```python
from rapidkit.admin import AdminModule, register_admin_module

if app.state.settings.admin_enabled:
    register_admin_module(app, AdminModule(
        key="notes", title="笔记管理", item_label="笔记",
        description="维护自己的笔记", icon="clipboard", endpoint="/notes",
        read_permission="notes:read", write_permission="notes:write",
        can_create=True, can_edit=True, can_delete=True,
        columns=[
            {"key": "id", "label": "编号", "format": "id"},
            {"key": "title", "label": "标题"},
        ],
        fields=[{"key": "title", "label": "标题", "max_length": 120}],
        detail_actions=[{
            "label": "查看摘要", "path": "/notes/{id}/summary",
            "permission": "notes:read", "not_found_message": "摘要尚未生成。",
        }],
    ))
```

该配置只注册页面，不生成表、API、权限装饰器或 Worker。关闭功能时不要调用注册函数。注册按应用实例隔离，重复 key 会报错，`overview` 和 `profile` 为保留 key。

### 13.3 API 约定

| 管理页动作 | 调用约定 |
|---|---|
| 列表 | `GET /notes?offset=0&limit=20` |
| 列表响应 | `{"items": [...], "total": 100, "offset": 0, "limit": 20}` |
| 新增 | `POST /notes`，JSON 为表单字段 |
| 修改 | 默认 `PATCH /notes/{id}`；配置 `edit_method="PUT"` 可改用 PUT |
| 删除 | `DELETE /notes/{id}` |
| 详情动作 | GET 配置的 path，返回 JSON 在弹窗展示 |

记录需要有 `id` 字段供行操作使用。前端搜索默认只过滤当前页，不会自动调用后端关键词接口；需要全量搜索应扩展页面或 API 交互。详情动作只接受同源路径，可使用 `{id}` 占位符并自动编码，不能配置外站地址或任意脚本。

### 13.4 元数据速查

| 类 / 字段 | 配置 |
|---|---|
| `AdminModule.kind` | 业务通常使用默认 `resource`；另有内置 users、roles、permissions、tasks 渲染类型 |
| `icon` | users、shield、key、box、clipboard、tasks、layers |
| `item_label` | 新建 / 编辑按钮使用的记录名称 |
| `admin_only` | 仅超级管理员可见 |
| `read_permission` / `write_permission` | 菜单、写入按钮的权限代码 |
| `can_create/edit/delete` | 页面是否提供对应动作，默认都为 false |
| `AdminColumn.format` | text、id、money、datetime、boolean、status |
| `AdminField.kind` | text、number、password、boolean、textarea、permissions |
| 字段约束 | required、minimum、maximum、min_length、max_length |
| 字段场景 | create_only、edit_only、help |
| `AdminDetailAction` | label、path、可选 permission、not_found_message |

`money` 按整数“分”显示；当前 number 表单使用整数步进，复杂金额、小数、关系选择、上传、富文本及自定义流程需要扩展。内置任务状态渲染适配 RapidKit 队列状态，不能据此推断任意业务状态字段的语义。

仅核心包启用管理页时提供概览、个人设置、用户管理；RBAC 开启后增加角色和权限页面。商品、订单及任务菜单均由仓库 `app/admin.py` 注册，新项目不会自动出现。自己的任务列表也要自己提供安全的 API 并注册模块。

## 14. 错误、健康检查与运行部署

### 14.1 业务错误

```python
from rapidkit.api import BusinessError

raise BusinessError("记录不存在", code="not_found", status_code=404)
```

响应：

```json
{"error":{"code":"not_found","message":"记录不存在"}}
```

FastAPI 的 HTTPException 和请求校验使用各自的 `detail` 结构，当前并非所有错误都统一封装为 `error`。归属权限异常会映射为 403；需要把非法查询字典映射为 400/422 时，在业务边界捕获相应 ValueError。不要把数据库异常原文直接当业务错误暴露给客户端。

### 14.2 健康检查与日志

| 接口 | 说明 |
|---|---|
| `GET /health/live` | 进程存活，200 |
| `GET /health/ready` | 执行数据库 `SELECT 1`；成功 200，连接失败 503 |
| `/docs`、`/openapi.json` | 默认 FastAPI 文档与接口描述 |

请求日志包含方法、路径、响应码、耗时和 request ID；响应有 `X-Request-ID`。应用保留默认文档路由；如果项目需要限制文档访问，应在自己的应用配置或入口代理中落实。

### 14.3 运行约定

- 在应用工作目录启动 API、Worker、Alembic，使它们读取同一个 `.env` 和相同数据库位置。SQLite 相对路径尤其要保持一致。
- 上线前先执行已审查的迁移，再启动匹配版本的 API 和 Worker；不要让多个应用实例同时自动迁移。
- 持续运行环境不使用开发用 `--reload`；API 和 Worker 分别由进程管理器托管。
- API 和 Worker 的认证配置、任务超时及数据库配置保持一致；网络数据库预算按进程合计连接上限。
- 任务表没有自动归档，需按业务规划历史数据保留；有外键引用时先处理引用关系。
- 本地预览脚本的临时账号和临时数据库不属于正式项目初始化流程。

当前运行测试以 SQLite 为主。PostgreSQL / MySQL 已覆盖连接串构造和离线迁移 SQL 相关验证，真实服务连接、迁移和并发业务链路需在你的目标数据库环境验收。

## 15. 现有项目接入与验证

### 15.1 新项目建议顺序

1. 安装基础包并生成最小项目，先通过健康检查。
2. 定义业务模型、输入输出 Schema，生成并审查迁移。
3. 选择事务管理方式，实现 CRUD 和错误返回。
4. 需要异步执行时，注册处理器并单独启动 Worker。
5. 按需开启认证、本地用户、RBAC、归属和管理页。
6. 用普通账号验证权限和数据隔离，再用于真实数据。

### 15.2 已有 FastAPI 项目

可先局部使用 `Settings`、`Database`、`Repository`。例如由自己的 lifespan 创建和关闭 Database，在业务依赖中提供 Session。

需要完整的内置认证依赖、业务错误处理、用户 API 和管理页时，建议以 `rapidkit.create_app()` 为应用工厂，再 `include_router` 接入已有业务。仅把 Database 放到 `app.state` 并不会自动获得全局认证和管理路由。`create_app(settings, database=database)` 支持注入已有 RapidKit Database，但应用关闭时也会 dispose 它，应明确其生命周期归属。

已有用户体系也不会自动转换为内置用户表；可以先仅使用 JWT 模式，或单独设计用户映射。已有 SessionMaker 直接搭配 Repository 不会自动具有 ManagedSession 的全部审计钩子，按用户隔离需要明确传入数据上下文及校验查询路径。

### 15.3 接入验收

| 用例 | 期望 |
|---|---|
| 健康检查 | live、ready 正常，数据库不可用时 ready 为 503 |
| 写入后抛异常 | 数据和同事务投递的任务均未持久化 |
| 嵌套过滤、分页、批量更新 | 条件和计数正确，非法字段被拒绝 |
| 无 Token / 无效 Token | 开启认证的受保护 API 返回 401 |
| 普通账号未授权写入 | RBAC 开启时返回 403 |
| 两用户分别创建数据 | 开启归属时各自仅可访问自己的数据 |
| 禁用账号、修改密码 | 旧 Token 不再可用 |
| Worker 重试 / 重启 | 任务可恢复，重复执行不会重复产生业务副作用 |
| 管理页开关关闭 | 页面、资源和元数据路由不存在 |
| 新环境从 PyPI 安装 | 无需源码仓库和示例 app，资源、文档及核心能力可用 |

本仓库已有 API、事务、Repository、连接池、权限、归属、任务、迁移、脚手架及包独立性测试。配套笔记示例会额外验证自身的迁移、登录、CRUD、摘要任务和用户隔离。目标项目仍需为自身业务规则提供测试。

## 16. 常见问题

| 现象 | 排查方向 |
|---|---|
| 新增响应成功但数据没保存 | 是否只用了 get_session 而没有外层事务 |
| `A transaction is already begun` | 查询触发 autobegin 后又 begin，或叠加请求级与 Service 级事务 |
| `no such table` | 是否先导入全部表定义并执行了当前数据库的迁移 |
| API 和 Worker 看不到相同数据 | 工作目录、SQLite 路径、环境变量是否一致；不要跨进程使用私有内存库 |
| `/auth/login` 为 404 | users_enabled 未开启；单独 JWT 模式没有密码登录 |
| 开启用户或管理页时报配置错误 | 检查 auth → users → admin 等依赖及 extras 安装 |
| Token 有效但仍 401 | 账号已禁用、密码已变、Token 版本不匹配、签名密钥或 issuer/audience 不同 |
| 登录后所有业务操作 403 | 角色未分配相应权限；检查权限代码，不要只检查页面按钮 |
| 列表为空但数据库有行 | 当前 owner 不匹配，或历史 owner 为 NULL |
| `allow_all=True` 仍只改自己的记录 | 归属限制继续生效，这是预期行为 |
| 摘要一直 404 | Worker 是否启动、registry 路径和任务名是否正确、是否达到最大重试次数 |
| 页面无某个业务菜单 | 是否在该应用实例注册、开关和 read_permission 是否满足 |
| 刷新管理页后需要重新登录 | Token 仅保存在内存，这是当前设计 |
| 改了模型但表结构没变化 | 模型变更不会自动迁移，生成并执行新版本 |
| 修改 DB_HOST 后仍连接旧地址 | 旧 DATABASE_URL 仍具有更高优先级，或复用了已经构造好的 Settings |
| 池等待超时 | 检查长事务、Session 泄漏、进程总连接数及数据库上限 |
| PyPI 找不到指定发行名或版本 | 确认该版本已正式发布、使用正确的包名，以及 pip/uv 索引配置是否指向预期来源 |
| 安装后 uv run 缺少可选依赖 | 用 uv add 将 extras 写入项目依赖；不要仅在项目外的工具环境中安装 |
| 其他电脑仍依赖本地源码路径 | 移除 tool.uv.sources 中 RapidKit 的本地路径来源，再从 PyPI 同步依赖 |

## 17. 安装包内文档与代码索引

此指南与配套示例随 PyPI 安装包提供，在已接入的业务项目中可导出到当前目录：

```bash
uv run python - <<'PY'
from importlib.resources import files
from pathlib import Path

package = files("rapidkit")
output = Path("rapidkit-docs")
for name in ("README.md", "docs/INTEGRATION.zh-CN.md", "docs/examples/notes_main.py"):
    destination = output / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(package.joinpath(name).read_bytes())
print(output / "docs/INTEGRATION.zh-CN.md")
PY
```

打开导出的 `rapidkit-docs/docs/INTEGRATION.zh-CN.md`，将 `rapidkit-docs/docs/examples/notes_main.py` 放到新项目 `app/main.py`，按第 3 节操作。示例不会自动执行或注册到核心包。

| 能力 | 核心入口 |
|---|---|
| 应用与配置 | `rapidkit.create_app`、`rapidkit.Settings` |
| 数据库与 CRUD | `rapidkit.Database`、`rapidkit.Repository` |
| 模型基类 | `rapidkit.BaseModel`、`rapidkit.OwnedModel` |
| Session 依赖 | `rapidkit.api.get_session`、`get_transaction` |
| 分页和业务错误 | `rapidkit.api.Page`、`BusinessError` |
| 身份、公开路由 | `rapidkit.auth.CurrentUser`、`public_endpoint`、`create_access_token` |
| 权限 | `rapidkit.permissions.permissions`、`require_permissions`、`require_admin` |
| 归属上下文 | `rapidkit.DataContext` |
| 异步任务 | `rapidkit.tasks.TaskRegistry`、`enqueue`、`Worker`、`TaskContext` |
| 管理页注册 | `rapidkit.admin.AdminModule`、`register_admin_module` |
| 通用迁移 | `rapidkit.migrations.run` |

仓库的 [README](../README.md) 提供商品订单示例和各能力速览；新项目按本文接入即可，无需依赖商品订单业务。
