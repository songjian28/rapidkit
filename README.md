# RapidKit 0.1

基于 **FastAPI + SQLModel** 的项目开发底座。核心包位于 `src/rapidkit`，`app` 是可运行的商品与订单示例。

已集成异步数据库、通用 CRUD / 分页、业务事务、审计基类和数据归属控制、Alembic 迁移、数据库持久化任务队列、任务重试与租约恢复、可选 JWT 认证、用户管理与角色权限、可选模块化管理网页、请求日志、健康检查和新项目脚手架。

详细接入流程见 **[中文接入与使用指南（Linux Bash）](docs/INTEGRATION.zh-CN.md)**，含可复制运行的笔记示例、配置速查、权限与归属说明及故障排查。指南与示例也随 wheel 提供。

维护者参考 **[发布与迭代维护](docs/RELEASING.zh-CN.md)**、[CHANGELOG](CHANGELOG.md) 和 [贡献约定](CONTRIBUTING.md)。作者 songjian，采用 MIT 许可证。

项目仓库：[songjian28/rapidkit](https://github.com/songjian28/rapidkit)。

依赖方向为 `app → rapidkit`。`src/rapidkit` 不导入示例 `app`，构建的 wheel 也不包含 `app/`。业务模型、接口、任务处理器、业务迁移和管理页面配置由应用自己提供；核心包可以独立创建 FastAPI 应用，新项目也可以使用其他 Python 包名。CLI 默认的 `app.tasks:registry` 是生成项目的命名约定，可通过 Worker 的 `--registry` 参数替换。

## 快速启动（Windows PowerShell）

要求 Python 3.12+、uv；本项目已在 Windows / Python 3.14 / SQLite 上验证。默认无需 Redis、Docker 或独立数据库服务。

```powershell
uv sync
Copy-Item .env.example .env
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

接口文档：http://127.0.0.1:8000/docs

在另一个终端、同一项目目录启动 Worker：

```powershell
uv run rapidkit worker
```

启动后会打印 `Worker ready`。Worker 是独立进程，API 进程不自动执行任务。

只处理一条当前可执行任务（没有任务时直接退出）：

```powershell
uv run rapidkit worker --once
```

## 跑通完整业务

```powershell
$product = Invoke-RestMethod http://127.0.0.1:8000/products -Method Post `
  -ContentType 'application/json' `
  -Body '{"name":"Keyboard","price_cents":19900,"stock":10}'

$order = Invoke-RestMethod http://127.0.0.1:8000/orders -Method Post `
  -ContentType 'application/json' `
  -Body (@{product_id=$product.id;quantity=2} | ConvertTo-Json)

Invoke-RestMethod "http://127.0.0.1:8000/tasks/$($order.task_id)"
Invoke-RestMethod "http://127.0.0.1:8000/orders/$($order.id)/receipt"
```

创建订单会在一个事务内完成：条件扣减库存、写入订单、写入任务。任一步异常，三者整体回滚。金额使用整数分。Worker 完成后任务变为 `succeeded`，回执接口返回结果；任务尚未完成时回执返回 404。

| 接口 | 用途 |
|---|---|
| `POST /products` | 新建商品 |
| `GET /products?offset=0&limit=20` | 商品分页，最大 100 条 |
| `GET /products/{id}` | 商品详情 |
| `PUT /products/{id}` | 完整更新商品 |
| `DELETE /products/{id}` | 删除未被订单引用的商品 |
| `POST /orders` | 创建订单并生成后台任务 |
| `GET /orders/{id}` | 订单详情 |
| `GET /orders` | 订单分页；开启归属控制后按当前身份过滤 |
| `GET /orders/{id}/receipt` | 后台任务生成的回执 |
| `GET /tasks/{id}` | 状态、尝试次数和结果 |
| `GET /health/live` | 进程存活 |
| `GET /health/ready` | 数据库连接可用；不检查迁移版本 |

## 事务约定

推荐让业务 Service 显式管理事务：

```python
from rapidkit import Repository
from rapidkit.tasks import enqueue


async def create_something(session, data):
    async with session.begin():
        entity = await Repository(MyModel, session).add(MyModel(**data))
        await enqueue(session, "my_task", {"entity_id": entity.id})
    return entity
```

- `get_session` 只提供 Session，不自动提交；未提交内容在关闭时回滚。
- `Repository` 提供字典增删改查及嵌套条件，支持字符串或整数主键，只 `flush`、不 `commit`。复杂联表等查询仍可直接使用 `session.exec(select(...))`。
- 外层 Service 在任何数据库查询前调用 `session.begin()`；跨服务调用传入同一个 Session，内部方法不重复 begin 或 commit。
- 无 HTTP 请求上下文的场景使用 `async with database.transaction() as session`。
- 简单接口也可使用 `Depends(get_transaction, scope="function")`；此时事务由依赖管理，Service 不再 begin，提交发生在响应发送前。
- 第一版不提供隐式事务传播。需要局部回滚时显式使用 `session.begin_nested()` 保存点；它不是另一个可独立提交的事务。
- 每个并发协程和后台任务使用独立 Session。数据库回滚无法撤销外部 HTTP / 邮件等副作用。

## Repository 字典增删改查

```python
from app.models import Product
from rapidkit import Repository

async with database.transaction() as session:
    repo = Repository(Product, session)

    # 新增返回模型对象，字典字段会按 SQLModel 定义校验。
    product = await repo.add({"name": "Keyboard", "price_cents": 19900, "stock": 10})

    # 主键查询，或按字典查询第一条记录。
    product = await repo.get(product.id)
    product = await repo.get({"name": "Keyboard"})

    # 部分更新，返回匹配的记录数。
    affected = await repo.update({"id": product.id}, {"stock": 20})
    # 单主键也可直接传值：await repo.update(product.id, {"stock": 20})

    filters = {
        "stock": {"gte": 1},
        "or": [
            {"name": {"op": "like", "value": "%Keyboard%"}},
            {"price_cents": {"lte": 10000}},
        ],
    }
    products = await repo.find(filters, order_by="-price_cents", limit=20)
    products, total = await repo.page(filters, offset=0, limit=20)
    total = await repo.count(filters)
    found = await repo.exists(filters)

    # 条件删除返回匹配的记录数；也可直接传单主键。
    affected = await repo.delete({"stock": 0})
```

### 批量新增和更新

```python
async with database.transaction() as session:
    repo = Repository(Product, session)

    # 返回与输入顺序一致的模型列表，包含生成的主键。
    products = await repo.add_many(
        [
            {"name": "Keyboard", "price_cents": 19900, "stock": 10},
            {"name": "Mouse", "price_cents": 9900, "stock": 20},
        ]
    )

    # 默认按主键更新，每条可修改不同字段；返回匹配数之和。
    affected = await repo.update_many(
        [
            {"id": products[0].id, "stock": 15},
            {"id": products[1].id, "price_cents": 8900, "stock": 30},
        ]
    )

    # 按条件批量更新：每项包含 where 和 data，支持现有嵌套条件。
    affected = await repo.update_many(
        [
            {"where": {"name": {"contains": "Keyboard"}}, "data": {"stock": 50}},
            {"where": {"price_cents": {"lt": 10000}}, "data": {"stock": 100}},
        ],
        by="filters",
    )
```

`add_many` 接收字典或模型对象组成的列表 / 元组，先校验整批输入，再通过 `add_all` 加入 Session 并统一 `flush`。返回对象与输入顺序对应；不承诺底层只有一条 INSERT，数据库可能需要逐条插入以回填主键。

`update_many` 默认 `by="primary_key"`，每项必须包含完整且非空的主键，以及至少一个待修改字段；支持字符串及复合主键。不存在的主键计为 0，不会新增记录。`by="filters"` 则要求每项恰好包含 `where` 和 `data`，空条件仍需显式 `allow_all=True`。

批量更新先校验全部字段和条件，再按输入顺序执行各项 UPDATE，以支持不同字段、任意嵌套条件及 Session 状态同步；这是批量调用接口，不保证只发送一条 SQL。返回每项匹配数的总和；条件重叠或重复主键会重复计数，后执行的值覆盖先执行的值。

空批次返回 `[]` / `0`，不执行 SQL，也不刷新 Session 中其他待写入对象。所有批量方法仍不提交事务：让数据库异常向外传播，由外层事务统一回滚；不要在事务内部吞掉异常后继续提交前面成功的项。

### 条件字典语法

同层默认 **AND**，普通值默认 **等于**：

```python
{"name": "Keyboard", "stock": 10}
# name = 'Keyboard' AND stock = 10

{"stock": {"gte": 1, "lt": 100}}
# stock >= 1 AND stock < 100

{"name": {"op": "like", "value": "%Keyboard%"}}
# 显式操作符写法；省略 op 时默认为等于：{"name": {"value": "Keyboard"}}
```

`and`、`or` 可以嵌套，键名大小写不敏感。列表中的每个字典默认先按 AND 合并，再按外层逻辑组合；也可直接传字典：

```python
{
    "stock": {"gt": 0},
    "or": [
        {"name": "Keyboard", "price_cents": {"lt": 20000}},
        {"and": [{"name": {"contains": "Mouse"}}, {"stock": {"gte": 10}}]},
    ],
}
# stock > 0 AND (
#   (name = 'Keyboard' AND price_cents < 20000)
#   OR (name 包含 'Mouse' AND stock >= 10)
# )

{"or": {"name": "Keyboard", "stock": 0}}
# name = 'Keyboard' OR stock = 0
```

| 操作符 | 含义 / 示例 |
|---|---|
| `eq` / `=` / `==` | 等于；值为 `None` 时使用 `IS NULL` |
| `ne` / `!=` / `<>` | 不等于；值为 `None` 时使用 `IS NOT NULL` |
| `gt` / `>`、`gte` / `ge` / `>=` | 大于、大于等于 |
| `lt` / `<`、`lte` / `le` / `<=` | 小于、小于等于 |
| `in` / `not_in` | 集合匹配，例如 `{"id": {"in": [1, 2, 3]}}` |
| `between` | 包含两端的区间，例如 `{"stock": {"between": [1, 10]}}` |
| `like` / `not_like` | SQL 模式匹配，`%`、`_` 作为通配符 |
| `ilike` / `not_ilike` | 忽略大小写的模式匹配；具体字符行为取决于数据库 |
| `contains` / `icontains` | 字面子串包含，后者忽略大小写；自动转义 `%`、`_` |
| `startswith` / `endswith` | 字面前缀 / 后缀匹配，自动转义通配符 |
| `is_null` | 是否为 NULL，值必须是 `True` / `False` |

操作符名称不区分大小写。`like` 的大小写行为遵循数据库及排序规则；需要明确忽略大小写时使用 `ilike`。`in: []` 不匹配任何记录，`not_in: []` 匹配所有记录，遵循 SQLAlchemy 的空集合语义。

这里的嵌套是布尔条件分组，不会自动联表或展开关系字段。JSON 列可写入嵌套字典；按整个 JSON 值比较时需显式写 `{"payload": {"eq": {"nested": {"x": 1}}}}`，比较语义依赖数据库。JSON 路径查询、数组包含等可通过自定义操作符扩展。

### 自定义操作符

可以在创建 Repository 时注册应用代码中的处理函数：

```python
from sqlalchemy import func

repo = Repository(
    Product,
    session,
    operators={"length_gt": lambda column, value: func.length(column) > value},
)
products = await repo.find({"name": {"op": "length_gt", "value": 10}})
```

注册仅作用于当前 Repository 实例。处理函数必须返回 SQLAlchemy 条件表达式；查询字典里的 `op` 只能选择内置或已注册的操作符，不接受任意 SQL 运算符字符串。内置操作使用绑定参数，列名限定为当前模型的映射列，未知字段或操作符会报 `ValueError`。

### 接口及事务行为

| 方法 | 返回值 |
|---|---|
| `add(model_or_dict)` | 新增的模型对象，已有的模型写法继续支持 |
| `add_many(items)` | 按输入顺序返回新增的模型列表 |
| `get(primary_key_or_dict)` | 模型对象或 `None`；字典匹配多条时取主键排序第一条 |
| `find(filters=None, offset=0, limit=100, order_by=None)` | 模型列表；offset / limit / order_by 为关键字参数 |
| `find_one(filters=None)` | 主键排序第一条或 `None` |
| `count(filters=None)` / `exists(filters=None)` | 数量 / 布尔值 |
| `page(filters=None, offset=0, limit=20, order_by=None)` | `(模型列表, 总数)`；分页参数为关键字参数 |
| `update(primary_key_or_filters, data, allow_all=False)` | 匹配的记录数；data 是部分字段字典 |
| `update_many(items, by="primary_key", allow_all=False)` | 各项匹配数之和；支持按主键或逐项条件更新 |
| `delete(primary_key_or_filters, allow_all=False)` | 匹配的记录数；兼容的 `delete(model)` 返回 `None` |

`find/page` 每次最多返回 100 条，`order_by="-price_cents"` 表示降序，也支持 `order_by=["-stock", "name"]`；默认按主键升序，自定义排序后也会追加主键以稳定排序。复合主键可用元组做 `get` 查询，更新删除则使用字段条件字典。

更新、删除使用同一套条件语法，可以匹配多条记录；返回匹配数，可能包含值未发生变化的行。字典新增验证完整模型；部分更新验证字段类型和注解约束，不运行模型类上的自定义 `field_validator` / `model_validator`，这些验证及跨字段规则应在业务 Schema / Service 中执行。更新不允许修改主键。字典写入只接受模型的映射列，不自动创建关联对象。

空条件 `None` / `{}` 可用于读取；全表更新和删除必须显式传 `allow_all=True`。空的嵌套 AND / OR 分组会报错。所有方法不提交事务，由外层统一提交或回滚。批量更新删除会同步当前 Session 中已加载对象的状态，但不执行逐对象的 ORM 级联与 mapper 事件；如需该行为，使用加载对象后的 ORM 操作。数据库外键约束仍然生效。

## 可选身份认证

认证默认关闭，原有项目无需修改。开启后，通过 FastAPI 注册的业务接口自动要求 `Authorization: Bearer <token>`，包括后续直接注册的接口和 `include_router` 引入的接口。健康检查保持公开；`/docs`、`/redoc`、`/openapi.json` 也保持可访问，Swagger 中可通过 **Authorize** 填写 Token。

安装认证依赖并生成随机密钥：

```powershell
uv sync --extra auth
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

将生成的值填入 `.env`，然后重启 API：

```dotenv
RAPIDKIT_AUTH_ENABLED=true
RAPIDKIT_AUTH_SECRET_KEY='<paste-generated-secret-here>'
RAPIDKIT_AUTH_ISSUER=rapidkit
RAPIDKIT_AUTH_AUDIENCE=rapidkit-api
RAPIDKIT_AUTH_TOKEN_EXPIRE_MINUTES=30
```

示例占位值必须替换。密钥没有内置默认值，要求至少 32 个 UTF-8 字节，应使用随机生成的密钥。认证开启但缺少密钥或可选依赖时，会在应用创建时明确报错。配置校验错误和配置对象的常规输出不会显示密钥。

| 配置项（`RAPIDKIT_` 前缀） | 默认值 | 说明 |
|---|---|---|
| `AUTH_ENABLED` | `false` | 是否启用 HTTP Bearer JWT 认证 |
| `AUTH_SECRET_KEY` | 无 | HS256 签发和验证共享密钥，所有 API 实例需保持一致 |
| `AUTH_ISSUER` | `rapidkit` | JWT 的预期签发方 `iss` |
| `AUTH_AUDIENCE` | `rapidkit-api` | JWT 的预期接收方 `aud` |
| `AUTH_TOKEN_EXPIRE_MINUTES` | `30` | 本地签发 Token 有效期，1～10080 分钟 |

第一版固定使用 **HS256**，服务端不会根据 Token 头部选择其他算法。验证签名、`exp`、非空字符串 `sub`、`iss`、`aud`，以及存在时的 `iat` / `nbf`。缺少或无效的 Token 统一返回 401 和 `WWW-Authenticate: Bearer`，不返回内部校验细节。

### 签发并使用 Token

本地管理命令可以使用 `.env` 中的密钥签发 Token，便于联调；它不会启动公开的签发接口：

```powershell
$token = uv run rapidkit token --subject demo-user
Invoke-RestMethod http://127.0.0.1:8000/auth/me `
  -Headers @{Authorization="Bearer $token"}
```

认证开启时 `/auth/me` 返回 `{"subject":"demo-user"}`；关闭时该接口不注册。业务接口同样使用这个 Header。

仅 JWT 模式下，项目自己的登录逻辑验证账号后，可以调用签发函数；开启下文的本地用户管理后，优先使用内置登录接口，它还会处理账号状态及凭据版本：

```python
from rapidkit.auth import create_access_token

# 必须先在自己的登录流程中验证用户，再签发；subject 建议使用稳定的用户 ID。
token = create_access_token(settings, subject=str(user.id), claims={"team": "engineering"})
```

附加 claims 不能覆盖 `sub/exp/iat/nbf/iss/aud/jti`。使用相同协议的外部签发程序也可以生成 Token，但必须满足当前的共享密钥、HS256、签发方、接收方及必要声明约定；本版尚未提供 OIDC / JWKS / 非对称签名集成。

### 在接口中获取当前身份

```python
from rapidkit.auth import CurrentUser


@app.get("/profile")
async def profile(user: CurrentUser):
    if user is None:  # 认证开关关闭
        return {"authenticated": False}
    return {"subject": user.subject, "team": user.claims.get("team")}
```

也可使用 `Depends(get_current_user)`。身份信息缓存在当前请求中，不复用数据库 Session；`AuthUser` 默认只序列化 subject，不把所有 claims 原样暴露给客户端。

显式公开某个接口时，使用 `public_endpoint`，注意装饰器顺序：

```python
from rapidkit.auth import public_endpoint


@app.get("/public-info")
@public_endpoint
async def public_info():
    return {"message": "Public information"}
```

公开标记会同时反映到 OpenAPI。公开接口如果另外声明了 `CurrentUser`，该显式身份依赖在认证开启时仍要求有效 Token，因此公开接口不应添加它。

仅 JWT 模式不查询本地账号，Token 在过期前持续有效，修改共享密钥会使旧 Token 全部失效。可进一步启用下文的本地用户管理与 RBAC。未提供刷新 Token 或逐 Token 吊销。已挂载的独立子应用、WebSocket 和非 FastAPI 路由需要单独接入认证。

认证参考：[FastAPI JWT 安全指南](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)、[PyJWT 解码 API](https://pyjwt.readthedocs.io/en/stable/api.html)。

## 可选用户管理和访问权限

这两项分别使用开关控制，默认关闭：

| 配置 | 依赖 | 效果 |
|---|---|---|
| `RAPIDKIT_AUTH_ENABLED=true` | JWT 依赖和密钥 | 校验 JWT 身份 |
| `RAPIDKIT_USERS_ENABLED=true` | 开启 AUTH，安装 users 依赖 | 本地用户、密码登录、账号状态及凭据版本校验 |
| `RAPIDKIT_PERMISSIONS_ENABLED=true` | 开启 USERS | 角色、角色分配及接口权限检查 |

非法开关组合会在配置加载时直接报错。关闭用户管理时不注册登录和用户接口，保留原有纯 JWT 方式；关闭权限时业务接口仍要求登录，**用户管理接口仍只允许超级管理员访问**。

### 启用并创建管理员

```powershell
uv sync --extra users
```

先按上一节设置 AUTH 开关和随机密钥，再添加：

```dotenv
RAPIDKIT_USERS_ENABLED=true
RAPIDKIT_PERMISSIONS_ENABLED=true
```

执行新增的迁移并在本地创建管理员：

```powershell
uv run alembic upgrade head
uv run rapidkit create-admin --username admin
```

命令会隐藏输入密码并要求确认，密码长度 12～128 个字符；没有默认管理员或默认密码，也不从命令行参数接收密码。账号使用 Argon2 哈希存储。超级管理员只能通过本地命令创建，管理 API 不接受 `is_superuser` 参数，也不允许禁用或删除超级管理员，以免通过 API 造成管理员锁定。

登录采用 JSON 请求：

```http
POST /auth/login
Content-Type: application/json

{"username":"admin","password":"你的管理员密码"}
```

响应包含 `access_token`、`token_type` 和 `expires_in`，响应设置 `Cache-Control: no-store`。后续请求使用 Bearer Header，或在 `/docs` 中点击 Authorize。此模式下 JWT 的 `sub` 是数据库用户 ID，并要求 `ver` 凭据版本；旧纯 JWT Token 不能直接用于本地用户模式。`rapidkit token --subject <用户ID>` 也会校验账号存在、可用并带上当前版本。

用户名会去除两端空格并转为小写，允许 3～64 个 ASCII 字母、数字及 `_.@+-`。不提供公开注册，用户由管理员创建。

### 用户、角色与权限 API

| 接口 | 用途 | 访问要求 |
|---|---|---|
| `POST /auth/login` | 密码登录 | 公开 |
| `GET /auth/me` | 当前 Token 的 subject | 登录 |
| `GET /users/me` | 当前账号、角色及权限 | 登录 |
| `POST /users/me/password` | 原密码校验后修改自己的密码 | 登录 |
| `POST /users` | 创建普通用户 | 管理员 |
| `GET /users` / `GET /users/{id}` | 分页列表 / 详情 | 管理员 |
| `PATCH /users/{id}` | 修改显示名、启停状态或重置密码 | 管理员 |
| `DELETE /users/{id}` | 删除普通用户及角色分配 | 管理员 |
| `POST /roles` / `GET /roles` | 创建角色 / 分页列表 | 管理员，开启权限 |
| `GET/PATCH/DELETE /roles/{id}` | 查看、修改描述和权限、删除角色 | 管理员，开启权限 |
| `GET/PUT /users/{id}/roles` | 查看 / 完整替换角色分配 | 管理员，开启权限 |
| `GET /permissions` | 示例项目的内置权限代码 | 管理员，开启权限 |

创建用户请求：

```json
{"username":"reader","password":"change-this-password-123","display_name":"只读用户"}
```

创建角色请求：

```json
{"name":"reader","description":"查看商品与订单","permissions":["products:read","orders:read"]}
```

分配角色请求 `PUT /users/{用户ID}/roles`：

```json
{"role_ids":["上一步返回的角色ID"]}
```

传空列表会移除所有角色。权限代码使用 `模块:动作` 格式，不支持隐式通配符。示例内置 `products:read/write`、`orders:read/write`、`tasks:read`，也可为自己的业务定义相同格式的代码。角色名创建后不修改；权限列表完整替换，不做隐式追加。

### 给业务接口声明权限

```python
from rapidkit.permissions import permissions, require_permissions
from fastapi import Depends


@app.get("/reports")
@permissions("reports:read")
async def reports():
    return {"items": []}


# 也支持放在路由、路由组依赖中：
# app.include_router(router, dependencies=[Depends(require_permissions("reports:read"))])
```

多个权限采用 AND，必须全部满足。超级管理员绕过业务权限检查；普通用户有效权限为所有分配角色权限的并集。示例商品、订单、任务接口已声明对应权限。没有声明权限的 FastAPI 业务接口仍要求登录，但只检查身份；新增模块需按业务声明权限。公开标记和权限装饰器不能同时使用。

用户管理开启后，每次受保护请求都在独立的短生命周期 Session 中查询账号和角色，不占用后续业务事务的 Session，也不信任 Token 中的 `permissions`、`roles` 或 `is_superuser` 字段。账号禁用、删除会阻止后续请求；密码变更、管理员修改用户资料或启停账号会原子增加凭据版本，使旧 Token 失效，重新启用也不会恢复旧 Token。角色权限及分配变更在下一请求生效，无需重新签发 Token。

本地用户模式下，业务自行调用 `create_access_token` 时必须使用用户 ID 及数据库中的当前版本，例如 `claims={"ver": user.token_version}`。普通接口请优先使用内置登录结果。`CurrentUser` 额外提供 `user_id`、`is_superuser`、`roles` 和 `permissions`，这些内部字段不会默认通过 `/auth/me` 序列化暴露。

迁移 `0002` 新增 `rapidkit_users`、`rapidkit_roles`、`rapidkit_user_roles` 三张表；功能关闭不会删除这些表及数据。新生成的项目通过 Alembic 自动生成同等表结构，已有项目更新核心后需生成并审查缺失表的迁移。此版为后端 API，没有用户管理网页；未包含数据行归属、多租户授权、公开注册、邮箱验证或密码找回。登录接口尚未内置限流，上线时应在网关配置登录限流并使用 HTTPS。

## BaseModel、审计字段和数据归属

### 业务模型基类

```python
from sqlmodel import Field
from rapidkit import BaseModel, OwnedModel


# 共享业务数据，包含 ID 和审计字段。
class Category(BaseModel, table=True):
    name: str = Field(max_length=120)


# 私有业务数据，额外包含 owner_id，支持 Repository 自动归属过滤。
class Document(OwnedModel, table=True):
    title: str = Field(max_length=120)
```

这些基类本身不创建表：

| 字段 | 类型 | 行为 |
|---|---|---|
| `id` | 可选整数主键 | 插入后由数据库生成 |
| `created_by` | 字符串 / NULL | 首次写入时的服务器身份 ID，之后不可修改 |
| `updated_by` | 字符串 / NULL | 最近一次写入身份 ID |
| `created_at` | UTC datetime | 首次写入时间，之后不可修改 |
| `updated_at` | UTC datetime | 修改时自动更新 |
| `owner_id` | 字符串 / NULL | 仅 OwnedModel；创建时的归属，普通 CRUD 不允许转移 |

匿名模式下操作人可以为 NULL；开启认证后，HTTP Session 自动带上验证后的身份。审计字段始终工作，不依赖归属开关。时间使用带时区的 UTC datetime，SQLite / MySQL 返回的无时区数据库值也会恢复为 UTC；按时间筛选可传带时区的 datetime 或 ISO 字符串，例如 `{"created_at": {"gte": "2026-01-01T00:00:00Z"}}`。

自定义主键可在基类子类中覆盖 id；已有其他主键的模型，也可以从 `rapidkit.models` 组合 `AuditFields` 和 `OwnershipFields`，例如示例回执仍以 `order_id` 为主键。系统用户、角色等基础设施表沿用自己的结构；任务队列仅增加 owner_id，保留原有浮点创建时间。

### 开启归属控制

在已启用本地用户管理的基础上配置并重启 API：

```dotenv
RAPIDKIT_AUTH_ENABLED=true
RAPIDKIT_USERS_ENABLED=true
RAPIDKIT_OWNERSHIP_ENABLED=true
```

仍需配置之前的 JWT 随机密钥和 users 依赖。归属控制默认关闭，非法开关组合会报错。可以独立于角色权限开关启用；同时启用时需要满足接口权限和数据归属两种条件。

| 身份 | OwnedModel 的 Repository 访问范围 |
|---|---|
| 普通用户 | `owner_id == 当前用户ID` |
| 超级管理员 | 所有归属，包括历史 owner_id 为 NULL 的行 |
| 开启归属但 Session 缺少身份 | 抛出 DataAccessError，拒绝访问 |
| 可信后台系统上下文 | 显式绕过归属范围，以 system 记录审计身份 |

`get/get(dict)/find/find_one/count/exists/page/update/delete/update_many` 都会在用户条件外再加一层 AND 归属条件。用户提供 OR、筛选其他 owner_id 或设置 `allow_all=True`，都不能扩大范围；allow_all 仅允许省略用户筛选条件。查不到自己的记录时返回 None / 空列表 / 0，示例详情接口据此返回 404，不透露记录是否属于其他人。

新增及批量新增自动设置 owner_id；创建人、更新人、时间和 owner_id 不能通过字典写入。传入模型对象时，新增审计字段及归属也由服务器覆盖。普通更新、批量更新自动写入 updated_by / updated_at；不允许通过修改模型对象更改归属、创建人、创建时间或审计模型的主键。管理员更新其他人的数据时，owner_id / created_by 保持不变，updated_by 记录管理员。

### HTTP、脚本和后台任务

HTTP 使用已有的 Session 依赖即可，无需自己拼接用户 ID：

```python
from typing import Annotated
from fastapi import Depends
from sqlmodel.ext.asyncio.session import AsyncSession
from rapidkit import Repository
from rapidkit.api import get_session


@app.post("/documents")
async def add_document(
    data: DocumentCreate, session: Annotated[AsyncSession, Depends(get_session)]
):
    async with session.begin():
        return await Repository(Document, session).add(data.model_dump())
```

程序内部脚本需显式提供服务器认可的身份上下文：

```python
from rapidkit import DataContext, Repository

access = DataContext(
    actor_id=user.id,
    is_admin=user.is_superuser,
    ownership_enabled=True,
)
async with database.transaction(context=access) as session:
    documents = await Repository(Document, session).find()
```

DataContext 是可信服务器代码的能力接口，不应从客户端 JSON 构造，也不应把 Token 自带的管理员字段复制进去。HTTP 只使用数据库验证后的超级管理员状态。每个 Session 固定一个身份，不要跨请求或跨用户共享 Session。

后台处理器使用 `async with context.transaction() as session`：它建立显式的 system 上下文，审计人是 `system`，新产生的归属数据使用数据库任务记录中保存的提交人 ID。它不继承已经结束的 HTTP Session，也不从任务 payload 接收管理员身份。示例商品是共享目录；订单、任务和回执会按当前用户隔离。`GET /orders` 的分页总数也按归属统计。

### 控制边界与已有数据迁移

归属隔离在 Repository 实现，**不是数据库 RLS**。直接 `Session.get`、`session.exec(select(...))`、ORM 批量 SQL、Core SQL 和数据库连接不自动加归属条件；这些是可信后台代码的底层接口。对外业务读写优先使用 Repository。手写查询需显式应用范围，例如：

```python
from sqlmodel import select
from rapidkit.ownership import scoped_condition

statement = select(Document).where(scoped_condition(Document, session, Document.title == "Example"))
documents = (await session.exec(statement)).all()
```

RapidKit Session 的 ORM flush 还会维护审计并拒绝直接修改外人归属对象，但这不替代查询过滤，也不覆盖原生批量 DML。手写批量 SQL 的归属、审计及关联对象归属一致性需要调用方明确处理。审计和 ORM 防护仅适用于 Database 创建的 ManagedSession。归属模型的 `delete(model)` 为保证 DELETE 自身带归属条件，也使用批量删除路径，不触发逐对象 mapper 事件或 ORM 级联。

此版不提供部门、团队、共享、归属转移或多租户策略。基础审计字段记录当前行的创建与最近更新信息，不是完整的历史版本日志。

```powershell
uv run alembic upgrade head
```

迁移 `0003` 为现有商品、订单、回执补齐审计字段，并为订单、回执和任务添加归属列与索引。历史时间填为迁移执行时间，历史创建人和归属保持 NULL，不猜测真实创建人。开启归属后，这些无归属历史数据仅超级管理员可见；如需分配，需由可信维护流程明确核对后回填。关闭开关不会清空归属和审计数据，也不会删除表字段。新项目采用基类后，应通过 Alembic 生成并审查对应迁移。

## 可选模块化管理网页

管理网页默认关闭。开启时要求已启用本地用户管理及其 JWT 配置：

```dotenv
RAPIDKIT_AUTH_ENABLED=true
RAPIDKIT_USERS_ENABLED=true
RAPIDKIT_ADMIN_ENABLED=true
# 可选：沿用后端的角色权限与归属设置
RAPIDKIT_PERMISSIONS_ENABLED=true
RAPIDKIT_OWNERSHIP_ENABLED=true
```

配置之前生成的 JWT 随机密钥后，启动：

```powershell
uv sync --extra users
uv run alembic upgrade head
# 尚未创建管理员时执行；已有账号可跳过。
uv run rapidkit create-admin --username admin
uv run uvicorn app.main:app --reload
```

访问 **http://127.0.0.1:8000/admin**。关闭开关时不注册 `/admin`、管理页配置接口和静态资源路由，也不改变现有 API。页面文件包含在 wheel 中，不需要 Node、前端构建步骤或外部 CDN。

### 内置页面

| 页面 | 功能 |
|---|---|
| 运行概览 | 当前可访问模块的实时记录数量、模块入口和功能开关状态 |
| 用户管理 | 新建、编辑、停用、重置密码、删除及分配角色；仅超级管理员 |
| 角色管理 | 创建、编辑、删除角色，勾选或输入自定义权限代码；仅超级管理员 |
| 权限目录 | 查看内置及已注册模块的权限代码；仅超级管理员 |
| 商品管理 | 分页查看、新增、编辑、删除商品；由示例应用注册 |
| 订单管理 | 分页查看、创建订单、查看审计信息及后台回执；由示例应用注册 |
| 后台任务 | 分页、按状态筛选、查看任务详情；由示例应用注册 |
| 个人设置 | 查看账号信息和角色，校验原密码后修改密码 |

用户和角色页面由核心包注册，业务页面在 `app/admin.py` 中单独注册。只使用核心 `create_app()` 的新项目不会凭空出现商品等业务页面。未启用角色权限时不显示角色及权限目录；用户管理 API 仍只允许超级管理员访问。

菜单和写入按钮根据服务器返回的当前权限显示。所有真实读写均调用已有的受保护 API，继续执行账号状态、RBAC 与 Repository 归属检查；隐藏按钮不作为安全边界。表格搜索只覆盖当前页，分页总数来自服务器；任务状态筛选由服务器处理。订单和任务页也遵循当前账号的归属范围。

页面 Token 仅保存在内存，不写入 localStorage、sessionStorage 或 Cookie；刷新页面需要重新登录。退出登录会清除当前页面中的 Token，已复制到其他位置的 Token 仍按后端有效期及凭据版本规则处理。密码修改或登录过期时会返回登录页。后台任务仍需另开 Worker 进程执行，网页不自动启动 Worker。

### 注册新的页面模块

后端通过结构化配置描述模块，前端复用独立的资源页面，不需要修改导航代码：

```python
from rapidkit.admin import AdminModule, register_admin_module

# app 已通过 create_app() 创建；先注册自己的业务 API。
if app.state.settings.admin_enabled:
    register_admin_module(
        app,
        AdminModule(
            key="documents",
            title="文档管理",
            description="维护当前账号有权访问的文档",
            endpoint="/documents",
            read_permission="documents:read",
            write_permission="documents:write",
            can_create=True,
            can_edit=True,
            can_delete=True,
            edit_method="PATCH",
            columns=[
                {"key": "id", "label": "编号", "format": "id"},
                {"key": "title", "label": "标题"},
                {"key": "updated_at", "label": "更新时间", "format": "datetime"},
            ],
            fields=[{"key": "title", "label": "标题", "max_length": 120}],
        ),
    )
```

资源 API 使用现有约定：`GET /documents?offset=0&limit=20` 返回 `{items,total,offset,limit}`，列表行包含 id；`POST /documents` 新建，`PATCH/PUT /documents/{id}` 更新，`DELETE /documents/{id}` 删除。注册配置不会自动生成或授权 API，业务接口仍须声明自己的权限和归属策略。跨域地址、重复模块 key、未知配置字段会被拒绝。

`AdminColumn` 支持 text、id、money（整数分）、datetime、boolean、status 格式；`AdminField` 支持 text、number、password、boolean、textarea、permissions 类型，以及 required、minimum/maximum、min_length/max_length、create_only/edit_only 和 help。`admin_only=True` 可将模块限定为超级管理员，`item_label` 指定新建、编辑按钮使用的记录名称。前端的登录、概览、用户、角色、通用资源列表和个人设置采用独立 ES 模块，主题变量在 `admin/static/theme.css` 中。

业务详情操作通过 `AdminModule.detail_actions` 配置，核心页面不包含订单回执等业务地址。例如：

```python
AdminModule(
    key="documents", title="文档管理", item_label="文档", endpoint="/documents",
    detail_actions=[{
        "label": "查看摘要",
        "path": "/documents/{id}/summary",
        "permission": "documents:summary",
        "not_found_message": "摘要尚未生成。",
    }],
)
```

按钮通过 GET 请求同源路径并展示 JSON；`{id}` 自动替换为编码后的记录 ID。`permission` 控制按钮可见性，业务 API 仍须自行检查权限。商品、订单及任务菜单均由 `app/admin.py` 注册；仅使用核心包不会出现这些示例菜单。

### 开发验证

后端测试继续使用 `uv run pytest -q`。运行时不需要 Node；前端开发者可安装测试依赖：

```powershell
npm.cmd ci --ignore-scripts --no-audit --no-fund
```

在仓库根目录启动可丢弃的本地预览，按提示设置测试密码：

```powershell
uv run python -m script.private.admin_preview
```

它使用临时 SQLite、临时 JWT 密钥和示例账号 admin / reader，退出后清理数据，不修改项目数据库或 `.env`。另开终端运行 `uv run python -m script.private.admin_ui_test`，输入同一个预览密码，可执行连接真实本地 API 的 jsdom 页面交互测试。该测试会修改临时示例数据和管理员密码，仅用于这个可丢弃预览。重新测试前应重启预览。

DOM 测试覆盖表单、导航、真实 API 操作、权限、归属和凭据清理，但不验证真实浏览器的 CSS 布局、CSP 执行或移动端视觉效果；发布到实际环境前应在目标浏览器检查这些项目。

## 定义后台任务

在 `app/tasks.py` 中注册异步处理器，使用 `enqueue` 在业务事务中入队：

```python
from rapidkit.tasks import TaskContext, TaskRegistry, enqueue

registry = TaskRegistry()


@registry.task("example.process")
async def process(context: TaskContext, payload: dict) -> dict:
    async with context.transaction() as session:
        # 根据业务唯一键检查并写入，确保重复执行安全
        ...
    return {"processed": True}


# 在已有业务事务中：
# await enqueue(session, "example.process", {"id": 1}, max_attempts=3)
```

任务直接写入业务数据库，无需“提交数据库后再发送到消息队列”，也无需独立 Outbox 转发程序。仅处理器执行成功后标记成功。

- 状态流转：`queued → running → succeeded`；失败后延迟重试，耗尽次数为 `failed`。
- 重试延迟按 `2 ** attempts` 秒增长，最大 300 秒；默认总计尝试 3 次。
- Worker 使用条件更新竞争任务，领取时增加尝试次数，租约令牌防止旧 Worker 覆盖新 Worker 的确认结果。
- Worker 崩溃后，租约到期可重新领取；最后一次执行崩溃则到期标记失败。
- **至少一次执行**：崩溃可能发生在业务副作用完成、任务确认之前，处理器必须幂等；示例回执通过 `order_id` 主键去重。
- 默认执行超时 60 秒、租约 90 秒。超时依赖协程配合取消；不应阻塞事件循环或吞掉取消异常。CPU 密集任务需要独立进程方案。
- 第一版没有租约心跳、定时任务、任务管理后台或手动重投接口；重试错误记录在数据库 `last_error` 和 Worker 日志中。
- SQLite 适合本地与小规模使用，存在单写者限制；这一版不是高吞吐分布式队列。

## 数据迁移

新增模型后在 `app/models.py` 中定义或导入，再生成并审查迁移：

```powershell
uv run alembic revision --autogenerate -m add_feature
uv run alembic upgrade head
uv run alembic check
```

应用启动不执行 `create_all`，也不自动修改表结构。

### 按数据库类型配置连接

支持 `sqlite`、`postgresql`（也可写 `postgres`）、`mysql`。配置会自动选择异步驱动，并生成 `settings.database_url`；API、Worker 和 Alembic 共用该逻辑。

| 配置项 | 说明 |
|---|---|
| `RAPIDKIT_DB_TYPE` | 默认 `sqlite` |
| `RAPIDKIT_DB_NAME` | SQLite 文件路径或 `:memory:`；网络数据库的库名 |
| `RAPIDKIT_DB_HOST` | 默认 `localhost`，SQLite 不使用 |
| `RAPIDKIT_DB_PORT` | 未填写时 PostgreSQL 使用 5432，MySQL 使用 3306 |
| `RAPIDKIT_DB_USERNAME` | PostgreSQL / MySQL 必填 |
| `RAPIDKIT_DB_PASSWORD` | 可选，填写原始密码，自动处理特殊字符 |
| `RAPIDKIT_DB_QUERY` | 可选，JSON 格式的 URL 查询参数，值为字符串或字符串列表 |
| `RAPIDKIT_DATABASE_URL` | 可选，非空时优先使用完整 URL，忽略分项连接配置 |

未提供任何数据库配置时，仍使用 `sqlite+aiosqlite:///./rapidkit.db`。网络数据库必须填写库名和用户名。SQLite 只使用 `DB_NAME` 和 `DB_QUERY`，不使用主机、端口与凭据。SQLite 文件的父目录需要事先存在。

例如 PostgreSQL 的 `.env`：

```dotenv
RAPIDKIT_DB_TYPE=postgresql
RAPIDKIT_DB_HOST=127.0.0.1
RAPIDKIT_DB_PORT=5432
RAPIDKIT_DB_NAME=my_app
RAPIDKIT_DB_USERNAME=app
RAPIDKIT_DB_PASSWORD='p@ss:/word#123'
```

安装相应的驱动后执行迁移：

```powershell
uv sync --extra postgres
uv run alembic upgrade head
```

MySQL 使用 `uv sync --extra mysql`，对应 `.env`：

```dotenv
RAPIDKIT_DB_TYPE=mysql
RAPIDKIT_DB_HOST=127.0.0.1
RAPIDKIT_DB_PORT=3306
RAPIDKIT_DB_NAME=my_app
RAPIDKIT_DB_USERNAME=app
RAPIDKIT_DB_PASSWORD='p@ss:/word#123'
RAPIDKIT_DB_QUERY='{"charset":"utf8mb4"}'
```

Python 中也可直接配置：

```python
from rapidkit import Settings, create_app

settings = Settings(
    db_type="postgresql",
    db_host="localhost",
    db_name="my_app",
    db_username="app",
    db_password="p@ss:/word#123",
)
app = create_app(settings)
```

密码不需要手动 URL 编码。底层使用 [SQLAlchemy URL.create](https://docs.sqlalchemy.org/en/20/core/engines.html#creating-urls-programmatically) 构造连接串。完整 URL 会包含凭据，因此不会出现在 Settings 的 repr 和 model_dump 中；直接访问 `settings.database_url` 可取得实际连接串。

设置了完整 `RAPIDKIT_DATABASE_URL` 时，切换到分项配置前需先删除或清空该变量。API 和 Worker 必须使用同一数据库配置。网络数据库已覆盖 URL 转换及离线迁移 SQL 生成测试，但尚未连接真实 PostgreSQL / MySQL 验证迁移和业务链路。

### 连接池

API 和 Worker 使用 SQLAlchemy 的异步连接池 `AsyncAdaptedQueuePool`，通过 `.env` 配置：

```dotenv
RAPIDKIT_DB_POOL_ENABLED=true
RAPIDKIT_DB_POOL_SIZE=5
RAPIDKIT_DB_POOL_MAX_OVERFLOW=10
RAPIDKIT_DB_POOL_TIMEOUT=30
RAPIDKIT_DB_POOL_RECYCLE=1800
RAPIDKIT_DB_POOL_PRE_PING=true
RAPIDKIT_DB_POOL_USE_LIFO=true
```

| 配置项（`RAPIDKIT_` 前缀） | 默认值 | 含义 |
|---|---|---|
| `DB_POOL_ENABLED` | `true` | `false` 使用 `NullPool`，每次打开并关闭连接 |
| `DB_POOL_SIZE` | `5` | 池中可保留的连接数，至少 1；按需创建，不预先建满 |
| `DB_POOL_MAX_OVERFLOW` | `10` | 临时溢出连接数，至少 0；设为 0 可禁止溢出 |
| `DB_POOL_TIMEOUT` | `30` | 池满后等待空闲连接的秒数，超时抛出 SQLAlchemy `TimeoutError` |
| `DB_POOL_RECYCLE` | `1800` | 连接使用年限，秒；下次取用时重建，`-1` 禁用回收 |
| `DB_POOL_PRE_PING` | `true` | 取用复用连接前检测存活，失效时重建 |
| `DB_POOL_USE_LIFO` | `true` | 优先复用最近归还的连接 |

`POOL_TIMEOUT` 是等待池连接的时间，不是建立数据库连接或执行 SQL 的超时。回收不会中断正在执行的事务；存活检查也不会自动重试执行中断开的业务事务。Session 退出会归还连接，未提交事务回滚；API 生命周期结束、Worker 退出时释放连接池中的空闲连接。`dispose()` 不会强制关闭仍在借用的连接，应先让业务任务结束。

连接池按进程独立：单个进程最大并发连接数为 `SIZE + MAX_OVERFLOW`；默认最多 15。部署多个 API / Worker 进程时，需要合计各自上限，并为迁移和其他客户端留出连接空间。

Python 中可以通过 Settings 配置，或者直接创建数据库对象：

```python
from rapidkit import Database, Settings

settings = Settings(db_pool_size=10, db_pool_max_overflow=5, db_pool_timeout=10)
database = Database.from_settings(settings)

# 也可直接传 URL 和连接池参数：
# database = Database(url, pool_size=10, max_overflow=5, pool_timeout=10)
print(database.pool_status())
```

SQLite 文件数据库同样使用异步队列池，但增加连接不会解除 SQLite 的单写者限制。SQLite 内存数据库（包括 `mode=memory` URI）自动使用 `StaticPool` 保留单连接，忽略队列大小、回收和存活检查配置，拒绝关闭连接池；适合顺序执行的测试，不应并发共享该连接上的事务。独立 API / Worker 进程之间也不能共享私有内存数据库。

Alembic 迁移命令使用 `NullPool`，完成后关闭连接，不保留应用连接池。策略参考 [SQLAlchemy 连接池文档](https://docs.sqlalchemy.org/en/20/core/pooling.html)。当前连接池行为在 SQLite 上实测，未连接真实 PostgreSQL / MySQL 服务验证。

## 生成新项目

```powershell
uv run rapidkit new ./my-project
```

生成包含应用入口、配置示例、任务注册入口、迁移环境及启动说明的最小项目；非空目录会被拒绝，避免覆盖文件。完整订单示例保留在当前仓库。

对外接入按 PyPI 发布流程说明。以发行名 `rapidkit-orm`、版本 `0.1.1` 为例，发布后可以在 Linux Bash 中执行：

```bash
uvx --from 'rapidkit-orm==0.1.1' rapidkit new ./my-service
cd ./my-service
uv add 'rapidkit-orm[users]==0.1.1'
cp .env.example .env
```

完整流程见 [中文接入指南](docs/INTEGRATION.zh-CN.md)。这里的包名和版本需与实际发布一致；从源码开发环境生成时，仍会写入本地 editable 来源，转为 PyPI 接入前应移除该本地来源配置。

```powershell
uv build
```

## 目录

```text
src/rapidkit/       可复用核心包
  application.py   应用工厂、日志、健康检查、业务异常
  auth.py          可选 JWT 认证、身份依赖、Token 签发
  permissions.py   角色权限检查、权限装饰器和依赖
  users/           用户与角色模型、密码服务、管理 API
  admin/           可选管理页注册、路由与模块化静态资源
  config.py        环境配置与校验
  db.py            数据库、连接池、Session、事务
  repository.py    字典增删改查、分页、排序
  models.py        审计字段、BaseModel、OwnedModel、UTC 类型
  ownership.py     身份上下文、归属条件和 ORM 审计
  filters.py       嵌套条件与操作符解析
  api.py           Session 依赖、分页结构
  tasks.py         持久化任务队列与 Worker
  migrations.py    通用异步 Alembic 环境
  cli.py           新项目生成与 Worker 命令
app/               示例模型、Schema、Service、接口、任务
migrations/        已提供的初始迁移与版本模板
tests/             API、事务、并发库存、任务、迁移与脚手架测试
```

## 验证与当前范围

```powershell
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

这是供新项目扩展的第一版底座。示例提供可选 JWT、本地用户管理、角色权限、Repository 数据归属控制及模块化管理网页；多租户和缓存由项目按需扩展。数据库队列需要定期归档历史任务；当前订单引用任务记录，清理时需保留引用或先调整归档策略。

设计参考：[SQLAlchemy Session](https://docs.sqlalchemy.org/en/20/orm/session_basics.html)、[Alembic 异步迁移](https://alembic.sqlalchemy.org/en/latest/cookbook.html#using-asyncio-with-alembic)。
