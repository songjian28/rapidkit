# 开发与维护约定

项目采用 MIT 许可证。发行作者为 songjian；代码仓库地址确定后再补充公开链接。

## 开发环境

Linux Bash，Python 3.12+，已安装 uv。前端 DOM 验证使用 Node 24。

```bash
uv sync --locked --group release
npm ci
uv run pytest -q
npm run test:resource
```

核心位于 `src/rapidkit`，`app` 为示例。保持 `app → rapidkit` 的单向依赖；核心不能导入示例。新功能应默认保持现有使用方式，可选能力需保留关闭路径。

## 代码变化

- 在业务边界管理事务，Repository 不自行 commit。
- 新的读取、计数、更新和删除路径需考虑权限及归属限制。
- 任务处理器应说明幂等性，不能假定只执行一次。
- 文档示例需要可验证；公开 API 或配置变化同步更新指南和 CHANGELOG。
- 行为变更添加有意义的测试；纯文案修改通常只需检查示例和链接。
- 不把真实 Token、用户密码、数据库文件或私有预览脚本提交到仓库。

Ruff 已提供配置；修改 Python 文件时可针对改动文件使用 `uv run ruff format <文件>`。不要为修复单个功能顺带重排整仓库文件。

## 依赖更新

Dependabot 定期提出 uv、npm 和 GitHub Actions 更新。检查变更说明，运行 CI 后再合并；不配置自动合并。新增运行依赖先评估是否应放到 optional-dependencies，保持基础安装轻量。

## 发布

按 [发布与迭代指南](docs/RELEASING.zh-CN.md) 执行。版本来源为 pyproject.toml；CHANGELOG 与安装文档保持同步。正式 PyPI 发布使用匹配的版本标签和已验证产物。
