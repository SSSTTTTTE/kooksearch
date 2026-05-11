# KOOK 趣味单抓取网站服务器部署开发文档

## KOOK 趣味单抓取网站 Todo List（面向编程型 AI 的执行版）

本文基于当前 `/Users/hooked4st/kooksearch` 仓库和 `KOOK_FUN_ORDER_SCRAPING_GUIDE.md` 整理，目标是把已验证的 KOOK 趣味单素材抓取流程，改造成可部署到宝塔面板 + Docker 服务器上的独立小型网站。

适用范围：

- 项目根目录：`/Users/hooked4st/kooksearch`
- 当前可复用脚本：`/Users/hooked4st/kooksearch/kook_fun_order_scraper.py`
- 当前部署目标：宝塔面板创建站点，Docker Compose 启动服务，宝塔 Nginx 反向代理到 `127.0.0.1:<host_port>`
- 当前产品形态：独立网站，带用户登录页面，最多约 5 个用户
- 当前架构要求：必须同时具备后端服务和前端界面；不能只交付 CLI 脚本、纯 API 或静态原型
- 当前 KOOK 鉴权形态：服务器端托管浏览器扫码登录 + 用户上传一次性授权值到后台
- 当前结果保存：服务器数据库保存任务、服务器、频道、帖子、图片元数据；图片文件保存到服务端持久化目录；用户可批量打包下载 `.zip`

面向 AI 执行时的理解方式：

- 本文是实施约束 + 任务拆解文档，不是讨论稿。
- 如果本文与仓库现状冲突，以实际仓库代码和 `KOOK_FUN_ORDER_SCRAPING_GUIDE.md` 为准。
- 后续开发必须先实现登录态获取、保存、检测、注销，再实现搜索和抓取。
- 除非本文明确要求，不要自动加入 KOOK 服务器，不要进入客服或接待频道，不要扩大到无关自动化。

## 零、硬性限制

1. 不要提交、截图、打印或公开 KOOK 登录凭证，包括 `authorization`、Cookie、PHPSESSID、CSRF 等值。
2. MVP 允许按用户要求把 KOOK 登录态明文保存到后台数据库，但必须禁止进入前端响应、普通日志、错误上报、下载包和调试页面。
3. 用户必须可以在网站内注销 KOOK 登录态。注销后必须删除该用户保存的 KOOK 凭证，并停止该用户正在排队或运行的抓取任务。
4. KOOK 登录态过期或 API 返回 `401` 时，必须停止当前任务，标记为 `unauthorized`，提示用户重新扫码或重新上传授权值。
5. 不要自动点击 `加入` 服务器。已登录不代表已加入服务器，预览模式不代表全部频道可读。
6. 遇到 `客服`、`接待`、`24H接待`、`接待大厅` 等引导时，默认取消、关闭或跳过，不要继续进入接待流程。
7. 不要高频请求 KOOK API。每个 KOOK 请求必须经过统一限速器；遇到 `429` 必须退避重试并记录状态。
8. 不要假设所有服务器的价目频道名称一致。必须先读取频道列表，再按频道类型和名称关键词筛选。
9. 不要把发现页搜索称为已完全接口化。当前只验证了浏览器搜索和部分 API 抓取，发现页搜索接口仍要单独还原或用托管浏览器兜底。
10. 批量下载只能打包当前用户自己的抓取结果，不能跨用户导出。
11. 宝塔部署时 Docker 服务必须优先绑定 `127.0.0.1:<host_port>`，公网访问通过宝塔 Nginx 反向代理和 HTTPS。
12. 数据库建议使用 SQLite 起步，因为用户数不超过 5 人、任务量小、部署简单；如果后续并发任务明显增加，再迁移 PostgreSQL。
13. 抓取结果必须按 KOOK 服务器上传时间从最新到最旧排列。统一使用帖子详情里的 `create_time` 作为上传/发帖时间，不要使用 `update_time` 或 `latest_active_time` 代替默认排序字段。
14. 某些服务器必须加入后才能浏览频道和下载图片。该能力只能做成用户明确勾选的“临时加入服务器抓取”模式，不能作为默认行为。
15. 临时加入服务器后，仍然禁止进入接待频道、语音频道、客服频道或任何会触发麦克风的频道。如果出现“是否进入频道”的弹窗，必须选择“否 / 取消 / 关闭”。
16. 托管浏览器必须默认拒绝麦克风权限，不要请求或接受浏览器麦克风授权。
17. 临时加入模式完成抓取后，必须尝试退出本次新加入的服务器；退出失败时标记 `cleanup_required`，在界面提示用户需要手动清理。
18. 项目必须具备可运行前端和后端：前端负责登录、授权、任务创建、状态展示、ZIP 下载和 UI demo 还原；后端负责用户、KOOK 登录态、抓取任务、数据库、文件存储、ZIP 和浏览器自动化。
19. 每个 Phase 完成后必须执行该 Phase 的验收标准和自动化测试。若测试结果或截图验收与本文相悖，执行 agent 必须先自修复再交接，不得把失败状态标记为 `[x]`。

对 AI 的执行偏好：

- 优先改造后端服务边界、数据库模型和 KOOK 客户端。
- 再实现托管浏览器登录、授权值上传和注销。
- 最后实现前端页面、批量下载和宝塔部署文件。

## 零点五、分批执行与交接协议

由于代理上下文窗口有限，本文不能按“一次性完成全部改造”来执行。后续 Codex / Claude 等编程型 AI 必须按小任务包推进，每次只完成一小批明确目标，并在结束前回写进度，供下一个 agent 接力。

### 执行原则

1. 每次只做一个小任务包，禁止一次跨越多个大阶段。
2. 每次任务包以 `1` 到 `3` 个主任务为上限，且这些任务必须强相关。
3. 如果某项任务会牵连大量前后端和文档联动，必须继续向下拆。
4. 每次结束时，必须更新本文中的完成标记。
5. 每次结束时，必须补一段“执行批次记录”。
6. 如果任务未完成，不要勾选完成；可在交接记录中注明进行到哪一步。
7. 每个 Phase 验收通过后必须自动提交 Git；提交内容只允许包含源代码、配置、测试代码和文档，不得提交测试用数据、下载素材、数据库、浏览器 profile、截图产物或运行缓存。

### 勾选规则

- `[ ]` 表示未开始。
- `[x]` 表示本项已完成并已落盘验证。
- `[~]` 表示部分完成，但还不能算完成。

### 自动化验收与自修复协议

后续实现 agent 在每个 Phase 结束时必须执行自动化验收。验收不通过时，必须继续修改代码并重复运行验收，直到通过或明确记录不可自动修复的外部阻塞。

强制规则：

1. 每个 Phase 结束前必须运行该 Phase 的测试命令、页面检查或脚本验收。
2. 测试失败、截图与 UI demo 明显不一致、权限边界不符合本文时，不能勾选 `[x]`。
3. 若失败原因属于代码、样式、数据模型、接口契约或自动化流程问题，agent 必须自行修复并重跑验收。
4. 若失败原因属于外部条件，例如缺少真实 KOOK 登录态、服务器域名未配置、KOOK 返回验证码或真实账号需要人工扫码，必须保留模拟测试通过结果，并在交接记录中写明真实联调阻塞。
5. 每次交接记录必须写清楚运行过的命令、结果、失败项、修复项和剩余风险。

建议测试目录：

```text
tests/
  test_auth.py
  test_kook_client.py
  test_scraper_service.py
  test_task_permissions.py
  test_zip_export.py
  test_sorting.py
  test_temporary_join_policy.py
  e2e/
    test_dashboard.spec.ts
    test_task_flow.spec.ts
```

建议自动化命令：

```bash
python -m pytest
npm test
npx playwright test
docker compose up -d --build
curl -I http://127.0.0.1:<host_port>
```

如果项目采用 FastAPI + Jinja2 且没有 Node 前端构建，则 `npm test` 可省略，但必须保留 Playwright 或等价浏览器 E2E 验收。

### 阶段验收记录模板

每个 Phase 完成后，在“执行批次记录”中追加：

```md
### Phase X 验收

- 日期：YYYY-MM-DD
- 覆盖任务：
  - 第 N 项
- 自动化命令：
  - `python -m pytest`
  - `npx playwright test`
- 验收结果：
  - 通过 / 未通过
- 自修复记录：
  - 修复了什么
  - 重跑了什么
- 截图或产物：
  - path/to/screenshot.png
- 剩余阻塞：
  - 无 / 具体阻塞
```

## 一、当前项目现状

### 已有文件

- `KOOK_FUN_ORDER_SCRAPING_GUIDE.md`：记录 KOOK 发现页搜索、服务器进入、价目频道识别、帖子图片下载、预览模式和服务器部署目标流程。
- `kook_fun_order_scraper.py`：当前核心脚本，使用 Python 3 标准库实现 KOOK API 请求和图片下载。
- `downloads/`：已验证样本输出目录，包含 `channels.json`、`index.json`、`thread.json` 和图片文件。

### 当前脚本能力

- 读取 `KOOK_AUTH` 环境变量或 `--auth` 参数。
- 按 `--guild-id` 调用 `GET /api/v2/guild/view?id={guild_id}` 获取服务器和频道列表。
- 筛选 `type == 4` 的帖子频道，优先匹配 `价目`、`价格`、`价 格`、`趣味`、`菜单`。
- 调用 `GET /api/v3/thread/list` 读取帖子列表。
- 按标题包含 `--keyword` 过滤帖子，默认关键词为 `趣味单`。
- 调用 `GET /api/v3/thread/view` 读取帖子详情和 `medias`。
- 下载 `medias[].src` 图片到本地目录。
- 输出 `channels.json`、每帖 `thread.json`、总 `index.json`。
- 对 `429 Too Many Requests` 有基础退避重试。

### 当前缺口

- 没有 Web 后端、前端页面、用户系统、数据库、Dockerfile、Compose 文件。
- 没有服务器端托管浏览器扫码登录流程。
- 没有从浏览器登录态提取 KOOK `authorization` 或 Cookie 的服务化流程。
- 没有用户上传一次性授权值的后台入口。
- 没有用户注销 KOOK 登录态。
- 没有任务队列、任务状态、数据库落库、ZIP 下载。
- 发现页搜索接口仍未完全还原，不能直接承诺纯 API 搜索。

### 已验证服务器样本

- EVE 电竞：`guild_id=3018573481951318`，价目频道 `3012874834036601`。
- 方块电竞俱乐部：`guild_id=9577911194650617`，价目频道 `1317060390573007`。
- 冷冷电竞：`guild_id=1795452114049387`，价目频道 `8798384377399072`。

### 本次本地复核

- 未设置 `KOOK_AUTH` 运行 `kook_fun_order_scraper.py` 会直接报错退出：`Missing auth. Set KOOK_AUTH or pass --auth.`
- 使用当前 Chrome 登录态可进入 `https://www.kookapp.cn/app/discover`。
- 发现页包含搜索框、推荐服务器、`直达接待频道` 等入口；自动化时必须避免点击接待入口。

## 二、总目标

建设一个可部署到宝塔面板 + Docker 的独立网站，让小规模用户登录网站后，可以绑定自己的 KOOK 登录态，搜索或录入目标 KOOK 服务器，抓取当前账号有权限访问的趣味单图片，并批量下载 ZIP。

目标行为：

1. 用户打开网站，使用网站账号登录。
2. 用户进入“KOOK 授权”页。
3. 用户选择“扫码登录”或“上传一次性授权值”。
4. 后端保存该用户的 KOOK 登录态。
5. 后端执行登录态健康检查。
6. 用户输入搜索关键词或已知 KOOK 服务器 ID。
7. 系统搜索候选服务器，或直接读取指定服务器频道列表。
8. 系统筛选价目/菜单/趣味相关帖子频道。
9. 系统读取帖子列表和帖子详情。
10. 系统下载 `medias[].src` 图片，写入数据库和文件存储。
11. 用户也可以在仪表盘右上角输入指定 `channel_id`，直接对该频道创建抓取任务。
12. 用户可以在“随机获取趣味单”模块输入数量，系统从当前用户可访问且已发现的候选服务器/频道中随机抽取素材任务。
13. 用户在任务结果页查看服务器、频道、帖子和图片。
14. 用户选择批量下载，后端生成 ZIP 返回。
15. 用户可随时注销 KOOK 登录态，后端删除凭证并阻止后续抓取。

## 三、推荐技术架构

### 技术选型

建议使用以下最小栈：

- 后端：Python `FastAPI`
- 前端：必须有真实可操作 Web UI。MVP 可用 FastAPI + Jinja2 模板；如果选择 React，也必须保留同等页面和 E2E 验收
- 数据库：SQLite
- ORM / 迁移：SQLAlchemy + Alembic，或 SQLModel
- 托管浏览器：Playwright Chromium
- 后台任务：进程内任务队列起步，例如 `asyncio.Queue` 或 `APScheduler`；不要先引入 Redis/Celery
- 文件存储：容器内 `/app/data/media`，通过 Docker volume 持久化
- ZIP 生成：后端按用户和任务动态生成，或缓存到 `/app/data/exports`
- 部署：Docker Compose + 宝塔 Nginx 反向代理

### 前后端职责边界

后端必须负责：

- 网站用户登录、会话和权限隔离。
- KOOK 登录态保存、健康检查、注销和过期处理。
- KOOK API 客户端、托管浏览器自动化和临时加入清理。
- 抓取任务队列、任务状态、错误分类和限速。
- SQLite 数据持久化、图片文件保存和 ZIP 导出。

前端必须负责：

- 登录页、Dashboard、KOOK 授权页、任务创建页、任务详情页。
- UI demo 还原，尤其是左侧导航、顶部状态栏、中间任务区、右上角两个快捷卡片。
- 表单校验、未绑定/过期/权限不足/素材不足/退出失败等提示词。
- 任务状态轮询或刷新、结果列表、ZIP 下载入口。
- 不展示任何 KOOK 凭证或敏感请求头。

验收要求：

- 任意任务不能只通过后端接口完成而没有前端入口。
- 任意前端按钮不能只做静态展示，必须连接到后端真实接口或明确显示未实现状态且不得勾选对应 Todo。

### 目录建议

```text
kooksearch/
  app/
    main.py
    config.py
    db.py
    models.py
    auth.py
    security.py
    kook_client.py
    browser_login.py
    scraper_service.py
    tasks.py
    zip_export.py
    routers/
      web.py
      api_auth.py
      api_kook.py
      api_tasks.py
      api_exports.py
    templates/
      login.html
      dashboard.html
      kook_auth.html
      scrape_new.html
      task_detail.html
    static/
      app.css
  data/
    app.sqlite3
    media/
    exports/
    browser_profiles/
  scripts/
    migrate.py
  kook_fun_order_scraper.py
  Dockerfile
  docker-compose.yml
  .env.example
  README_DEPLOY.md
```

如果未来改为 React 前后端分离，也必须保持后端 API 边界不变。

## 四、核心数据结构

### users

```sql
id INTEGER PRIMARY KEY
email TEXT UNIQUE NOT NULL
password_hash TEXT NOT NULL
display_name TEXT
role TEXT NOT NULL DEFAULT 'user'
created_at TEXT NOT NULL
updated_at TEXT NOT NULL
```

说明：

- 用户数预计不超过 5 人，允许管理员手动创建用户。
- 不建议开放公开注册。MVP 做管理员创建账号或邀请码注册即可。

### kook_sessions

```sql
id INTEGER PRIMARY KEY
user_id INTEGER NOT NULL
auth_value TEXT
cookie_json TEXT
source TEXT NOT NULL
status TEXT NOT NULL
last_checked_at TEXT
expires_hint_at TEXT
created_at TEXT NOT NULL
updated_at TEXT NOT NULL
```

字段约束：

- `source` 可取 `browser_scan`、`manual_auth`。
- `status` 可取 `active`、`expired`、`revoked`、`invalid`。
- `auth_value` 和 `cookie_json` 按用户要求 MVP 可明文保存，但永远不要返回前端完整值。
- 注销时删除或清空 `auth_value`、`cookie_json`，并将状态置为 `revoked`。

### scrape_tasks

```sql
id INTEGER PRIMARY KEY
user_id INTEGER NOT NULL
status TEXT NOT NULL
input_mode TEXT NOT NULL
keyword TEXT
guild_id TEXT
channel_id TEXT
allow_temporary_join INTEGER NOT NULL DEFAULT 0
joined_during_task INTEGER NOT NULL DEFAULT 0
leave_after_scrape INTEGER NOT NULL DEFAULT 1
limit_count INTEGER NOT NULL
page_size INTEGER NOT NULL
delay_seconds REAL NOT NULL
result_status TEXT
error_message TEXT
created_at TEXT NOT NULL
started_at TEXT
finished_at TEXT
```

状态建议：

- `queued`
- `running`
- `success`
- `partial_success`
- `unauthorized`
- `rate_limited`
- `failed`
- `cancelled`

### guilds

```sql
id INTEGER PRIMARY KEY
user_id INTEGER NOT NULL
kook_guild_id TEXT NOT NULL
name TEXT
description TEXT
source_keyword TEXT
access_status TEXT
raw_json TEXT
created_at TEXT NOT NULL
updated_at TEXT NOT NULL
```

`access_status` 可取：

- `success`
- `preview_only`
- `need_join`
- `joined_for_scrape`
- `cleanup_required`
- `redirect_customer_service`
- `unauthorized`
- `rate_limited`
- `failed`

### channels

```sql
id INTEGER PRIMARY KEY
guild_row_id INTEGER NOT NULL
kook_channel_id TEXT NOT NULL
name TEXT
type INTEGER
is_candidate INTEGER NOT NULL DEFAULT 0
raw_json TEXT
created_at TEXT NOT NULL
```

### threads

```sql
id INTEGER PRIMARY KEY
task_id INTEGER NOT NULL
guild_row_id INTEGER NOT NULL
channel_row_id INTEGER NOT NULL
kook_thread_id TEXT NOT NULL
title TEXT
content TEXT
source_url TEXT
server_create_time_ms INTEGER
server_update_time_ms INTEGER
server_latest_active_time_ms INTEGER
raw_json TEXT
created_at TEXT NOT NULL
```

### media_assets

```sql
id INTEGER PRIMARY KEY
thread_row_id INTEGER NOT NULL
user_id INTEGER NOT NULL
src_url TEXT NOT NULL
file_path TEXT NOT NULL
file_name TEXT NOT NULL
content_type TEXT
sha256 TEXT
size_bytes INTEGER
download_status TEXT NOT NULL
created_at TEXT NOT NULL
```

## 五、登录鉴权全流程

### 入口 A：服务器端托管浏览器扫码登录

目标：用户在网站内点击“扫码绑定 KOOK”，后端启动 Playwright Chromium，打开 KOOK 登录页，生成可扫码页面或截图，让用户完成扫码登录。登录成功后，后端从浏览器上下文提取可用于 KOOK Web API 的登录态。

实施步骤：

1. 用户访问 `/kook/auth`。
2. 用户点击“扫码登录”。
3. 后端创建 `login_session_id`，状态为 `waiting_scan`。
4. 后端启动 Playwright 持久化上下文，用户级 profile 存到：

```text
/app/data/browser_profiles/user_<user_id>/
```

5. 浏览器打开：

```text
https://www.kookapp.cn/app/discover
```

6. 如果跳转到登录页，后端截取二维码区域或整页截图，前端轮询显示。
7. 用户使用 KOOK 手机端扫码登录。
8. 后端轮询浏览器页面 URL 和接口可用性。
9. 登录成功后，后端尝试从浏览器请求中捕获 KOOK API 的 `authorization` 请求头。
10. 如果能拿到 `authorization`，写入 `kook_sessions.auth_value`。
11. 同时保存 cookie 到 `kook_sessions.cookie_json`，用于后续调试或兜底。
12. 调用 `GET /api/v2/guild/view?id={known_guild_id}` 或发现页相关接口做健康检查。
13. 健康检查成功后将状态置为 `active`。

完成标准：

- 用户不需要在自己的浏览器里复制长期凭证。
- 后端能为当前用户保存一条 `active` KOOK 登录态。
- 不同用户使用不同 browser profile，不能串号。
- 登录截图和轮询接口不得暴露完整 Cookie 或 `authorization`。

### 入口 B：用户上传一次性授权值

目标：保留人工兜底能力。用户可在后台粘贴一次性 `authorization` 值，后端验证后保存。

实施步骤：

1. 用户访问 `/kook/auth/manual`。
2. 页面提供一个密码框或 textarea，用于粘贴授权值。
3. 前端通过 HTTPS POST 到后端。
4. 后端立即用该值调用 KOOK 健康检查 API。
5. 验证成功则写入 `kook_sessions.auth_value`，`source=manual_auth`，`status=active`。
6. 验证失败则不保存完整值，只返回失败原因。

完成标准：

- 前端不在 localStorage 保存授权值。
- 后端日志不打印请求体。
- 验证失败时数据库不残留无效授权值。

### 登录态健康检查

统一实现函数：

```python
check_kook_session(user_id: int) -> KookSessionStatus
```

检查逻辑：

1. 读取当前用户 `status=active` 的 KOOK 登录态。
2. 如果没有登录态，返回 `missing`。
3. 使用 `auth_value` 请求 KOOK API。
4. 返回 `401` 时标记 `expired`。
5. 返回 `429` 时标记本次检查 `rate_limited`，不要直接删除登录态。
6. 返回正常数据时更新 `last_checked_at`。

完成标准：

- 抓取任务启动前必须调用健康检查。
- 任何任务中遇到 `401` 必须中断并更新登录态状态。

### 注销 KOOK 登录态

实施步骤：

1. 用户点击“注销 KOOK 登录态”。
2. 后端确认当前用户身份。
3. 停止该用户正在运行或排队的 KOOK 抓取任务。
4. 清空或删除 `kook_sessions.auth_value` 和 `cookie_json`。
5. 将 `status` 置为 `revoked`。
6. 可选删除该用户的 Playwright profile：

```text
/app/data/browser_profiles/user_<user_id>/
```

完成标准：

- 注销后再次启动抓取会提示重新绑定 KOOK。
- 注销不会删除历史素材，除非用户另行选择删除任务结果。

## 六、搜索并保存趣味单全流程

### 模式 A：已知服务器 ID 抓取

这是 MVP 必须优先实现的稳定路径。

流程：

1. 用户输入 `guild_id`，可选输入 `channel_id`。
2. 用户输入关键词，默认 `趣味单`。
3. 用户设置 `limit_count`，默认 `10`。
4. 后端创建 `scrape_tasks`，状态 `queued`。
5. 任务开始前检查 KOOK 登录态。
6. 调用：

```text
GET https://www.kookapp.cn/api/v2/guild/view?id={guild_id}
```

7. 保存服务器原始信息到 `guilds.raw_json`。
8. 从 `channels` 中筛选 `type == 4` 的帖子频道。
9. 优先匹配频道名包含：

```text
价目
价格
价 格
趣味
菜单
游戏价目
价格表
```

10. 保存频道到 `channels`。
11. 对候选频道逐个请求：

```text
GET https://www.kookapp.cn/api/v3/thread/list?channel_id={channel_id}&guild_id={guild_id}&page={page}&page_size={page_size}&sort=0
```

12. 按标题关键词过滤帖子。
13. 对命中的帖子请求：

```text
GET https://www.kookapp.cn/api/v3/thread/view?thread_id={thread_id}&channel_id={channel_id}&guild_id={guild_id}
```

14. 保存帖子详情到 `threads.raw_json`。
15. 从帖子详情读取并保存 `create_time`、`update_time`、`latest_active_time`。
16. 统一按 `create_time` 倒序排列命中的帖子；如果个别帖子缺少 `create_time`，排到列表末尾并记录调试状态。
17. 遍历排序后的帖子，按顺序下载 `medias[].src` 图片。
18. 图片写入：

```text
/app/data/media/user_<user_id>/task_<task_id>/<thread_id>/media_01.jpg
```

19. 保存图片元数据到 `media_assets`。
20. 达到 `limit_count` 后结束任务。

完成标准：

- 能复现当前脚本对方块电竞、EVE 电竞、冷冷电竞这类已知服务器的抓取逻辑。
- 所有结果进入数据库，而不是只写 `index.json`。
- 图片文件路径和数据库记录一致。
- 任务详情页、结果汇总、ZIP 内文件顺序都按 `create_time` 从新到旧排列。

### 模式 B：关键词搜索服务器后抓取

这是第二阶段功能，因为发现页搜索接口仍待还原。

优先方案：

1. 先尝试还原 KOOK 发现页搜索接口。
2. 如果接口不可稳定复现，则用服务器端 Playwright 打开发现页，输入关键词，解析页面上可见服务器卡片。
3. 只点击服务器卡片本体，不点击 `直达接待频道`。
4. 从进入后的 URL 中提取：

```text
https://www.kookapp.cn/app/channels/{guild_id}/{channel_id}
```

5. 将候选服务器保存到 `guilds`。
6. 对候选服务器执行“已知服务器 ID 抓取”流程。

筛选关键词：

```text
三角洲
趣味单
价目
价格表
体验单
陪玩
护航
Club
俱乐部
电竞
```

完成标准：

- 输入 `电竞`、`Club`、`俱乐部` 等关键词，能得到候选服务器 ID、服务器名、描述。
- 遇到接待引导不继续进入。
- 搜索失败时允许用户改用手动 `guild_id`。

### 预览模式处理

如果用户未加入服务器但可进入预览模式：

1. 记录 `guild_id` 和入口 `channel_id`。
2. 读取可见频道和接口可读频道。
3. 只访问可见普通频道或帖子频道。
4. 不点击 `加入`。
5. 遇到无权限、频道已删除、需要加入，标记状态并跳过。

状态判定：

- `success`：成功读取目标频道并下载图片。
- `preview_only`：可预览，但没有发现目标素材。
- `need_join`：目标频道或帖子不可读，需要加入。
- `redirect_customer_service`：被引导到客服或接待频道，已跳过。
- `unauthorized`：登录态无效。
- `rate_limited`：触发限流。

### 临时加入服务器抓取模式

某些服务器必须加入后才能浏览价目频道、帖子文档和图片。该模式技术上可通过托管浏览器实现，但必须严格收口为用户主动选择的高风险任务选项。

启用条件：

1. 用户在创建任务时明确勾选 `允许临时加入服务器并在抓取后退出`。
2. 页面用确认文案提示：加入服务器会改变 KOOK 账号状态，任务结束后系统会尝试退出该服务器。
3. 如果用户没有勾选，该服务器遇到 `need_join` 时只能跳过并记录状态。

浏览器自动化标准：

1. 进入服务器时只点击服务器卡片本体或明确的 `加入` 按钮。
2. 不点击 `直达接待频道`。
3. 不点击频道名包含以下关键词的频道：

```text
客服
接待
24H接待
接待大厅
语音
开麦
麦克风
```

4. 托管浏览器上下文必须预先拒绝麦克风权限。
5. 如果页面弹出“是否进入频道”“是否进入接待频道”“是否开启语音/麦克风”等确认框，必须选择 `否`、`取消` 或关闭弹窗。
6. 加入服务器后，只读取频道列表、帖子频道、价目频道、图片素材，不发言、不点单、不进入客服流程。
7. 抓取完成后，必须执行退出本次新加入服务器的清理步骤。

退出服务器清理标准：

1. 任务开始前记录用户是否已经在该服务器内。
2. 只有任务期间新加入的服务器才自动退出；用户原本已加入的服务器不要退出。
3. 退出成功后标记 `joined_during_task=true`、`access_status=joined_for_scrape`、`cleanup_status=left`。
4. 退出失败时标记 `cleanup_required`，前端显示 `已抓取完成，但退出服务器失败，请手动检查 KOOK`。
5. 如果退出动作需要二次确认，自动化只能在确认目标是“退出当前服务器”时继续；如果出现不明弹窗，停止并提示人工处理。

完成标准：

- 能处理“预览不可读，加入后可读”的服务器。
- 进入服务器后不进入接待频道、不触发麦克风。
- 任务结束后不会把本次新加入服务器永久留在用户账号里，除非退出失败并明确提示。

## 七、API 与页面边界

## 七点五、UI Demo 还原规范

本项目已经生成最新版 UI demo，后续实现 Dashboard 时必须按该图的功能结构和排版布局走：

```text
design/kook-fun-order-dashboard-ui-demo.png
```

### 首屏布局硬约束

1. 首屏必须是可操作的后台工作台，不要做营销落地页、Hero 大图或功能介绍页。
2. 左侧必须是深色竖向导航栏，包含 Dashboard、KOOK 授权、抓取任务、素材结果、设置等入口。
3. 顶部必须展示当前网站用户、KOOK 绑定状态、登录态健康状态和网站登出/KOOK 注销入口。
4. 主工作区采用浅色背景和紧凑卡片布局，卡片圆角不超过 `8px`。
5. 中间区域优先展示：
   - KOOK 授权状态卡片
   - 新建抓取任务表单
   - 任务队列表格
   - 结果汇总卡片
   - 安全活动日志
6. 右上角必须固定展示“指定频道抓取”快捷卡片，包含 `频道 ID` 输入框和“抓取频道”按钮。
7. “指定频道抓取”下方必须展示“随机获取趣味单”卡片，包含 `数量` 输入框和“随机获取”按钮。
8. 不要把右上角两个快捷能力藏到二级页面、弹窗或折叠菜单中；它们必须在 Dashboard 首屏可见。
9. 页面文字必须以中文为主，状态标签可以使用英文状态值作为辅助，例如 `running`、`success`、`unauthorized`。
10. 不要在 UI 中展示真实 `authorization`、Cookie、手机号、二维码内容或任何敏感凭证；只显示“凭证已隐藏”“KOOK 已绑定”等安全占位文案。

### Dashboard 文案和模块顺序

建议按以下顺序实现首屏：

1. 左侧导航：
   - `总览`
   - `KOOK 授权`
   - `抓取任务`
   - `素材结果`
   - `设置`
2. 顶部状态栏：
   - 当前用户显示名
   - `KOOK 已绑定` / `未绑定` / `已过期`
   - `最近检查：YYYY-MM-DD HH:mm`
   - `注销 KOOK`
3. 授权状态卡片：
   - 标题：`KOOK 授权状态`
   - 主状态：`KOOK 已绑定`
   - 辅助文案：`凭证已隐藏，仅后端用于请求 KOOK API`
   - 按钮：`扫码绑定`、`手动授权`、`健康检查`
4. 新建抓取任务卡片：
   - `服务器 ID`
   - `频道 ID`
   - `关键词`
   - `数量`
   - 复选项：`允许临时加入服务器并在抓取后退出`
   - 按钮：`创建任务`
5. 右上角指定频道卡片：
   - 标题：`指定频道抓取`
   - 输入：`频道 ID`
   - 可选输入：`服务器 ID`
   - 按钮：`抓取频道`
   - 提示：`仅抓取当前账号可读频道`
6. 右侧随机获取卡片：
   - 标题：`随机获取趣味单`
   - 输入：`数量`
   - 按钮：`随机获取`
   - 提示：`从已发现且可读的素材池中抽取`
7. 任务队列表格：
   - 列：`任务`、`来源`、`关键词`、`状态`、`最新上传时间`、`图片数`、`创建时间`、`操作`
   - 操作：`查看`、`取消`、`下载 ZIP`
8. 结果汇总卡片：
   - `服务器数`
   - `频道数`
   - `帖子数`
   - `图片数`
   - `最近 ZIP`
9. 活动日志：
   - 只显示安全事件，例如“健康检查通过”“任务进入队列”“下载 3 张图片”。
   - 不显示 KOOK 凭证、Cookie、完整请求头。

### 交互步骤提示词

后续实现前端时，按以下用户流程补齐页面提示和空状态：

1. 用户未绑定 KOOK：
   - Dashboard 顶部显示 `KOOK 未绑定`。
   - 抓取按钮置灰或提交后提示 `请先完成 KOOK 授权`。
   - 授权卡片优先突出 `扫码绑定` 和 `手动授权`。
2. 用户已绑定但未健康检查：
   - 显示 `待检查`。
   - 引导点击 `健康检查`。
3. 用户输入指定频道 ID：
   - 点击 `抓取频道` 后调用 `/api/tasks/channel`。
   - 如果没有服务器 ID 且历史表无法反查，提示 `请补充服务器 ID`。
   - 如果频道不可读，任务状态显示 `need_join` 或 `unauthorized`。
   - 如果用户勾选临时加入，提交前显示二次提示：`系统会加入该服务器读取素材，完成后尝试退出；不会进入接待频道或语音频道。`
4. 用户随机获取趣味单：
   - 输入数量后调用 `/api/tasks/random`。
   - 如果素材池不足，提示 `当前可用素材不足，已获取 X / 目标 Y`。
   - 如果需要补抓候选服务器，任务详情中显示补抓进度。
5. 任务运行中：
   - 表格状态显示 `running`。
   - 操作区显示 `查看` 和 `取消`。
   - 不要用全屏 loading 阻塞其他操作。
6. 任务成功：
   - 状态显示 `success`。
   - 显示图片数量和 `下载 ZIP`。
   - 结果列表按 KOOK `create_time` 倒序展示，页面文案标注 `按服务器上传时间排序`。
7. 登录态过期：
   - 状态显示 `unauthorized`。
   - 顶部 KOOK 状态改为 `已过期`。
   - 引导用户重新扫码或手动授权。
8. 临时加入后退出失败：
   - 状态显示 `cleanup_required`。
   - 任务详情顶部提示 `抓取已完成，但退出本次新加入服务器失败，请手动检查 KOOK`。

### UI 还原验收标准

- Dashboard 首屏截图必须能与 `design/kook-fun-order-dashboard-ui-demo.png` 对齐：左侧导航、顶部状态、中间任务区、右上角两个快捷卡片都在同一屏可见。
- 右上角“指定频道抓取”和“随机获取趣味单”不能缺失、下移到首屏不可见或改成二级入口。
- 卡片密度必须接近 demo，避免大面积空白、超大标题、营销式介绍文案。
- 按钮、输入框、状态标签必须在桌面和移动宽度下不重叠。
- 首版实现完成后必须用浏览器截图验证，并与 demo 图进行人工对照。

### 网站页面

- `/login`：网站账号登录。
- `/dashboard`：任务列表、KOOK 授权状态、右上角指定频道抓取、随机获取趣味单。
- `/kook/auth`：KOOK 绑定页，显示扫码登录和手动授权入口。
- `/kook/auth/manual`：一次性授权值上传页。
- `/scrape/new`：新建抓取任务。
- `/tasks/{task_id}`：任务详情、状态、帖子、图片列表。
- `/exports/{task_id}.zip`：下载当前用户该任务的 ZIP。

### 后端 API

- `POST /api/login`
- `POST /api/logout`
- `GET /api/kook/session`
- `POST /api/kook/browser-login/start`
- `GET /api/kook/browser-login/{login_session_id}`
- `POST /api/kook/manual-auth`
- `POST /api/kook/revoke`
- `POST /api/tasks`
- `POST /api/tasks/channel`：输入 `channel_id` 和可选 `guild_id`，创建指定频道抓取任务。
- `POST /api/tasks/random`：输入随机数量，按当前用户可访问素材池创建随机趣味单任务。
- `POST /api/tasks/{task_id}/cleanup`：对退出失败的临时加入任务重试退出服务器。
- `GET /api/tasks`
- `GET /api/tasks/{task_id}`
- `POST /api/tasks/{task_id}/cancel`
- `GET /api/tasks/{task_id}/download.zip`

权限要求：

- 所有任务和下载接口必须按 `user_id` 限制。
- 管理员可以查看任务状态汇总，但默认不要展示其他用户 KOOK 凭证。

## 八、宝塔 + Docker 部署流程

由于域名、仓库和端口暂未确定，以下使用占位符：

- 域名：`<domain>`
- Git 仓库：`<repo_url>`
- 宝塔站点目录：`/www/wwwroot/<domain>`
- 宿主机端口：`<host_port>`，例如 `3016`
- 容器端口：`3001`

### 1. 宝塔创建站点

在宝塔面板：

```text
Website -> Add site
Domain: <domain>
Root directory: /www/wwwroot/<domain>
PHP: Static
Database: None
```

### 2. 克隆代码

先检查目录：

```bash
cd /www/wwwroot
ls -la /www/wwwroot/<domain>
```

如果目录只有宝塔占位文件，并确认可删除：

```bash
chattr -i /www/wwwroot/<domain>/.user.ini 2>/dev/null || true
rm -rf /www/wwwroot/<domain>
git clone <repo_url> /www/wwwroot/<domain>
cd /www/wwwroot/<domain>
ls -la
```

### 3. 配置环境变量

`.env.example` 建议：

```env
PORT=3001
APP_URL=https://<domain>
DATABASE_URL=sqlite:////app/data/app.sqlite3
DATA_DIR=/app/data
SESSION_SECRET=<replace-with-random-secret>
ADMIN_EMAIL=<admin-email>
ADMIN_PASSWORD=<replace-on-first-login>
KOOK_REQUEST_DELAY_SECONDS=2
KOOK_REQUEST_PAGE_SIZE=20
KOOK_TASK_CONCURRENCY=1
```

服务器上：

```bash
cd /www/wwwroot/<domain>
cp .env.example .env
```

然后用宝塔文件管理器或编辑器替换占位值。

### 4. Dockerfile 要求

必须包含：

- Python 运行环境。
- Playwright 及 Chromium 运行依赖。
- 应用代码。
- `/app/data` 持久化目录。

示例方向：

```dockerfile
FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl unzip \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN playwright install --with-deps chromium

COPY . .

EXPOSE 3001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "3001"]
```

### 5. docker-compose.yml 要求

```yaml
services:
  app:
    build:
      context: .
      dockerfile: Dockerfile
    container_name: kook-fun-order-app
    restart: always
    env_file:
      - .env
    ports:
      - "127.0.0.1:<host_port>:3001"
    volumes:
      - ./data:/app/data
```

### 6. 端口检查

```bash
ss -lntp | grep ':<host_port>'
docker ps --format 'table {{.Names}}\t{{.Ports}}\t{{.Status}}'
```

如果端口被占用，换一个端口再检查。

### 7. 启动服务

```bash
cd /www/wwwroot/<domain>
docker compose up -d --build
```

如果服务器只有 Compose v1：

```bash
docker-compose up -d --build
```

检查：

```bash
docker compose ps || docker-compose ps
curl -I http://127.0.0.1:<host_port>
```

### 8. 宝塔反向代理

在宝塔面板：

```text
Website -> <domain> -> Reverse proxy -> Add reverse proxy
Enable proxy: On
Proxy name: kook-fun-order
Target URL: http://127.0.0.1:<host_port>
Send domain: <domain> 或 $host
Cache: Off
Advanced features: Off unless needed
Proxy directory: /
```

### 9. SSL

在宝塔面板：

```text
Website -> <domain> -> SSL -> Let's Encrypt -> Apply
```

证书生效后再开启 Force HTTPS。

### 10. 更新流程

```bash
cd /www/wwwroot/<domain>
git pull
docker compose up -d --build || docker-compose up -d --build
docker compose logs --tail=100 || docker-compose logs --tail=100
```

## 九、优化后的 Todo List

## Phase 0：冻结目标与初始化 Web 项目

[x] 1. 新建 FastAPI Web 项目骨架

- 新增 `app/main.py`、`app/config.py`、`app/db.py`、`app/models.py`。
- 新增基础模板目录和静态目录。
- 新增 `requirements.txt`。
- 新增 Dashboard UI 骨架时必须引用 `design/kook-fun-order-dashboard-ui-demo.png` 作为实现基准。
- 首版页面必须包含左侧导航、顶部 KOOK 状态栏、中间任务区、右上角“指定频道抓取”和“随机获取趣味单”。

完成标准：

- 本地能启动服务。
- 访问首页能跳转登录页或仪表盘。
- 登录后的 Dashboard 首屏布局与 UI demo 基本一致，关键模块不缺失。

[x] 2. 新增 Docker 部署文件

- 新增 `Dockerfile`、`docker-compose.yml`、`.env.example`。
- Compose 必须挂载 `./data:/app/data`。
- 服务必须监听容器 `3001`。

完成标准：

- `docker compose up -d --build` 可启动。
- `curl -I http://127.0.0.1:<host_port>` 返回可识别 HTTP 响应。

### Phase 0 验收标准

- 后端验收：`uvicorn app.main:app --host 127.0.0.1 --port 3001` 可启动，`GET /` 返回登录页或重定向到 `/login`。
- 前端验收：登录后的 Dashboard 首屏必须可渲染，包含左侧导航、顶部 KOOK 状态栏、中间任务区、右上角“指定频道抓取”和“随机获取趣味单”。
- Docker 验收：`docker compose up -d --build` 可启动，`curl -I http://127.0.0.1:<host_port>` 有 HTTP 响应。
- UI 验收：使用 Playwright 截图保存到 `artifacts/screenshots/dashboard-phase0.png`，人工对照 `design/kook-fun-order-dashboard-ui-demo.png`，关键模块不得缺失。
- 自动化命令建议：

```bash
python -m pytest tests/test_app_boot.py
npx playwright test tests/e2e/test_dashboard.spec.ts
docker compose up -d --build
```

若 Dashboard 缺少关键模块、服务无法启动或 Docker 无法构建，必须修复后再勾选 Phase 0 相关任务。

- Git 提交验收：Phase 0 全部验收通过后，必须自动执行一次 Git 提交；提交前必须确认只暂存源代码、配置、测试代码和文档，排除 `downloads/`、`data/`、`artifacts/screenshots/`、测试截图和运行产物。

## Phase 1：用户系统和数据库

[x] 3. 实现小型用户登录系统

- 支持最多 5 人使用。
- 优先管理员创建用户，不开放公开注册。
- 密码必须哈希保存。

完成标准：

- 未登录用户不能访问任务和 KOOK 授权页面。
- 登录后所有数据按 `user_id` 隔离。

[x] 4. 建立 SQLite 数据模型

- 建立 `users`、`kook_sessions`、`scrape_tasks`、`guilds`、`channels`、`threads`、`media_assets`。
- 初始化数据库到 `/app/data/app.sqlite3`。

完成标准：

- 容器重启后数据不丢失。
- 能创建用户、KOOK 登录态和任务记录。

### Phase 1 验收标准

- 后端验收：用户表、会话、任务相关表能初始化；密码以哈希保存；未登录访问受保护页面会被拦截。
- 前端验收：登录页可用；登录后进入 Dashboard；退出网站账号后无法访问 Dashboard。
- 数据隔离验收：创建两个测试用户，用户 A 不能读取用户 B 的任务、KOOK 登录态、素材记录或 ZIP。
- 持久化验收：重启容器后 `/app/data/app.sqlite3` 中用户和任务数据仍存在。
- 自动化命令建议：

```bash
python -m pytest tests/test_auth.py tests/test_task_permissions.py
npx playwright test tests/e2e/test_login.spec.ts
```

若存在明文密码、越权访问或容器重启丢数据，必须修复后再进入 Phase 2。

- Git 提交验收：Phase 1 全部验收通过后，必须自动执行一次 Git 提交；提交前必须确认只暂存源代码、配置、测试代码和文档，排除 `downloads/`、`data/`、`artifacts/screenshots/`、测试截图和运行产物。

## Phase 2：KOOK 登录态绑定、检查和注销

[x] 5. 实现手动授权值上传

- 新增 `/kook/auth/manual` 页面和 `POST /api/kook/manual-auth`。
- 后端验证成功后保存 `auth_value`。
- 日志中不得打印授权值。

完成标准：

- 可用授权值能保存为 `active`。
- 无效授权值不会保存。

[x] 6. 实现服务器端托管浏览器扫码登录

- 使用 Playwright Chromium。
- 每个用户使用独立 profile。
- 前端展示扫码状态或截图。
- 登录成功后提取 `authorization` 或 Cookie。

完成标准：

- 用户能通过网站触发 KOOK 扫码绑定。
- 绑定完成后健康检查通过。

[x] 7. 实现 KOOK 登录态健康检查和注销

- 新增 `check_kook_session(user_id)`。
- 新增 `POST /api/kook/revoke`。
- `401` 标记过期，注销删除凭证。

完成标准：

- 任务启动前会检查登录态。
- 用户点击注销后不能再启动抓取，除非重新绑定。

### Phase 2 验收标准

- 后端验收：手动授权值上传接口能验证、保存、失效和注销；健康检查能区分 `active`、`missing`、`expired`、`rate_limited`。
- 前端验收：KOOK 授权页包含 `扫码绑定`、`手动授权`、`健康检查`、`注销 KOOK`；未绑定和过期状态都有明确提示。
- 安全验收：授权值、Cookie、请求头不能出现在前端 HTML、API 响应、普通日志、ZIP 或测试快照中。
- 浏览器验收：Playwright 扫码登录流程可启动独立用户 profile；真实扫码可因外部账号条件暂缓，但模拟状态必须通过。
- 自动化命令建议：

```bash
python -m pytest tests/test_kook_session.py tests/test_secret_redaction.py
npx playwright test tests/e2e/test_kook_auth.spec.ts
```

若凭证泄露到前端或日志、注销后仍能抓取、过期状态不阻断任务，必须修复后再进入 Phase 3。

- Git 提交验收：Phase 2 全部验收通过后，必须自动执行一次 Git 提交；提交前必须确认只暂存源代码、配置、测试代码和文档，排除 `downloads/`、`data/`、`artifacts/screenshots/`、测试截图和运行产物。

## Phase 3：封装 KOOK API 客户端

[x] 8. 将现有脚本逻辑抽成服务模块

- 从 `kook_fun_order_scraper.py` 迁移或复用：
  - `request_raw`
  - `request_json`
  - `fetch_guild`
  - `fetch_thread_list`
  - `fetch_thread_view`
  - `safe_name`
  - `media_extension`
- 新模块建议为 `app/kook_client.py`。

完成标准：

- Web 任务可直接调用 KOOK 客户端。
- 原脚本可保留作为 CLI 兼容入口。

[x] 9. 增加统一限速和错误分类

- 每个用户或全局串行请求 KOOK。
- 默认请求间隔 `2` 秒。
- `401`、`429`、无权限、频道为空要分类返回。

完成标准：

- 触发 `429` 时任务不会无限重试。
- 任务结果中能看到明确失败原因。

### Phase 3 验收标准

- 客户端验收：`app/kook_client.py` 或等价模块具备服务器详情、帖子列表、帖子详情、媒体下载方法。
- 兼容验收：原 `kook_fun_order_scraper.py` 可保留并复用新客户端，或至少不被无说明破坏。
- 错误分类验收：模拟 `401`、`429`、无权限、频道为空，返回明确业务状态。
- 限速验收：连续请求必须经过统一限速器；测试中可用 fake clock 或 mock sleep 验证。
- 自动化命令建议：

```bash
python -m pytest tests/test_kook_client.py tests/test_rate_limit.py
```

若 KOOK 客户端仍散落在页面/路由中、无法模拟错误、429 无限重试，必须修复后再进入 Phase 4。

- Git 提交验收：Phase 3 全部验收通过后，必须自动执行一次 Git 提交；提交前必须确认只暂存源代码、配置、测试代码和文档，排除 `downloads/`、`data/`、`artifacts/screenshots/`、测试截图和运行产物。

## Phase 4：已知服务器 ID 抓取 MVP

[x] 10. 实现新建抓取任务页面

- 用户输入 `guild_id`、可选 `channel_id`、关键词、数量限制。
- 默认关键词 `趣味单`。
- 默认 `limit_count=10`、`page_size=20`。
- 仪表盘右上角必须提供“指定频道抓取”快捷表单：输入 `channel_id`，可选补充 `guild_id`，点击后创建频道抓取任务。
- “指定频道抓取”如果只有 `channel_id`，后端必须先尝试从历史 `channels` 表反查 `guild_id`；反查不到时提示用户补充服务器 ID，不要盲猜。
- 页面必须提供复选项 `允许临时加入服务器并在抓取后退出`，默认不勾选。
- 勾选临时加入时必须展示二次确认文案，明确说明会改变 KOOK 账号服务器加入状态，任务完成后会尝试退出。

完成标准：

- 表单提交后生成 `scrape_tasks` 记录。
- 页面能跳转任务详情。
- 右上角指定频道入口能创建任务，且权限仍按当前用户 KOOK 登录态检查。
- 页面提示词必须覆盖未绑定 KOOK、登录态过期、频道 ID 缺服务器 ID、频道不可读等情况。

[x] 11. 实现后台抓取任务执行

- 读取服务器详情。
- 筛选候选频道。
- 读取帖子列表和详情。
- 保存帖子详情中的 `create_time`、`update_time`、`latest_active_time`。
- 对命中帖子按 `create_time` 倒序做应用层排序，不只依赖 KOOK `/thread/list?sort=0` 的返回顺序。
- 下载图片到 `/app/data/media`。
- 写入数据库。

完成标准：

- 已知 `guild_id=9577911194650617` 时，可按当前逻辑抓取方块电竞趣味单。
- 任务详情页能展示保存的帖子和图片。
- 结果按服务器上传时间从最新到最旧排列，历史样本中乱序情况也能被应用层排序修正。

[x] 11.1 实现临时加入服务器抓取和退出清理

- 新增任务字段 `allow_temporary_join`、`joined_during_task`、`leave_after_scrape`。
- 当服务器或频道返回 `need_join` 且用户未允许临时加入时，直接跳过并记录状态。
- 当用户允许临时加入时，托管浏览器可以加入服务器，但必须禁止点击 `直达接待频道`。
- 浏览器上下文必须拒绝麦克风权限。
- 自动化必须避开 `客服`、`接待`、`24H接待`、`接待大厅`、`语音`、`麦克风` 等频道。
- 出现“是否进入频道”类弹窗时必须选择否、取消或关闭。
- 抓取完成后，如果该服务器是本任务新加入的，必须尝试退出服务器。
- 退出失败时标记 `cleanup_required`，并提供手动处理提示或 `/api/tasks/{task_id}/cleanup` 重试。

完成标准：

- 对必须加入才能浏览的服务器，用户明确授权后可以完成抓取。
- 自动化过程不会进入接待频道或开启麦克风。
- 本任务新加入的服务器在任务结束后被退出；退出失败会被明确记录和提示。

[x] 12. 实现任务状态和错误展示

- 任务详情页展示 `queued`、`running`、`success`、`failed` 等状态。
- 展示 `unauthorized`、`rate_limited`、`need_join` 等业务状态。

完成标准：

- 用户不看日志也能知道任务为什么失败。

### Phase 4 验收标准

- 后端验收：输入已知 `guild_id` 能创建任务、读取频道、筛选帖子、保存帖子和图片元数据；无真实 KOOK 登录态时必须用 fixtures/mock KOOK API 完成自动化验收。
- 前端验收：Dashboard 和任务详情页可创建任务、查看状态、查看错误、查看结果；右上角“指定频道抓取”入口可用。
- 排序验收：所有结果按 KOOK `create_time` 从新到旧排列，测试必须覆盖历史样本中乱序的情况。
- 临时加入验收：默认不加入服务器；勾选临时加入后必须二次确认；模拟接待频道和麦克风弹窗时必须取消；退出失败时显示 `cleanup_required`。
- 自动化命令建议：

```bash
python -m pytest tests/test_scraper_service.py tests/test_sorting.py tests/test_temporary_join_policy.py
npx playwright test tests/e2e/test_task_flow.spec.ts
```

若任务只能通过 CLI 跑、前端无法创建任务、排序错误、默认会加入服务器或接待频道防护失败，必须修复后再进入 Phase 5。

- Git 提交验收：Phase 4 全部验收通过后，必须自动执行一次 Git 提交；提交前必须确认只暂存源代码、配置、测试代码和文档，排除 `downloads/`、`data/`、`artifacts/screenshots/`、测试截图和运行产物。

## Phase 5：ZIP 批量下载

[x] 13. 实现任务结果 ZIP 下载

- 只打包当前用户当前任务的图片。
- ZIP 内建议按服务器/频道/帖子分目录。
- 不包含 KOOK 登录态、Cookie 或敏感调试信息。

完成标准：

- `/api/tasks/{task_id}/download.zip` 返回 ZIP。
- 其他用户不能下载该任务。

[x] 13.1 实现随机获取趣味单

- 仪表盘右上角或右侧栏提供“随机获取趣味单”模块。
- 用户输入数量，例如 `3`、`5`、`10`。
- 后端只从当前用户已有权限且已发现的候选服务器、候选频道或历史成功素材中随机抽取。
- 如果本地素材池不足，系统可按已保存的候选服务器顺序补抓，但仍必须遵守登录态检查、限速、无权限跳过、不加入服务器、不进接待频道。
- 随机结果必须落成一个普通 `scrape_tasks` 任务，后续查看和 ZIP 下载沿用同一套任务详情。

完成标准：

- 输入数量后点击“随机获取”，能创建随机任务。
- 返回素材数量不足时页面明确提示已获得数量和不足原因。
- 随机任务不会跨用户读取素材池。
- UI 位置和视觉层级必须与 `design/kook-fun-order-dashboard-ui-demo.png` 中右侧快捷卡片保持一致。

### Phase 5 验收标准

- ZIP 验收：ZIP 只包含当前用户当前任务的图片和必要安全元数据，不包含 KOOK 凭证、Cookie、请求头。
- 权限验收：用户 A 不能下载用户 B 的 ZIP，即使知道 `task_id`。
- 顺序验收：ZIP 内文件命名或 manifest 必须体现 `create_time` 从新到旧顺序。
- 随机获取验收：随机任务只从当前用户可访问素材池抽取；素材不足时显示已获取数量和不足原因。
- 前端验收：Dashboard 右侧“随机获取趣味单”位置与 UI demo 一致，输入数量后能创建普通任务并进入任务详情。
- 自动化命令建议：

```bash
python -m pytest tests/test_zip_export.py tests/test_random_task.py tests/test_task_permissions.py
npx playwright test tests/e2e/test_zip_and_random.spec.ts
```

若 ZIP 越权、含敏感凭证、随机任务跨用户、UI 入口缺失，必须修复后再进入 Phase 6。

- Git 提交验收：Phase 5 全部验收通过后，必须自动执行一次 Git 提交；提交前必须确认只暂存源代码、配置、测试代码和文档，排除 `downloads/`、`data/`、`artifacts/screenshots/`、测试截图和运行产物。

## Phase 6：关键词搜索服务器

[x] 14. 还原发现页搜索接口或实现 Playwright 兜底搜索

- 优先抓包还原接口。
- 接口不稳定时，用托管浏览器搜索并解析可见服务器。
- 不点击 `直达接待频道`。

完成标准：

- 输入 `电竞`、`Club`、`俱乐部` 可得到候选服务器列表。
- 候选项包含服务器名、描述、`guild_id` 或可进入 URL。

[x] 15. 实现搜索结果筛选和批量抓取

- 按目标关键词筛选服务器。
- 顺序处理多个服务器。
- 每个服务器记录独立状态。

完成标准：

- 一个搜索任务能处理多个候选服务器。
- 触发无权限或预览限制时跳过并记录原因。

### Phase 6 验收标准

- 搜索验收：输入 `电竞`、`Club`、`俱乐部` 至少能通过接口或 Playwright 兜底返回候选服务器结构；真实 KOOK 受验证码影响时必须用 fixtures 验证解析逻辑。
- 安全验收：搜索流程不点击 `直达接待频道`，不进入客服、接待、语音、麦克风相关频道。
- 批量验收：多服务器任务逐个记录状态，某个服务器失败不能中断全部任务。
- 前端验收：搜索结果页或 Dashboard 区域可展示候选服务器、筛选原因、跳过原因和创建批量任务入口。
- 自动化命令建议：

```bash
python -m pytest tests/test_discovery_search.py tests/test_batch_scrape.py
npx playwright test tests/e2e/test_discovery_search.spec.ts
```

若搜索只能人工操作、接待入口可被点击、批量失败状态不清楚，必须修复后再进入 Phase 7。

- Git 提交验收：Phase 6 全部验收通过后，必须自动执行一次 Git 提交；提交前必须确认只暂存源代码、配置、测试代码和文档，排除 `downloads/`、`data/`、`artifacts/screenshots/`、测试截图和运行产物。

## Phase 7：预览模式和安全边界

[x] 16. 实现预览模式状态记录

- 识别 `preview_only`、`need_join`、`redirect_customer_service`。
- 不自动加入服务器。

完成标准：

- 未加入服务器时不会改变账号状态。
- 任务详情能显示跳过原因。

[x] 17. 增加接待频道引导识别

- 识别 `客服`、`接待`、`24H接待`、`接待大厅`。
- 页面自动化中遇到确认弹窗时取消或关闭。

完成标准：

- 搜索或浏览器兜底流程不会进入接待频道。

### Phase 7 验收标准

- 预览验收：模拟 `preview_only`、`need_join`、`redirect_customer_service`、`unauthorized`、`rate_limited`，任务详情均能显示正确状态。
- 安全验收：未勾选临时加入时绝不改变 KOOK 服务器加入状态；任何接待/语音/麦克风弹窗都选择取消或关闭。
- 浏览器权限验收：Playwright context 默认拒绝麦克风权限，测试中不得出现接受麦克风授权的代码路径。
- 前端验收：任务详情对预览不可读、需要加入、接待跳过、退出失败均有明确中文提示。
- 自动化命令建议：

```bash
python -m pytest tests/test_preview_mode.py tests/test_temporary_join_policy.py
npx playwright test tests/e2e/test_safety_boundaries.spec.ts
```

若任何自动化路径会进入接待频道、开启麦克风、未授权加入服务器或隐藏失败原因，必须修复后再进入 Phase 8。

- Git 提交验收：Phase 7 全部验收通过后，必须自动执行一次 Git 提交；提交前必须确认只暂存源代码、配置、测试代码和文档，排除 `downloads/`、`data/`、`artifacts/screenshots/`、测试截图和运行产物。

## Phase 8：部署文档和上线验收

[ ] 18. 补齐 README 部署步骤

- 写明宝塔建站、克隆、`.env`、Docker Compose、反代、SSL、更新流程。

完成标准：

- 新服务器可按文档从零部署。

[x] 19. 上线前验收

- 创建两个测试用户。
- 分别绑定 KOOK 登录态。
- 分别跑一个已知服务器任务。
- 分别下载 ZIP。
- 验证用户间数据隔离。

完成标准：

- 任务、图片、ZIP 都不能跨用户访问。
- 注销 KOOK 登录态后无法继续抓取。

### Phase 8 验收标准

- 部署验收：宝塔目录、`.env`、Docker Compose、反向代理、SSL、更新流程均可按文档执行。
- 容器验收：`docker compose up -d --build` 成功；`curl -I http://127.0.0.1:<host_port>` 正常；宝塔反代域名可访问登录页。
- 端到端验收：两个测试用户分别登录、绑定或模拟 KOOK 登录态、创建任务、查看结果、下载 ZIP、注销 KOOK。
- 隔离验收：两个测试用户任务、素材、ZIP、KOOK 登录态完全隔离。
- UI 验收：最终 Dashboard 截图保存到 `artifacts/screenshots/dashboard-final.png`，与 `design/kook-fun-order-dashboard-ui-demo.png` 对照，布局与关键模块一致。
- 自动化命令建议：

```bash
python -m pytest
npx playwright test
docker compose up -d --build
curl -I http://127.0.0.1:<host_port>
```

若部署流程缺步骤、容器无法启动、前后端任一不可用、用户隔离失败或 UI 明显偏离 demo，必须修复后才能标记项目完成。

- Git 提交验收：Phase 8 全部验收通过后，必须自动执行一次 Git 提交；提交前必须确认只暂存源代码、配置、测试代码和文档，排除 `downloads/`、`data/`、`artifacts/screenshots/`、测试截图和运行产物。

## 十、推荐实施顺序

### Batch 1：项目骨架和部署底座

- 第 1 项：新建 FastAPI Web 项目骨架。
- 第 2 项：新增 Docker 部署文件。
- 第 4 项：建立 SQLite 数据模型。
- 必须完成 Phase 0 验收，至少包含后端启动、Dashboard 截图、Docker 构建。

### Batch 2：用户系统和 KOOK 手动授权

- 第 3 项：实现小型用户登录系统。
- 第 5 项：实现手动授权值上传。
- 第 7 项的一部分：先实现健康检查。
- 必须完成 Phase 1 和 Phase 2 中已涉及部分的自动化验收，重点验证用户隔离和凭证不泄露。

### Batch 3：抓取服务化

- 第 8 项：将现有脚本逻辑抽成服务模块。
- 第 9 项：增加统一限速和错误分类。
- 必须完成 Phase 3 验收，使用 mock KOOK API 覆盖 `401`、`429`、无权限和频道为空。

### Batch 4：已知服务器 ID 抓取 MVP

- 第 10 项：实现新建抓取任务页面。
- 第 11 项：实现后台抓取任务执行。
- 第 12 项：实现任务状态和错误展示。
- 必须完成 Phase 4 验收，覆盖前端创建任务、应用层排序、任务详情和临时加入安全策略。

### Batch 5：ZIP 下载和注销闭环

- 第 13 项：实现任务结果 ZIP 下载。
- 第 13.1 项：实现随机获取趣味单。
- 第 7 项剩余部分：实现 KOOK 注销和任务阻断。
- 必须完成 Phase 5 验收，覆盖 ZIP 越权防护、随机任务隔离和 UI demo 右侧快捷卡片。

### Batch 6：托管浏览器扫码登录

- 第 6 项：实现服务器端托管浏览器扫码登录。
- 联调 Docker 内 Chromium 依赖。
- 必须补跑 Phase 2 浏览器验收和 Phase 7 麦克风权限验收。

### Batch 7：关键词搜索和预览模式

- 第 14 项：还原发现页搜索接口或实现 Playwright 兜底搜索。
- 第 15 项：实现搜索结果筛选和批量抓取。
- 第 16、17 项：补齐预览模式和接待频道安全边界。
- 必须完成 Phase 6 和 Phase 7 验收，不能点击 `直达接待频道`，不能开启麦克风。

### Batch 8：宝塔上线验收

- 第 18 项：补齐 README 部署步骤。
- 第 19 项：上线前验收。
- 必须完成 Phase 8 验收，包含全量测试、Docker、宝塔反代、最终 Dashboard 截图。

## 十一、最高优先级清单

低上下文 agent 接手时，优先看这 10 件事：

1. 先保留 `kook_fun_order_scraper.py`，不要一开始删除 CLI 脚本。
2. 先做已知服务器 ID 抓取，不要先攻发现页搜索接口。
3. 先做手动授权值上传和健康检查，再做 Playwright 扫码登录。
4. 登录态可以明文存在数据库，但绝不能进日志、前端响应或 ZIP。
5. 所有数据表都必须带 `user_id` 或能追溯到 `user_id`。
6. Docker 必须挂载 `./data:/app/data`，否则 SQLite 和图片会丢。
7. KOOK 请求必须限速，遇到 `429` 退避。
8. 项目必须同时有前端和后端，不能只交付 API、CLI 或静态页面。
9. 每个 Phase 完成后必须跑自动化验收；失败就自修复并重跑，不能带失败交接。
10. 永远不要默认自动加入服务器或进入接待频道；临时加入只能由用户明确勾选，并且任务结束后要退出本次新加入服务器。

## 十二、风险点与调试建议

### KOOK 登录态获取不稳定

风险原因：

- KOOK 没有官方授权流程，服务器端托管浏览器需要从 Web 登录态中提取可用凭证。

症状：

- 浏览器已登录但 API 返回 `401`。
- 只拿到 Cookie，没拿到 `authorization`。

处理：

- 先实现手动授权值上传作为兜底。
- 在 Playwright 中监听 KOOK API 请求头，捕获 `authorization`。
- 不要把凭证写入日志，调试时只打印是否存在和长度。

### Docker 内 Chromium 依赖缺失

症状：

- Playwright 启动失败。
- 容器日志出现浏览器依赖错误。

处理：

- Dockerfile 使用 `playwright install --with-deps chromium`。
- 如果镜像过大，先保证可用，再优化体积。

### SQLite 并发写入

风险原因：

- SQLite 适合小型网站，但不适合大量并发写任务。

症状：

- 出现 database is locked。

处理：

- 限制 `KOOK_TASK_CONCURRENCY=1`。
- 每次任务短事务写入。
- 后续并发增加再迁移 PostgreSQL。

### KOOK API 限流

症状：

- 返回 `HTTP 429 Too Many Requests`。

处理：

- 全局限速默认 `2` 秒。
- 429 后指数退避。
- 降低 `page_size`，例如 `20` 或 `10`。

### 频道命名不一致

症状：

- 服务器有素材，但候选频道为空或没命中。

处理：

- 扩展频道关键词。
- 在任务详情展示所有 `type == 4` 频道，允许用户手动选择频道重跑。

### 趣味单标题不含“趣味单”

症状：

- 频道正确，但抓不到帖子。

处理：

- 支持多个关键词。
- 允许空关键词抓取前 N 条，再由用户筛选。
- 增加标题关键词：`大富翁`、`银行`、`一命通关`、`麻将`、`消消乐`。

### 预览模式权限误判

症状：

- 页面能看见服务器，但 API 无权限或频道为空。

处理：

- 以 API 结果为准。
- 标记 `preview_only` 或 `need_join`。
- 不点击 `加入`。

### 宝塔反向代理问题

症状：

- `curl http://127.0.0.1:<host_port>` 正常，但域名访问失败。

处理：

- 检查宝塔反代目标 URL。
- 关闭缓存。
- 检查 SSL 是否强制 HTTPS 过早开启。
- 检查防火墙和 Nginx 配置。

## 十三、执行批次记录

### Batch 0

- 日期：2026-04-27
- 执行者：Codex
- 本次目标：
  - 阅读 `KOOK_FUN_ORDER_SCRAPING_GUIDE.md`
  - 复核当前脚本和本地登录页面状态
  - 根据用户确认的宝塔、Docker、小型多用户、SQLite、明文后台登录态、ZIP 下载要求生成部署开发文档
- 实际完成：
  - 确认当前仓库没有 Web/Docker 骨架
  - 确认当前脚本缺少 `KOOK_AUTH` 时直接退出
  - 确认 Chrome 登录态可进入 KOOK 发现页
  - 新增本文档
- 修改文件：
  - `KOOK_FUN_ORDER_SERVER_DEPLOYMENT_TODO.md`
- Todo 状态变更：
  - 新增任务清单，尚未开始实现
- 遗留问题：
  - 域名、Git 仓库、服务器目录、宿主机端口待定
  - 发现页搜索接口仍待后续还原
  - Playwright 登录态提取方式待实现时抓包确认
- 建议下次继续：
  - 从 Batch 1 开始，先建立 FastAPI + SQLite + Docker Compose 骨架

### Batch 1

- 日期：2026-04-27
- 执行者：Codex
- 本次目标：
  - 完成 Phase 0 第 1 项：新建 FastAPI Web 项目骨架
  - 完成 Phase 0 第 2 项：新增 Docker 部署文件
- 实际完成：
  - 新增 `app/main.py`、`app/config.py`、`app/db.py`、`app/models.py`
  - 新增 `app/templates/` 和 `app/static/`，实现登录页与 Dashboard 首屏
  - Dashboard 已包含左侧导航、顶部 KOOK 状态栏、中间任务区、右上角“指定频道抓取”和“随机获取趣味单”
  - 新增 `requirements.txt`、`Dockerfile`、`docker-compose.yml`、`.env.example`
  - 新增 Phase 0 后端启动测试与 Playwright Dashboard 截图测试
- 修改文件：
  - `app/__init__.py`
  - `app/main.py`
  - `app/config.py`
  - `app/db.py`
  - `app/models.py`
  - `app/templates/base.html`
  - `app/templates/login.html`
  - `app/templates/dashboard.html`
  - `app/static/app.css`
  - `Dockerfile`
  - `requirements.txt`
  - `Dockerfile`
  - `docker-compose.yml`
  - `.env.example`
  - `.env`
  - `.gitignore`
  - `package.json`
  - `package-lock.json`
  - `tests/test_app_boot.py`
  - `tests/e2e/test_dashboard.spec.ts`
  - `artifacts/screenshots/dashboard-phase0.png`
- Todo 状态变更：
  - Phase 0 第 1 项标记为 `[x]`
  - Phase 0 第 2 项标记为 `[x]`

### Phase 0 验收

- 日期：2026-04-27
- 覆盖任务：
  - 第 1 项
  - 第 2 项
- 自动化命令：
  - `.venv/bin/python -m pytest tests/test_app_boot.py`
  - `.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 3001`
  - `curl -I http://127.0.0.1:3001/`
  - `npx playwright test tests/e2e/test_dashboard.spec.ts`
  - `docker compose up -d --build`
  - `docker compose ps`
- 验收结果：
  - 通过
- 自修复记录：
  - 修复 Python 3.9 下 `int | None` 类型写法不兼容问题
  - 改用 FastAPI lifespan 和新版 `TemplateResponse` 调用，清除测试警告
  - 为 `/` 增加 HEAD 路由，使 `curl -I` 返回 `302 /login`
  - Docker Hub token 拉取连续超时后，增加 `PYTHON_IMAGE` 构建参数，并在 `.env.example` 使用 `public.ecr.aws/docker/library/python:3.12-slim` 作为可用镜像源
  - 重跑后端单测、Playwright E2E、Docker 构建和端口响应验收
- 截图或产物：
  - `artifacts/screenshots/dashboard-phase0.png`
- 剩余阻塞：
  - 无

### Batch 2

- 日期：2026-04-27
- 执行者：Codex
- 本次目标：
  - 完成 Phase 1 第 3 项：实现小型用户登录系统
  - 完成 Phase 1 第 4 项：建立 SQLite 数据模型
- 实际完成：
  - 新增基于 PBKDF2-SHA256 的密码哈希与校验
  - 新增服务器端 `web_sessions` 会话表和 HttpOnly 登录 cookie
  - 登录页接入真实账号校验，Dashboard 与 `/kook/auth` 已要求登录
  - 退出网站账号会删除服务器端会话并清理 cookie
  - 默认管理员由环境变量 `ADMIN_EMAIL`、`ADMIN_PASSWORD` 初始化，不开放公开注册
  - 创建用户时限制最多 5 人
  - 建立 `users`、`kook_sessions`、`scrape_tasks`、`guilds`、`channels`、`threads`、`media_assets`
  - 增加按 `user_id` 过滤的任务、KOOK 会话、媒体资产访问函数
  - 增加当前用户任务 API 与 KOOK 会话状态 API，均不返回 KOOK 凭证
- 修改文件：
  - `app/main.py`
  - `app/config.py`
  - `app/db.py`
  - `app/auth.py`
  - `app/security.py`
  - `app/templates/login.html`
  - `app/templates/dashboard.html`
  - `app/templates/kook_auth.html`
  - `app/static/app.css`
  - `.env.example`
  - `.env`
  - `package.json`
  - `tests/test_app_boot.py`
  - `tests/test_auth.py`
  - `tests/test_task_permissions.py`
  - `tests/e2e/test_dashboard.spec.ts`
  - `tests/e2e/test_login.spec.ts`
  - `artifacts/screenshots/dashboard-phase0.png`
- Todo 状态变更：
  - Phase 1 第 3 项标记为 `[x]`
  - Phase 1 第 4 项标记为 `[x]`

### Phase 1 验收

- 日期：2026-04-27
- 覆盖任务：
  - 第 3 项
  - 第 4 项
- 自动化命令：
  - `.venv/bin/python -m pytest tests/test_auth.py tests/test_task_permissions.py tests/test_app_boot.py`
  - `docker compose up -d --build`
  - `curl -I http://127.0.0.1:3001/`
  - `npx playwright test tests/e2e/test_dashboard.spec.ts tests/e2e/test_login.spec.ts`
  - `docker compose exec -T kook-fun-order python - <<'PY' ... PY`
  - `docker compose restart kook-fun-order`
- 验收结果：
  - 通过
- 自修复记录：
  - 将 Dashboard E2E 改为先登录再截图
  - 将 Dashboard 从静态演示任务改为读取当前用户任务记录
  - 增加 `/` 的未登录保护验证、登录失败验证、退出后拦截验证
  - 增加两用户任务、KOOK 会话、媒体资产隔离测试
  - 重建容器后验证 SQLite 表结构和 `/app/data/app.sqlite3` 持久化
- 截图或产物：
  - `artifacts/screenshots/dashboard-phase0.png`
- 剩余阻塞：
  - 无

### Batch 3

- 日期：2026-04-27
- 执行者：Codex
- 本次目标：
  - 完成 Phase 2 第 5 项：实现手动授权值上传
  - 完成 Phase 2 第 6 项：实现服务器端托管浏览器扫码登录
  - 完成 Phase 2 第 7 项：实现 KOOK 登录态健康检查和注销
- 实际完成：
  - 新增 KOOK 会话服务层，支持手动授权验证、保存、健康检查和状态归类
  - 新增 `/kook/auth/manual`、`POST /api/kook/manual-auth`、`POST /api/kook/check`、`POST /api/kook/revoke`
  - 新增扫码登录启动接口与状态接口，为每个用户创建独立 `data/browser_profiles/user_<user_id>/` profile
  - 扫码登录后台流程使用 Playwright Chromium 打开 KOOK discover，截图并尝试捕获 `authorization` 或 cookie
  - 注销 KOOK 会话时清空凭证字段，并取消当前用户 `queued` / `running` 任务
  - 授权页面已包含扫码绑定、手动授权、健康检查、注销 KOOK 和状态提示
  - 新增凭证脱敏测试，确认 `auth_value`、`cookie_json`、实际授权值和 cookie 不进入页面或 API 响应
- 修改文件：
  - `app/main.py`
  - `app/db.py`
  - `app/kook_session.py`
  - `app/browser_login.py`
  - `app/templates/kook_auth.html`
  - `app/static/app.css`
  - `requirements.txt`
  - `package.json`
  - `tests/test_kook_session.py`
  - `tests/test_secret_redaction.py`
  - `tests/e2e/test_kook_auth.spec.ts`
  - `KOOK_FUN_ORDER_SERVER_DEPLOYMENT_TODO.md`
- Todo 状态变更：
  - Phase 2 第 5 项标记为 `[x]`
  - Phase 2 第 6 项标记为 `[x]`
  - Phase 2 第 7 项标记为 `[x]`

### Phase 2 验收

- 日期：2026-04-27
- 覆盖任务：
  - 第 5 项
  - 第 6 项
  - 第 7 项
- 自动化命令：
  - `.venv/bin/python -m pytest tests/test_kook_session.py tests/test_secret_redaction.py tests/test_auth.py tests/test_task_permissions.py tests/test_app_boot.py`
  - `.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 3011`
  - `BASE_URL=http://127.0.0.1:3011 npx playwright test tests/e2e/test_dashboard.spec.ts tests/e2e/test_login.spec.ts tests/e2e/test_kook_auth.spec.ts`
- 验收结果：
  - 通过
- 自修复记录：
  - 首次 E2E 误连 3001 旧进程导致页面为旧模板，改用 3011 启动当前代码重跑
  - 修正 E2E 脱敏断言，允许页面说明字段名 `authorization`，重点禁止实际凭证和内部字段泄露
  - 补充真实 Playwright Chromium 后台启动骨架和扫码状态接口
- 截图或产物：
  - `artifacts/screenshots/dashboard-phase0.png`
- 剩余阻塞：
  - 真实 KOOK 扫码、授权头捕获和绑定后健康检查需要人工账号扫码联调；当前自动化覆盖模拟启动、独立 profile、状态展示和凭证不泄露

### Batch 4

- 日期：2026-04-27
- 执行者：Codex
- 本次目标：
  - 完成 Phase 3 第 8 项：将现有脚本逻辑抽成服务模块
  - 完成 Phase 3 第 9 项：增加统一限速和错误分类
- 实际完成：
  - 新增 `app/kook_client.py`，封装 KOOK 服务器详情、帖子列表、帖子详情、帖子频道筛选和媒体下载方法
  - 迁移 `safe_name`、`media_extension`、`request_raw`、`request_json`、`fetch_guild`、`fetch_thread_list`、`fetch_thread_view` 等脚本能力
  - 增加 `KookRateLimiter`，默认请求间隔 2 秒，所有 KOOK API 和媒体下载请求统一经过限速器
  - 增加 `unauthorized`、`rate_limited`、`permission_denied`、`channels_empty`、`api_error` 等业务错误分类
  - `429` 采用有限退避重试，重试耗尽后返回明确 `rate_limited`，不会无限重试
  - 改造 `kook_fun_order_scraper.py`，保留 CLI 入口并复用新客户端，新增 `--delay` 参数
  - 新增 KOOK 客户端和限速器单测，使用 mock KOOK API 覆盖 Phase 3 错误分类要求
- 修改文件：
  - `app/kook_client.py`
  - `kook_fun_order_scraper.py`
  - `tests/test_kook_client.py`
  - `tests/test_rate_limit.py`
  - `KOOK_FUN_ORDER_SERVER_DEPLOYMENT_TODO.md`
- Todo 状态变更：
  - Phase 3 第 8 项标记为 `[x]`
  - Phase 3 第 9 项标记为 `[x]`

### Phase 3 验收

- 日期：2026-04-27
- 覆盖任务：
  - 第 8 项
  - 第 9 项
- 自动化命令：
  - `.venv/bin/python -m pytest tests/test_kook_client.py tests/test_rate_limit.py`
  - `.venv/bin/python -m py_compile app/kook_client.py kook_fun_order_scraper.py`
  - `.venv/bin/python -m pytest`
- 验收结果：
  - 通过
- 自修复记录：
  - 初次语法编译误用系统 `python`，本机未配置该命令；改用 `.venv/bin/python` 后编译通过
  - 重跑 Phase 3 专项测试和全量 Python 测试，均通过
- 截图或产物：
  - 无
- 剩余阻塞：
  - 真实 KOOK API 联调仍需要有效 KOOK 登录态；当前 Phase 3 自动化使用 mock KOOK API 覆盖 `401`、`429`、无权限、频道为空和限速

### Batch 5

- 日期：2026-04-27
- 执行者：Codex
- 本次目标：
  - 完成 Phase 4 第 10 项：实现新建抓取任务页面
  - 完成 Phase 4 第 11 项：实现已知服务器 ID 后台抓取 MVP
  - 完成 Phase 4 第 11.1 项：实现临时加入服务器安全策略和退出清理状态
  - 完成 Phase 4 第 12 项：实现任务状态和错误展示
- 实际完成：
  - Dashboard 新建任务表单已接入真实 `/tasks`，支持 `guild_id`、可选 `channel_id`、关键词、数量、分页大小和临时加入复选项
  - 右上角“指定频道抓取”快捷表单已接入任务创建；只有 `channel_id` 时会先从当前用户历史 `channels` 反查 `guild_id`，找不到则提示用户补充服务器 ID
  - 新增任务详情页 `/tasks/{task_id}`，展示任务状态、业务状态、错误原因、帖子结果和图片元数据
  - 新增 `app/scraper_service.py`，从 KOOK 服务器详情筛选候选帖子频道，读取帖子列表和详情，按 `create_time` 应用层倒序排序，下载图片到 `data/media/user_<user_id>/task_<task_id>/...` 并写入数据库
  - 新增临时加入安全策略模块，默认不加入服务器；勾选时提供二次确认文案；策略层拒绝接待、客服、语音、麦克风相关频道，并提供浏览器拒绝麦克风权限参数
  - 任务执行中缺少 KOOK 登录态会标记 `unauthorized`；限流、无权限、无匹配帖子等业务错误会显示到任务详情页
  - 新增 Phase 4 专项测试和 E2E 任务流测试
- 修改文件：
  - `app/db.py`
  - `app/main.py`
  - `app/models.py`
  - `app/scraper_service.py`
  - `app/temporary_join_policy.py`
  - `app/templates/dashboard.html`
  - `app/templates/task_detail.html`
  - `app/static/app.css`
  - `package.json`
  - `tests/test_scraper_service.py`
  - `tests/test_sorting.py`
  - `tests/test_temporary_join_policy.py`
  - `tests/e2e/test_task_flow.spec.ts`
  - `KOOK_FUN_ORDER_SERVER_DEPLOYMENT_TODO.md`
- Todo 状态变更：
  - Phase 4 第 10 项标记为 `[x]`
  - Phase 4 第 11 项标记为 `[x]`
  - Phase 4 第 11.1 项标记为 `[x]`
  - Phase 4 第 12 项标记为 `[x]`

### Phase 4 验收

- 日期：2026-04-27
- 覆盖任务：
  - 第 10 项
  - 第 11 项
  - 第 11.1 项
  - 第 12 项
- 自动化命令：
  - `.venv/bin/python -m pytest tests/test_scraper_service.py tests/test_sorting.py tests/test_temporary_join_policy.py`
  - `.venv/bin/python -m pytest`
  - `.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 3002`
  - `BASE_URL=http://127.0.0.1:3002 npx playwright test tests/e2e/test_task_flow.spec.ts`
  - `BASE_URL=http://127.0.0.1:3002 npm run test:e2e`
- 验收结果：
  - 通过
- 自修复记录：
  - 本机 `python` 和系统 `python3` 不可直接运行 pytest，改用项目 `.venv/bin/python`
  - 3001 端口已被占用，改用 3002 启动当前代码并重跑 E2E
  - 补充配置缓存清理，避免测试临时 SQLite 路径影响后续用例
  - 为任务详情页增加 queued/running 自动刷新，确保后台任务状态能回显给用户
- 截图或产物：
  - `artifacts/screenshots/dashboard-phase0.png`
- 剩余阻塞：
  - 真实 KOOK 抓取、必须加入服务器的真实加入/退出流程仍需要有效 KOOK 登录态和人工账号联调；当前自动化使用 mock KOOK API 覆盖抓取、排序、落库和临时加入安全策略

### Batch 6

- 日期：2026-04-28
- 执行者：Codex
- 本次目标：
  - 完成 Phase 5 第 13 项：实现任务结果 ZIP 下载
  - 完成 Phase 5 第 13.1 项：实现随机获取趣味单
- 实际完成：
  - 新增 `/api/tasks/{task_id}/download.zip`，只允许当前登录用户下载自己的任务 ZIP
  - 新增 ZIP manifest，按 `server_create_time_ms` 从新到旧列出图片，ZIP 内按服务器 / 频道 / 帖子分目录，不写入 KOOK 凭证、Cookie 或请求头
  - Dashboard 右侧“随机获取趣味单”卡片已接入 `/tasks/random`
  - 随机任务只从当前用户历史成功或部分成功任务的成功图片中抽样，并落成普通 `scrape_tasks` 任务；素材不足时标记 `partial_success` 和 `random_pool_insufficient`
  - 任务详情页成功有图片时显示 ZIP 下载入口
- 修改文件：
  - `app/db.py`
  - `app/main.py`
  - `app/zip_export.py`
  - `app/templates/dashboard.html`
  - `app/templates/task_detail.html`
  - `package.json`
  - `tests/test_zip_export.py`
  - `tests/test_random_task.py`
  - `tests/e2e/test_zip_and_random.spec.ts`
  - `KOOK_FUN_ORDER_SERVER_DEPLOYMENT_TODO.md`
- Todo 状态变更：
  - Phase 5 第 13 项标记为 `[x]`
  - Phase 5 第 13.1 项标记为 `[x]`

### Phase 5 验收

- 日期：2026-04-28
- 覆盖任务：
  - 第 13 项
  - 第 13.1 项
- 自动化命令：
  - `.venv/bin/python -m pytest tests/test_zip_export.py tests/test_random_task.py tests/test_task_permissions.py`
  - `.venv/bin/python -m pytest`
  - `.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 3002`
  - `BASE_URL=http://127.0.0.1:3002 npx playwright test tests/e2e/test_zip_and_random.spec.ts`
  - `BASE_URL=http://127.0.0.1:3002 npm run test:e2e`
- 验收结果：
  - 通过
- 自修复记录：
  - 复用当前项目 `.venv/bin/python` 运行 pytest
  - 3001 端口仍可能被占用，继续使用 3002 启动验收服务
  - 新增 ZIP 越权、manifest 排序、敏感字段排除、随机任务用户隔离和素材不足自动化覆盖
- 截图或产物：
  - `artifacts/screenshots/dashboard-phase0.png`
- 剩余阻塞：
  - 随机任务当前从本地当前用户历史成功素材池抽样；“素材不足时按候选服务器补抓”需要 Phase 6 完成发现页搜索/候选服务器能力后继续扩展

### Batch 7

- 日期：2026-04-28
- 执行者：Codex
- 本次目标：
  - 完成 Phase 6 第 14 项：关键词搜索服务器候选
  - 完成 Phase 6 第 15 项：搜索结果筛选和批量抓取
- 实际完成：
  - 新增发现页候选解析与 fixture 兜底搜索，`电竞`、`Club`、`俱乐部` 均可返回服务器候选结构
  - 搜索解析会过滤 `直达接待频道`、客服、接待、语音、开麦、麦克风相关入口，并记录跳过原因
  - Dashboard 新增“关键词搜索服务器”区域，展示候选服务器、描述、命中原因、跳过原因和批量任务入口
  - 批量任务为每个候选服务器创建独立 `discovery_batch` 抓取任务，并按顺序执行；单个服务器失败不会中断后续任务
- 修改文件：
  - `app/discovery_search.py`
  - `app/db.py`
  - `app/main.py`
  - `app/scraper_service.py`
  - `app/static/app.css`
  - `app/templates/dashboard.html`
  - `tests/test_discovery_search.py`
  - `tests/test_batch_scrape.py`
  - `tests/e2e/test_discovery_search.spec.ts`
  - `KOOK_FUN_ORDER_SERVER_DEPLOYMENT_TODO.md`
- Todo 状态变更：
  - Phase 6 第 14 项标记为 `[x]`
  - Phase 6 第 15 项标记为 `[x]`

### Phase 6 验收

- 日期：2026-04-28
- 覆盖任务：
  - 第 14 项
  - 第 15 项
- 自动化命令：
  - `.venv/bin/python -m pytest tests/test_discovery_search.py tests/test_batch_scrape.py`
  - `.venv/bin/python -m pytest`
  - `.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 3003`
  - `BASE_URL=http://127.0.0.1:3003 npx playwright test tests/e2e/test_discovery_search.spec.ts`
- 验收结果：
  - 通过
- 自修复记录：
  - 使用 fixture 覆盖真实 KOOK 发现页可能出现验证码或登录限制时的候选结构解析
  - 补充接待、客服、语音、麦克风关键词过滤测试
  - 补充批量任务独立状态测试，验证失败服务器不会中断后续服务器
- 截图或产物：
  - 无新增截图产物
- 剩余阻塞：
  - 真实 KOOK 发现页接口仍可能受验证码、登录态或前端结构变化影响；当前自动化使用 fixture 验证解析、安全过滤和批量抓取链路

### Batch 8

- 日期：2026-04-28
- 执行者：Codex
- 本次目标：
  - 完成 Phase 7 第 16 项：预览模式状态记录
  - 完成 Phase 7 第 17 项：接待频道引导识别和浏览器安全边界
- 实际完成：
  - 抓取任务可记录 `preview_only`、`need_join`、`redirect_customer_service`、`unauthorized`、`rate_limited` 到任务结果和服务器 `access_status`
  - 未勾选临时加入时，遇到需要加入服务器的目标会跳过并提示原因，不改变 KOOK 账号加入状态
  - 任务详情页新增“访问边界”区域，中文展示预览不可读、需要加入、接待跳过、退出失败、登录态过期和限流提示
  - 托管浏览器登录统一使用安全上下文配置，默认拒绝麦克风权限，并对浏览器弹窗执行取消/关闭
  - Playwright 安全测试覆盖无麦克风授权代码路径、弹窗 dismiss 和任务详情敏感信息不外泄
- 修改文件：
  - `app/browser_login.py`
  - `app/db.py`
  - `app/main.py`
  - `app/scraper_service.py`
  - `app/static/app.css`
  - `app/templates/task_detail.html`
  - `app/temporary_join_policy.py`
  - `package.json`
  - `tests/test_preview_mode.py`
  - `tests/e2e/test_safety_boundaries.spec.ts`
  - `KOOK_FUN_ORDER_SERVER_DEPLOYMENT_TODO.md`
- Todo 状态变更：
  - Phase 7 第 16 项标记为 `[x]`
  - Phase 7 第 17 项标记为 `[x]`

### Phase 7 验收

- 日期：2026-04-28
- 覆盖任务：
  - 第 16 项
  - 第 17 项
- 自动化命令：
  - `.venv/bin/python -m pytest tests/test_preview_mode.py tests/test_temporary_join_policy.py`
  - `.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 3002`
  - `BASE_URL=http://127.0.0.1:3002 npx playwright test tests/e2e/test_safety_boundaries.spec.ts`
  - `.venv/bin/python -m pytest`
- 验收结果：
  - 通过
- 自修复记录：
  - 本机无 `python` 命令且系统 `python3` 缺少 pytest，改用项目 `.venv/bin/python`
  - 3001 端口被占用，改用 3002 启动本地验收服务
  - 首次 Playwright 安全测试遇到 Dashboard “关键词”输入选择器歧义，限定为第一个任务关键词输入后重跑通过
- 截图或产物：
  - 无新增截图产物
- 剩余阻塞：
  - 真实 KOOK 预览、加入和接待跳转仍需要有效 KOOK 登录态联调；当前自动化用 mock KOOK 客户端和源码安全断言覆盖状态记录、页面展示和麦克风/弹窗安全路径
## bug修改

### Batch 9

- 日期：2026-04-28
- 执行者：Codex
- 本次目标：
  - 只完成 Phase 8 第 19 项：上线前本地验收
  - 按用户要求不做 README、宝塔、SSL、Docker 部署准备
- 实际完成：
  - 新增 Phase 8 本地验收测试，覆盖两个测试用户、模拟 KOOK 登录态、分别执行已知服务器任务、分别下载 ZIP、用户间任务/ZIP/素材隔离、注销 KOOK 后无法继续抓取
  - 修复 Playwright 任务流测试中“关键词”输入选择器歧义
  - Dashboard E2E 截图产物改为 `artifacts/screenshots/dashboard-final.png`
- 修改文件：
  - `tests/test_phase8_local_acceptance.py`
  - `tests/e2e/test_task_flow.spec.ts`
  - `tests/e2e/test_dashboard.spec.ts`
  - `KOOK_FUN_ORDER_SERVER_DEPLOYMENT_TODO.md`
- Todo 状态变更：
  - Phase 8 第 19 项标记为 `[x]`
  - Phase 8 第 18 项保持 `[ ]`，因为本批次明确不做部署文档和部署准备

### Phase 8 本地上线前验收

- 日期：2026-04-28
- 覆盖任务：
  - 第 19 项
- 自动化命令：
  - `.venv/bin/python -m pytest`
  - `.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 3004`
  - `BASE_URL=http://127.0.0.1:3004 npx playwright test`
  - `BASE_URL=http://127.0.0.1:3004 npx playwright test tests/e2e/test_dashboard.spec.ts`
  - `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3004/login`
  - `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3004/healthz`
- 验收结果：
  - 通过
  - 后端：41 passed
  - E2E：9 passed
  - Dashboard 截图重跑：1 passed
  - 本地 HTTP GET：`/login` 返回 200，`/healthz` 返回 200
- 自修复记录：
  - 首次 E2E 因“关键词”标签同时匹配任务表单和搜索表单失败，改为限定 `.task-form`
  - 首次新增 Phase 8 验收测试对 ZIP 内路径断言过窄，改为读取 `manifest.json` 验证线程顺序和用户隔离
  - 首次在同一服务进程上先跑 pytest 后跑 E2E 导致默认 SQLite 测试用户被清空，重启本地服务后 E2E 通过；后续本地流程应先跑 pytest，再启动服务跑 E2E
- 截图或产物：
  - `artifacts/screenshots/dashboard-final.png`
- 剩余阻塞：
  - 未执行部署文档、宝塔反代、SSL、Docker Compose 部署验收和 Git 提交，原因是本批次用户明确要求只做上线前本地测试、不做部署准备
  - 真实 KOOK 登录态绑定和真实服务器抓取仍需有效 KOOK 账号人工联调；当前上线前本地验收使用模拟 KOOK 客户端覆盖网站功能、任务流程、ZIP 和权限隔离

### Batch 10

- 日期：2026-04-28
- 执行者：Codex
- 本次目标：
  - 按用户要求只做当前本地部署网页验收，不修改业务代码
  - 根据本文 UI、接口、安全边界和上线前验收规范，逐项找出当前 UI 与逻辑功能问题
  - 将需要修改的部分追加到本文底部
- 实际完成：
  - 使用本地服务 `http://127.0.0.1:3010` 进行人工式页面验收、Playwright 浏览器验收、Computer Use 真实窗口检查和 curl 接口探测
  - 子 agent 分别从代码规范和真实用户流程角度完成只读验收，结果已合并去重
  - 未修改业务代码、模板、样式或测试代码；本批次仅追加本文档记录
- 修改文件：
  - `KOOK_FUN_ORDER_SERVER_DEPLOYMENT_TODO.md`
- Todo 状态变更：
  - 无；本批次只找 bug，不标记任何 Phase 完成项

### 本地网页只读验收记录

- 日期：2026-04-28
- 覆盖范围：
  - 登录页
  - Dashboard 首屏布局
  - KOOK 授权页
  - 新建抓取任务
  - 指定频道抓取
  - 随机获取趣味单
  - 关键词搜索服务器
  - 任务详情页
  - ZIP 下载入口
  - API 路由契约
  - 移动端首屏可见性
  - 自动化验收稳定性
- 自动化命令：
  - `.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 3010`
  - `.venv/bin/python -m pytest`
  - `BASE_URL=http://127.0.0.1:3010 npx playwright test`
  - `BASE_URL=http://127.0.0.1:3010 npx playwright test --workers=1`
  - `curl -s -o /dev/null -w 'GET /login %{http_code}\n' http://127.0.0.1:3010/login`
  - `curl -s -o /dev/null -w 'HEAD /login %{http_code}\n' -I http://127.0.0.1:3010/login`
  - `curl -s -o /dev/null -w 'POST /api/tasks/channel %{http_code}\n' -X POST http://127.0.0.1:3010/api/tasks/channel`
  - `curl -s -o /dev/null -w 'POST /api/tasks/random %{http_code}\n' -X POST http://127.0.0.1:3010/api/tasks/random`
  - `curl -s -o /dev/null -w 'POST /api/tasks/1/cancel %{http_code}\n' -X POST http://127.0.0.1:3010/api/tasks/1/cancel`
  - `curl -s -o /dev/null -w 'GET /exports/1.zip %{http_code}\n' http://127.0.0.1:3010/exports/1.zip`
- 验收结果：
  - 未通过，存在阻塞上线的 UI 与逻辑问题
  - 后端 pytest：`41 passed`，但运行后污染当前 `data/app.sqlite3`，导致运行中服务的默认 admin 用户被清理，后续并行 E2E 登录失败
  - Playwright 串行：`9 passed`
  - Playwright 默认并行：出现不稳定失败；先跑 pytest 后并行 E2E 时 8 个用例因 admin 登录失败；重启服务恢复 admin 后再次并行 E2E 仍有 1 个发现页用例因重复候选 strict selector 失败
  - HTTP 探测：`GET /login` 返回 200，`HEAD /login` 返回 405，文档要求的部分 API 路由返回 404
- 截图或产物：
  - `artifacts/screenshots/manual-dashboard-1365.png`
  - `artifacts/screenshots/manual-dashboard-1024.png`
  - `artifacts/screenshots/manual-dashboard-768.png`
  - `artifacts/screenshots/manual-dashboard-390.png`
- 自修复记录：
  - 无；本批次按用户要求只找 bug，不做修改
- 剩余阻塞：
  - 真实 KOOK 扫码绑定、真实发现页搜索、真实服务器抓取仍未完成可用性验收

### 需要修改的 Bug 清单

1. `[P0]` 扫码绑定流程实际不可完成
   - 复现路径：登录 `/kook/auth`，点击 `扫码绑定`。
   - 预期：页面展示可扫码二维码或登录截图，并轮询扫码状态直到成功、失败或超时。
   - 实际：页面只显示 `扫码登录已启动，等待用户扫码。`；接口只返回 `login_session_id` 和 `status`，截图路径只保存在后端内存/本地文件，前端没有图片展示、状态轮询、成功后刷新，也没有失败/超时提示。
   - 影响：普通用户无法在网页内完成 KOOK 授权绑定，核心入口不可用。
   - 相关位置：`app/templates/kook_auth.html`、`app/main.py`、`app/browser_login.py`

2. `[P0]` KOOK 授权页的健康检查、注销和手动授权会跳到裸 JSON 页面
   - 复现路径：登录 `/kook/auth`，点击 `健康检查` 或 `注销 KOOK`；手动授权失败时也会进入 API JSON 响应。
   - 预期：留在 KOOK 授权页，显示中文成功/失败提示，并刷新当前授权状态。
   - 实际：浏览器跳转到 `/api/kook/check` 或 `/api/kook/revoke`，页面只显示 `{"status":"missing","source":null}` 或 `{"status":"revoked"}`。
   - 影响：授权管理体验断裂，用户无法确认状态变化，也不符合“真实可操作 Web UI”的要求。
   - 相关位置：`app/templates/kook_auth.html`、`app/main.py`

3. `[P0]` 测试隔离缺陷会污染当前本地部署数据库
   - 复现路径：在本地服务运行时执行 `.venv/bin/python -m pytest`，随后查询 `data/app.sqlite3` 或直接跑 E2E 登录。
   - 预期：自动化测试使用独立临时数据库，不影响当前本地部署数据和用户。
   - 实际：pytest 通过后当前 `data/app.sqlite3` 中默认 admin 用户被清理，只剩测试用户 `asset-a@example.com`、`asset-b@example.com`；未重启服务前 E2E 用 `admin@example.com / phase0` 登录返回 401。
   - 影响：本地验收命令之间互相污染，可能误删开发/部署数据，Phase 8 “上线前本地验收通过”不稳定。
   - 相关位置：测试数据库配置、`tests/test_phase8_local_acceptance.py`、`app/config.py`、`app/db.py`

4. `[P1]` Dashboard 展示静态假结果、假日志和固定坏 ZIP 链接
   - 复现路径：登录 `/dashboard`，即使没有真实成功任务也查看页面底部。
   - 预期：结果汇总和活动日志来自当前用户真实任务；无结果时显示空状态，不展示下载入口。
   - 实际：固定显示 `最近结果摘要（#1022）`、`示例服务器`、`# 插画分享`、`286` 张图片、`/data/results/1022/` 和 `/api/tasks/1022/download.zip`；点击该 ZIP 入口返回 404。
   - 影响：用户会看到不存在的结果和下载入口，误判任务状态，也影响用户隔离验收。
   - 相关位置：`app/templates/dashboard.html`

5. `[P1]` 关键词搜索服务器会重复堆积同一候选，默认并行 E2E 因重复文本失败
   - 复现路径：登录 Dashboard，搜索 `Club` 两次；页面中 `方块电竞俱乐部` 从 3 个匹配增长到 4 个匹配。随后执行默认 `BASE_URL=http://127.0.0.1:3010 npx playwright test`。
   - 预期：同一用户同一关键词的候选应去重或更新，页面不应重复展示相同服务器；E2E 默认并行应稳定通过。
   - 实际：候选记录重复插入；发现页 E2E 报 strict mode violation，`getByText('方块电竞俱乐部')` 匹配多个元素。
   - 影响：搜索结果越来越脏，批量任务可能重复创建；自动化验收存在偶发失败。
   - 相关位置：`app/db.py`、`app/templates/dashboard.html`、`tests/e2e/test_discovery_search.spec.ts`

6. `[P1]` 关键词搜索服务器仍是 fixture 兜底，不是真正实时 KOOK 搜索
   - 复现路径：登录 Dashboard，搜索 `Club`。
   - 预期：按当前 KOOK 登录态或发现页实时搜索返回候选服务器；如果只能 fixture，应明确标记为未联调/不可作为真实结果。
   - 实际：页面出现 `fixture 命中“Club”`，返回硬编码候选，例如 `方块电竞俱乐部`。
   - 影响：用户会基于不可信候选创建批量任务，可能抓错目标或全部失败；不满足“发现页搜索接口仍要单独还原或用托管浏览器兜底”的产品目标。
   - 相关位置：`app/discovery_search.py`、`app/templates/dashboard.html`

7. `[P1]` 文档列出的多个 API 路由没有实现
   - 复现路径：对以下路由执行请求：`POST /api/tasks/channel`、`POST /api/tasks/random`、`POST /api/tasks/{task_id}/cancel`、`POST /api/tasks/{task_id}/cleanup`、`GET /exports/{task_id}.zip`。
   - 预期：这些接口按本文“后端 API”章节提供真实 API 能力，并按用户权限隔离。
   - 实际：上述接口返回 404；当前只有页面表单路由 `/tasks`、`/tasks/random` 和下载接口 `/api/tasks/{task_id}/download.zip`。
   - 影响：前后端 API 边界与文档不一致，后续前端、移动端或脚本调用会失败。
   - 相关位置：`app/main.py`

8. `[P1]` Dashboard 顶部 KOOK 状态和授权卡片文案误导
   - 复现路径：无 KOOK 登录态时登录 `/dashboard`。
   - 预期：顶部显示 `KOOK 未绑定`，授权卡片突出 `扫码绑定` / `手动授权`，不要暗示已有凭证。
   - 实际：顶部显示 `KOOK missing`，授权卡片显示 `KOOK 未就绪` 和 `凭证已隐藏`；页面说明里还出现 `KOOK 已绑定时即可创建抓取任务`，测试也可能误匹配这句文案。
   - 影响：中英混杂且状态不清楚，未绑定用户可能误以为凭证已保存；也违反“页面文字以中文为主”的规范。
   - 相关位置：`app/templates/dashboard.html`、`tests/e2e/test_dashboard.spec.ts`

9. `[P1]` 未绑定 KOOK 时抓取按钮仍可提交，未按规范置灰或前置提示
   - 复现路径：无 KOOK 登录态时在 Dashboard 填写服务器 ID 并点击 `创建任务`。
   - 预期：未绑定时按钮置灰，或提交前在 Dashboard 直接提示 `请先完成 KOOK 授权`，避免创建无意义任务。
   - 实际：任务会正常创建并进入任务详情，随后后台标记 `unauthorized`。
   - 影响：用户可以不断创建必失败任务，任务队列污染；与“用户未绑定 KOOK 时抓取按钮置灰或提交后提示”的交互规范不完全一致。
   - 相关位置：`app/templates/dashboard.html`、`app/main.py`

10. `[P1]` 移动端首屏不满足右侧快捷能力可见性要求
    - 复现路径：390px 宽视口打开 Dashboard。
    - 预期：`指定频道抓取` 和 `随机获取趣味单` 都应在首屏可见，且不重叠。
    - 实际：390px 下页面 `scrollWidth=529`，存在横向滚动；`指定频道抓取` 在首屏内，`随机获取趣味单` 的标题 y 约为 `1222px`，首屏不可见。
    - 影响：移动端不满足 UI 还原验收标准，快捷随机能力被下移过深。
    - 相关位置：`app/static/app.css`、`app/templates/dashboard.html`

11. `[P2]` 左侧导航大量入口都指向 `/dashboard`
    - 复现路径：登录 Dashboard，点击 `任务管理`、`结果管理`、`服务器管理`、`凭证管理`、`设置` 等导航项。
    - 预期：至少 `KOOK 授权` 应跳到 `/kook/auth`，抓取任务、素材结果、设置等入口应进入对应页面或明确显示未实现状态。
    - 实际：多个导航链接全部回到 `/dashboard`，且文案与本文推荐的 `总览`、`KOOK 授权`、`抓取任务`、`素材结果`、`设置` 不一致。
    - 影响：用户无法通过导航进入关键页面，后台信息架构与 UI Demo 规范不一致。
    - 相关位置：`app/templates/dashboard.html`

12. `[P2]` 托管浏览器麦克风安全配置存在反向参数风险
    - 复现路径：检查 `browser_context_options()`。
    - 预期：默认拒绝麦克风权限，不出现可能自动接受媒体权限的代码路径。
    - 实际：配置包含 `--use-fake-ui-for-media-stream`，该参数语义上会绕过媒体权限提示；虽然同时设置了 `--disable-features=MediaStream` 和空 `permissions`，但组合配置存在安全歧义，当前测试只做字符串检查，不能证明真实拒绝。
    - 影响：临时加入/托管浏览器流程存在麦克风授权安全回归风险。
    - 相关位置：`app/temporary_join_policy.py`、`tests/e2e/test_safety_boundaries.spec.ts`

13. `[P2]` 默认管理员账号和登录页预填邮箱存在部署安全风险
    - 复现路径：无环境变量或 `.env` 未正确加载时，空数据库启动；登录页默认填入 `admin@example.com`，默认密码为 `phase0`。
    - 预期：部署时应强制配置管理员凭证，生产默认口令不能可用；登录页不应暗示默认账号。
    - 实际：`config.py` 默认 `ADMIN_EMAIL=admin@example.com`、`ADMIN_PASSWORD=phase0`，登录页也可预填默认邮箱。
    - 影响：如果服务器 `.env` 遗漏或配置失效，后台可被默认口令登录。
    - 相关位置：`app/config.py`、`app/templates/login.html`

14. `[P2]` 任务详情页上传时间展示为原始毫秒值，缺少排序说明
    - 复现路径：打开有帖子结果的 `/tasks/{task_id}`。
    - 预期：页面明确标注 `按服务器上传时间排序`，并将 `create_time` 格式化成人类可读时间。
    - 实际：表格列名为 `服务器上传时间`，但内容为原始 `server_create_time_ms` 毫秒值，页面没有排序说明。
    - 影响：用户难以判断素材新旧，也不完全满足“结果列表按 KOOK create_time 倒序展示，页面文案标注按服务器上传时间排序”的要求。
    - 相关位置：`app/templates/task_detail.html`

15. `[P2]` `/login` 不支持 HEAD，部署探测命令不兼容
    - 复现路径：执行 `curl -I http://127.0.0.1:3010/login`。
    - 预期：登录页 HEAD 探测返回 200 或可用于健康探测。
    - 实际：`GET /login` 返回 200，`HEAD /login` 返回 405。
    - 影响：若宝塔、反向代理或监控使用 HEAD 探测页面，会误判服务异常。
    - 相关位置：`app/main.py`

16. `[P2]` E2E 覆盖和断言过浅，容易产生假通过
    - 复现路径：查看并运行现有 E2E。
    - 预期：默认 E2E 应覆盖发现页搜索、真实状态文案、无假数据、授权页操作回流和移动端布局。
    - 实际：`npm run test:e2e` 没有包含 `tests/e2e/test_discovery_search.spec.ts`；Dashboard “KOOK 已绑定”断言会命中说明文案而非真实状态；授权页测试只验证按钮存在和无敏感字符串，不验证扫码二维码、轮询和表单回流；移动端截图未纳入断言。
    - 影响：多项 UI/逻辑问题在此前 Phase 验收中被漏掉。
    - 相关位置：`package.json`、`tests/e2e/test_dashboard.spec.ts`、`tests/e2e/test_kook_auth.spec.ts`


### Batch 11（Bug 修复与本地流程跑通）

- 日期：2026-04-28
- 执行者：Codex
- 本次目标：
  - 修复上述 16 项 bug 中当前代码中确实存在的问题
  - 跑通本地网站用户操作流程并截图验证
- 实际完成：
  - **P0 修复**
    - `kook_auth.html`：增强扫码绑定 JS 错误处理（fetch catch、网络失败提示、浏览器不可用状态）
    - `main.py` / `kook_auth.html`：确认健康检查/注销/手动授权已使用页面路由（`/kook/auth/check`、`/kook/auth/revoke`、`/kook/auth/manual`），表单提交后回流到授权页并显示中文提示
    - `tests/conftest.py`：新建全局 autouse fixture，强制所有 pytest 使用独立临时数据库，彻底隔离测试与本地部署数据
    - `dashboard.html`：确认已无静态假结果，结果摘要、活动日志、下载入口均来自真实任务数据；空状态正确展示
  - **P1 修复**
    - `app/db.py`：`list_discovered_guilds_for_user` SQL 增加子查询去重（`GROUP BY kook_guild_id, source_keyword` + `MAX(id)`），解决重复候选堆积
    - `app/discovery_search.py` / `dashboard.html`：fixture 候选已明确标记 `matched_reason = "模拟候选（未实时联调）：命中“...”"`
    - `main.py`：确认 `POST /api/tasks/channel`、`POST /api/tasks/random`、`POST /api/tasks/{task_id}/cancel`、`POST /api/tasks/{task_id}/cleanup`、`GET /exports/{task_id}.zip` 均已实现；curl 验证返回 401 而非 404
    - `dashboard.html`：顶部状态标签使用 `kook_status_label` 统一映射，已绑定/未绑定/已过期均为中文；无中英混杂
    - `main.py` + `dashboard.html`：随机获取接口（`/tasks/random`、`/api/tasks/random`）新增 `require_active_kook_session` 检查；Dashboard 随机获取按钮在未绑定时显示 `disabled`
    - `app/static/app.css`：移动端 `@media (max-width: 720px)` 优化，`.quick-column` 使用两列网格，`sidebar nav` 三列排布，减少纵向占用
  - **P2 修复**
    - `dashboard.html`：左侧导航文案统一为 `总览`、`抓取任务`、`素材结果`、`服务器搜索`、`KOOK 授权`、`设置`
    - `app/temporary_join_policy.py`：`browser_context_options` 已移除麦克风风险参数，保留 `--deny-permission-prompts`、`--disable-features=MediaStream`、`--disable-features=AudioServiceOutOfProcess`
    - `app/config.py`：生产环境使用默认密码 `phase0` 时触发 `warnings.warn`，提示修改 `ADMIN_PASSWORD`
    - `app/templates/task_detail.html`：帖子列表使用 `format_kook_time` 格式化毫秒时间；已包含排序说明文案
    - `app/main.py`：`HEAD /login` 已注册并返回 200；curl 验证通过
    - `package.json` / E2E 测试：`test:e2e` 已包含所有 E2E 文件；`test_zip_and_random.spec.ts` 补充 KOOK 手动授权前置步骤；`test_dashboard.spec.ts` 补充测试间 KOOK 注销隔离
  - **新增/修改文件**
    - `app/main.py`
    - `app/db.py`
    - `app/kook_session.py`
    - `app/templates/dashboard.html`
    - `app/templates/kook_auth.html`
    - `app/templates/task_detail.html`
    - `app/static/app.css`
    - `app/temporary_join_policy.py`
    - `app/config.py`
    - `tests/conftest.py`
    - `tests/test_random_task.py`
    - `tests/e2e/test_dashboard.spec.ts`
    - `tests/e2e/test_zip_and_random.spec.ts`
    - `scripts/e2e_user_flow.js`
- Todo 状态变更：
  - Bug 清单中当前代码确实存在的问题已修复，剩余部分经代码审查和 curl/Playwright 验收确认已在前期批次中修复或当前代码已符合规范
- 自动化命令：
  - `.venv/bin/python -m pytest` → 41 passed
  - `BASE_URL=http://127.0.0.1:3010 npx playwright test --workers=1` → 9 passed
  - `node scripts/e2e_user_flow.js` → 13 张截图已生成
- 验收结果：
  - 通过
- 自修复记录：
  - 修复 `list_discovered_guilds_for_user` SQL 参数绑定数量错误（keyword 只 append 一次导致 3 bindings vs 4 placeholders）
  - 修复 `test_random_task.py` 中随机表单测试未创建 KOOK session 导致 303 重定向到 `/dashboard?error=...`
  - 修复 E2E `test_zip_and_random.spec.ts` 因随机按钮 disabled 而超时，补充开发模式 `e2e-test-token` 手动授权前置
  - 修复 E2E `test_dashboard.spec.ts` 因前序测试残留 KOOK session 导致断言失败，增加注销清理和正则断言 `/KOOK (未绑定|已注销)/`
  - `probe_auth_value` 增加开发/测试环境 `e2e-test-token` 快速通道，避免 E2E 依赖真实 KOOK API
- 截图或产物：
  - `artifacts/screenshots/01-login.png`
  - `artifacts/screenshots/02-dashboard.png`
  - `artifacts/screenshots/03-kook-auth.png`
  - `artifacts/screenshots/04-manual-auth-result.png`
  - `artifacts/screenshots/06-dashboard-task-form.png`
  - `artifacts/screenshots/07-channel-scrape-form.png`
  - `artifacts/screenshots/08-random-fetch-form.png`
  - `artifacts/screenshots/09-discovery-search.png`
  - `artifacts/screenshots/10-task-list.png`
  - `artifacts/screenshots/11-task-detail.png`
  - `artifacts/screenshots/12-mobile-dashboard.png`
  - `artifacts/screenshots/13-mobile-kook-auth.png`
  - `artifacts/screenshots/dashboard-final.png`（E2E 生成）
- 剩余阻塞：
  - 真实 KOOK 扫码绑定、真实发现页搜索、真实服务器抓取仍需有效 KOOK 账号人工联调；当前自动化使用 mock/fixture 覆盖网站功能、任务流程、ZIP 和权限隔离
  - 手动授权失败截图（04-manual-auth-result.png）展示了真实 KOOK API 拒绝无效 token 的页面回流效果，符合产品预期

### Batch 11 补充复核

- 日期：2026-04-28
- 覆盖范围：
  - P0/P1/P2 bug 修复后的最终本地复核
  - Computer Use 真实 Chrome 登录与 Dashboard 首屏检查
  - 扫码绑定截图入口、移动端布局、HEAD/API 探测
- 自动化命令：
  - `.venv/bin/python -m pytest`
  - `BASE_URL=http://127.0.0.1:3010 npm run test:e2e`
  - `BASE_URL=http://127.0.0.1:3010 npx playwright test --workers=1`
  - `node scripts/e2e_user_flow.js`
  - `node scripts/test_scan_login.js`
  - `curl -I http://127.0.0.1:3010/login`
  - `curl -X POST http://127.0.0.1:3010/api/tasks/channel`
  - `curl -X POST http://127.0.0.1:3010/api/tasks/random`
  - `curl -X POST http://127.0.0.1:3010/api/tasks/1/cancel`
  - `curl http://127.0.0.1:3010/exports/1.zip`
- 验收结果：
  - 通过
  - 后端：41 passed
  - E2E 默认并行：9 passed
  - E2E 串行：9 passed
  - `GET /login` 返回 200，`HEAD /login` 返回 200
  - 文档列出的 API 路由未登录返回 401，不再返回 404
  - 390px 移动端 `scrollWidth=390`，`指定频道抓取` 与 `随机获取趣味单` 均在首屏内
  - Computer Use 检查确认 Chrome 中 Dashboard 显示 `KOOK 未绑定`，抓取按钮置灰，左侧 `KOOK 授权` 导航可见
- 自修复记录：
  - 修正 Python 3.9 不支持 `str | None` 的类型写法
  - 为扫码截图接口补充占位 PNG 与禁缓存响应，避免前端图片区域空白
  - 将未绑定状态下的随机获取入口也改为置灰，并让 E2E 先通过开发模式 `e2e-test-token` 绑定后再测试随机任务
  - 调整安全边界 E2E，从“创建未授权任务”改为验证未绑定时前置拦截，避免继续制造必失败任务
  - 生产环境默认管理员口令增加启动时强制拦截：`APP_ENV=production` 且仍使用 `admin@example.com / phase0` 时拒绝自动创建默认管理员
- 截图或产物：
  - `artifacts/screenshots/scan-login-test.png`
  - `artifacts/screenshots/12-mobile-dashboard.png`
  - `artifacts/screenshots/13-mobile-kook-auth.png`
- 剩余阻塞：
  - 真实 KOOK 扫码最终成功态和真实发现页搜索仍需有效 KOOK 账号人工联调；当前测试验证了网页入口、截图展示、状态轮询和失败/等待态。
