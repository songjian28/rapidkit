# RapidKit 发布与迭代维护

本文用于维护者，命令使用 Linux Bash。使用者接入流程见 [接入指南](INTEGRATION.zh-CN.md)。

## 当前发布信息

| 字段 | 内容 |
|---|---|
| 首选 PyPI 发行名 | `rapidkit` |
| 名称不可用时的备选 | `rapidkit-orm`，需改名并重新构建，不能只重命名 wheel 文件 |
| Python 导入名 / CLI 名 | `rapidkit` |
| 首个版本 | `0.1.0` |
| 作者 | `songjian` |
| 许可证 | MIT，见根目录 LICENSE |
| Python | >=3.12；CI 配置覆盖 3.12、3.13、3.14 |
| 代码仓库 | 待确定；没有写入虚构的项目 URL |
| 发布状态 | 本地构建与验证不代表已上传；以 PyPI 上传结果及项目页面为准 |

PyPI JSON 查询返回 404 只能说明未查到现有公开项目，不能预先保证名称可注册。正式上传可能因为名称保留或其他注册规则被拒绝。若需要改为 `rapidkit-orm`，同步修改 pyproject 的发行名、核心 `__version__` 元数据查询名、生成器中的发行依赖名、文档和相关检查；导入语句及 CLI 仍可保持 `rapidkit`。完成后重新锁定、构建和安装验证。

## 已提供的维护文件

- `pyproject.toml`：发行元数据、运行依赖、extras 和发布工具依赖。
- `docs/PYPI_README.md`：PyPI 项目页描述，内容独立于源码目录，没有不可点击的相对文档链接。
- `CHANGELOG.md`：版本变化和兼容性说明。
- `scripts/release.py`：元数据、归档内容、SHA-256 和独立安装检查；不读取凭据，也不上传。
- `.github/workflows/ci.yml`：Python 测试、前端 DOM 检查、打包和安装验证。
- `.github/workflows/release.yml`：TestPyPI / PyPI 可信发布。
- `.github/dependabot.yml`：Python、npm 和 Actions 依赖更新提案。
- `CONTRIBUTING.md`：贡献及维护约定。

## 首次本地准备

在源码根目录执行：

```bash
uv sync --locked --group release
uv run python scripts/release.py check
uv run pytest -q
npm ci
npm run test:resource
```

`uv.lock` 固定开发、测试和发布工具依赖；面向下游的兼容范围仍由 pyproject 中的 dependencies 决定。CI 会验证多个 Python 版本，配置矩阵不代表本机已运行全部版本。

构建元数据显式使用 Core Metadata 2.4，以兼容当前锁定的 Twine 检查工具；升级构建工具时应保留构建、渲染与上传工具之间的兼容性检查。

## 构建与验包

为每个版本使用独立产物目录，避免把旧版本一起上传：

```bash
release_dir="dist/release-0.1.0"
uv build --out-dir "$release_dir"
uv run twine check --strict "$release_dir"/*
uv run python scripts/release.py artifacts --dist "$release_dir" --output release-report.json
uv run python scripts/release.py smoke --dist "$release_dir"
```

检查器要求目录中恰好一份 wheel 和一份 sdist，并检查：

1. 发行名、版本、许可证与元数据一致。
2. wheel 包含许可证、指南、示例和全部管理页静态资源。
3. wheel 不包含示例 app、测试或业务迁移。
4. 归档不包含 `.env`、数据库、缓存目录、私有预览脚本或典型凭据文件。
5. 在临时虚拟环境中安装实际 wheel，检查导入、生成器、健康检查和可选管理页。

sdist 保留公开示例、测试和迁移，方便贡献者复现；wheel 只分发核心运行包及附带文档。检查不会扫描任意文本中的所有秘密，提交前仍需确认公开文件内容适合发布。

`release-report.json` 包含文件名、大小、SHA-256 和 `uploaded: false`，表示“本地待发布产物”。它不会自动变成上传凭证；发布完成后应保留发布日志及 PyPI 返回的文件记录。

## 仓库尚未确定时：本地发布

可以先使用本机交互输入的 PyPI API Token 发布，不要求先创建 GitHub 仓库。不要把 Token 写入项目文件、命令参数或聊天。

先在 [PyPI 账户设置](https://pypi.org/manage/account/) 完成账号验证及需要的认证设置，并创建可用于首次创建项目的 API Token。首次项目发布成功后，再为后续本地发布建立项目范围的 Token，或切换可信发布。

### 先上传 TestPyPI

[TestPyPI](https://test.pypi.org/) 与 PyPI 是两个独立服务，需要分别配置账号和凭据。验证本地构建后执行：

```bash
read -r -s -p 'TestPyPI API Token: ' UV_PUBLISH_TOKEN
printf '\n'
export UV_PUBLISH_TOKEN
uv publish --publish-url https://test.pypi.org/legacy/ "$release_dir"/*.whl "$release_dir"/*.tar.gz
unset UV_PUBLISH_TOKEN
```

### 上传正式 PyPI

确认同一批次产物已验证，使用正式 PyPI Token：

```bash
read -r -s -p 'PyPI API Token: ' UV_PUBLISH_TOKEN
printf '\n'
export UV_PUBLISH_TOKEN
uv publish "$release_dir"/*.whl "$release_dir"/*.tar.gz
unset UV_PUBLISH_TOKEN
```

上传命令执行成功后，核对项目页面和文件 SHA-256。不要用旧环境中的导入成功来判断发布成功，应在独立目录重新从 PyPI 安装发行版本验证。

```bash
uvx --from 'rapidkit==0.1.0' rapidkit --version
```

## 仓库确定后：GitHub Actions 可信发布

PyPI 官方支持通过 GitHub Actions OIDC 进行 Trusted Publishing，无需在仓库中保存长期 PyPI Token。首次项目可使用 pending publisher。配置步骤依据 [创建可信发布项目](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/) 和 [可信发布工作流说明](https://docs.pypi.org/trusted-publishers/using-a-publisher/)。

### 1. 设置仓库与项目链接

代码仓库确定后，在 pyproject 加入真实链接，例如：

```toml
[project.urls]
Source = "https://github.com/实际账号/实际仓库"
Issues = "https://github.com/实际账号/实际仓库/issues"
Changelog = "https://github.com/实际账号/实际仓库/blob/main/CHANGELOG.md"
```

替换示意链接后再提交。当前目录还没有初始化 Git 仓库，可在确定发布内容后执行 `git init`，再添加你自己的远端；不要提交本地数据库、虚拟环境或凭据。

### 2. 在 GitHub 创建环境

为仓库创建 `testpypi` 和 `pypi` 两个 GitHub Environments。可以为正式环境配置维护者审批和标签规则，以符合团队自己的发布流程。

### 3. 在 PyPI / TestPyPI 配置发布者

首次项目分别进入：

- PyPI：`https://pypi.org/manage/account/publishing/`
- TestPyPI：`https://test.pypi.org/manage/account/publishing/`

填写：

| 配置项 | 值 |
|---|---|
| PyPI Project Name | `rapidkit`，若改名则使用实际发行名 |
| Repository owner | 实际 GitHub 用户或组织 |
| Repository name | 实际仓库名 |
| Workflow name | `release.yml`，不是工作流显示名 Release |
| Environment name | 正式 PyPI 填 `pypi`，TestPyPI 填 `testpypi` |

项目已存在时，从项目管理页添加 Trusted Publisher。填写的 owner、repo、workflow 和 environment 必须与工作流一致。发布任务已单独授予 `id-token: write`，测试和构建任务没有上传授权。

### 4. 首先验证 TestPyPI

把工作流提交到默认分支后，打开 GitHub Actions → Release → Run workflow，选择要验证的 ref，target 选 `testpypi`。

工作流先运行 CI，构建、检查并保存产物，再把同一份已验证文件交给发布任务。发布报告作为独立 artifact 保存，不会误传给 PyPI。这个远程流程需仓库和发布者配置完成后才能实际验证。

### 5. 正式发布

先确保 `pyproject.toml`、CHANGELOG 和文档对应目标版本，并且这些变更已经提交：

```bash
git tag -a v0.1.0 -m 'Release 0.1.0'
git push origin v0.1.0
```

推送 `v*` 标签会触发正式 PyPI 发布；工作流核对标签必须等于 `v` 加 pyproject.version。也可手动选择已存在的版本标签并把 target 设为 `pypi`。正式发布不允许从普通分支手动触发上传。

## 后续版本迭代

版本以 `pyproject.toml` 的 `project.version` 为唯一发行版本来源。`rapidkit.__version__` 和 `rapidkit --version` 从安装后的发行元数据读取，不再维护另一份版本字符串。

### 修改和验证

1. 从当前稳定分支建立功能分支，修改代码并补充必要的行为测试。
2. 在 `CHANGELOG.md` 的 Unreleased 中记录影响使用者的变化。
3. 公开接口、配置和管理模块变化同步更新中文指南；迁移变化写出升级步骤。
4. 提交 PR，由 CI 验证；依赖更新也按 PR 处理，不自动合并。

### 准备新版本

```bash
uv version --bump patch
uv lock
uv sync --locked --group release
```

按变化选择 patch / minor / major。当前 0.x 版本的兼容变化也应清楚记录；有破坏性变化时提高 minor 并提供迁移说明。预发布可显式设置版本，如 `uv version 0.2.0rc1`。

随后：

- 把 Unreleased 条目移到新版本标题，并在实际发布时填写日期。
- 更新 PyPI 描述与接入指南中的发行版本示例。
- 检查依赖上下限；生成器会根据当前安装版本生成对应的依赖范围。
- 重新执行测试、构建、twine 和独立安装验证。
- 提交版本变更，再推送匹配的标签。不要在未提交的工作区直接打发布标签。

### 失败或回滚

已发布文件不能通过重新上传同版本文件来覆盖。修复错误后发布新版本。存在严重缺陷时可在 PyPI 管理页面按需 yank 该版本，并在 CHANGELOG 记录原因；是否回退数据库迁移由业务项目审查决定，不随 Python 包回退自动执行。

如果上传只完成了一部分文件，先核对线上文件和 SHA-256，再决定只补传缺失文件；不要把重新构建后内容不同的文件当作同一个已发布文件重传。

## 本次正式上传前仍需完成

- PyPI 账号及正式 Token，或确定仓库后配置 Trusted Publisher。
- 若采用 GitHub 发布：建立仓库、添加真实项目 URL、提交工作流并配置环境。
- 在目标发布入口确认发行名可用。
- 实际上传后核对 PyPI 页面与从索引全新安装结果。

构建、验包与干运行不会替代这些步骤，也不会自动公开你的项目。
