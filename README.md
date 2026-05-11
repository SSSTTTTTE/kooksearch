# KOOK Search

KOOK Search 是一个用于抓取 KOOK 趣味单素材、管理抓取任务并生成 AI 分析报告的小型 FastAPI 应用。项目包含用户登录、KOOK 登录态绑定、服务器搜索、任务队列、素材下载、ZIP 导出和百炼兼容接口分析能力。

## 功能概览

- 网站账号登录和会话管理
- KOOK 手动授权、扫码绑定状态轮询、健康检查和注销
- 按服务器 ID、频道 ID 或发现页关键词创建抓取任务
- 抓取结果按 KOOK 帖子 `create_time` 从新到旧排序
- 素材按用户和任务隔离存储，并支持 ZIP 导出
- 使用阿里云百炼兼容接口对已下载图片生成玩法分析报告
- Pytest 单测和 Playwright E2E 测试覆盖主要安全边界

## 安全与脱敏

仓库不会提交以下本地数据：

- `.env` 和其他本地环境变量文件
- SQLite 数据库、浏览器 profile、下载素材和 ZIP 导出
- Playwright 截图、测试报告、虚拟环境和 `node_modules`
- KOOK `authorization`、Cookie、CSRF、PHPSESSID 等登录凭证
- 百炼或其他第三方 API Key

请只把真实密钥放在本地 `.env` 或服务器环境变量中，不要写入代码、文档、Issue、PR 或日志。

## 本地运行

1. 创建环境文件：

```bash
cp .env.example .env
```

2. 修改 `.env` 中的密钥和管理员账号：

```env
SESSION_SECRET=replace-with-a-long-random-value
ADMIN_EMAIL=admin@example.com
ADMIN_PASSWORD=replace-before-deploy
```

3. 安装 Python 依赖：

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

4. 启动服务：

```bash
uvicorn app.main:app --host 0.0.0.0 --port 3001
```

打开 `http://127.0.0.1:3001`，使用 `.env` 里的管理员账号登录。

## Docker 运行

```bash
cp .env.example .env
docker compose up -d --build
```

默认映射到 `127.0.0.1:3001`。生产部署时请改强 `SESSION_SECRET` 和 `ADMIN_PASSWORD`，并按需要调整 `HOST_BIND`、`HOST_PORT` 和 `PYTHON_IMAGE`。

## AI 分析

AI 分析使用百炼兼容 OpenAI Chat Completions 的接口。API Key 由用户在页面中提交，仅用于当前请求校验和分析，不应提交到仓库。

## 测试

运行后端测试：

```bash
pytest
```

运行 E2E 测试：

```bash
npm install
npm run test:e2e
```

E2E 测试需要本地服务可访问，并会把截图和报告写入已忽略的本地产物目录。

## 项目结构

```text
app/                 FastAPI 应用、模板、静态样式和业务服务
tests/               Pytest 后端测试
tests/e2e/           Playwright E2E 测试
scripts/             本地验收和调试脚本
kook_fun_order_scraper.py  早期命令行抓取脚本
KOOK_FUN_ORDER_*.md  需求、部署和抓取流程记录
```

## 部署提醒

- 生产环境必须设置强管理员密码和随机 `SESSION_SECRET`。
- 不要在前端、下载包、日志或错误响应中展示 KOOK 登录态。
- KOOK API 调用需要限速，遇到 `401` 应要求用户重新绑定，遇到 `429` 应退避重试。
- 真实 KOOK 扫码、发现页搜索和抓取行为依赖账号状态，部署前需要使用真实账号做人工联调。
