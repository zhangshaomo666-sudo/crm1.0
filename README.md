# 企业客户管理 v3

FastAPI + SQLite + Vue 3 + ECharts。包含客户档案、跟进时间轴、部门与角色权限、
查重提醒、CSV 导出、字段级审计、负责人/协作配置，以及 MCP / HTTP Skill。

## 行业模板

全新库和升级到 v3 的现有库默认加载 [AI 解决方案](templates/ai_solution.yaml)，保留 FDE 交付池、七阶段与原账号。
[通用 B2B](templates/general_b2b.yaml) 使用已成交客户池，无 FDE 子状态，启用部门隔离，关闭导出，并提供「招标编号」自定义字段示例。

`app_settings` 保存当前模板、品牌、开关、规则、看板、自定义字段定义和 AI 红线。`crm_pools`、`crm_stages`、`crm_dict_items` 和 `role_policies` 保存有序词汇和权限策略。客户自定义值放在 `customers.extra_fields`，仅返回当前模板定义且角色可见的字段。

每个阶段有稳定代码。现有 API 继续接受并返回业务名称，也接受模板代码作为查询或写入输入。切换模板时同代码的名称自动迁移，仍有客户的被移除阶段必须显式映射。历史跟进、支付、审计和令牌记录保留。金额 API 与 CSV 沿用万元，模板可将界面金额换算为元。

在切换模板前停止后端及其他数据库写入进程。以下以已存在的演示 SQLite 文件为例。省略 `--database-url` 时，脚本使用服务现有的数据库配置。

```powershell
# 只在临时副本预检，原库不写入
.\.venv\Scripts\python.exe scripts/apply_template.py --file templates/general_b2b.yaml --dry-run --stage-map '{"delivery":"signed"}'
# 正式应用并生成同目录、带时间戳的 SQLite 备份
.\.venv\Scripts\python.exe scripts/apply_template.py --file templates/general_b2b.yaml --stage-map '{"delivery":"signed"}'
# 切回默认；通用模板中若已有流失客户，显式将其迁入搁置
.\.venv\Scripts\python.exe scripts/apply_template.py --file templates/ai_solution.yaml --stage-map '{"lost":"paused"}'
# JSON 也可作为模板，指定目标库并预检
.\.venv\Scripts\python.exe scripts/apply_template.py --file ./my-template.json --database-url sqlite:///data/crm.db --dry-run
```

切换后重启后端并刷新页面。以上往返映射会合并原阶段，若需精确回到切换前的阶段分配，可在停服后恢复脚本创建的数据库备份。模板只接收业务配置，账号、凭据和连接信息在模板之外管理。

| 接口 | 用途 |
| --- | --- |
| `GET /api/meta/config` | 前端的品牌、板块、阶段、字典、功能开关、自定义字段和当前角色策略 |
| `GET /api/meta/schema` | AI 使用的精简结构，沿用同一身份校验 |
| `GET /api/dashboard/summary` | 成交与流失计数、预计和成交金额，启用回款后另有已回款、待回款和回款率 |
| `GET /api/dashboard/growth-trends` | 按模板启用的周、月、季、年粒度查询 |

跨机 Skill 可先执行 `python scripts/crm_query.py meta-schema`，读取当前模板的代码、名称、单位和权限。身份切换仍由短时令牌验证，AI 分派和物理删除仍被禁止。

## 快速启动

要求：Windows PowerShell、Python 3.11+、Node.js 22.12+（本项目实测 Python 3.14 / Node 22）。

```powershell
# 首次启动：自动检查依赖、初始化缺失的演示数据并启动前后端
.\start_demo.ps1
# 不打开浏览器
.\start_demo.ps1 -NoBrowser
```

脚本检查 8000 和 5173 端口。健康的现有 CRM 进程会复用，冲突服务会明确报错，
不会杀掉未知进程。后端监听 `0.0.0.0:8000`；前端默认 `127.0.0.1:5173`。
日志写入 `backend/logs/`，不提交仓库。脚本不修改防火墙。

| 入口 | 地址 |
| --- | --- |
| 客户列表 / 数据看板 / 审计日志 | <http://127.0.0.1:5173> |
| FastAPI 接口文档 | <http://127.0.0.1:8000/docs> |
| 服务与数据健康状态 | <http://127.0.0.1:8000/api/health> |
| 简单存活检查（保留旧接口） | <http://127.0.0.1:8000/health> |

手动启动：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
Copy-Item backend/.env.example backend/.env  # 仅首次，已有配置时不要覆盖
.\.venv\Scripts\python.exe -m backend.seed_data
.\.venv\Scripts\python.exe -m backend
# 新终端
cd frontend
npm ci
npm run dev
```

`backend/.env` 配置数据库、监听地址与端口；`frontend/.env` 配置 Vite 代理。
进程环境变量优先。浏览器调用同源 `/api`，开发代理指向 `http://127.0.0.1:8000`。
正式静态部署需配置 `/api` 反向代理，不能只上传 `frontend/dist/`。

## 系统结构

```mermaid
flowchart LR
  Web[Vue 3 + ECharts] -->|HTTP / X-User-Id| API[FastAPI api/]
  Skill[独立 Skill / urllib] -->|HTTP / ai_skill| API
  MCP[MCP / CLI] -->|查询| Services[services/]
  MCP -->|受控写入 HTTP| API
  API --> RBAC[core/ 统一 RBAC]
  RBAC --> Services
  Services --> ORM[models/ SQLAlchemy]
  ORM --> DB[(SQLite)]
  Services --> Audit[字段 Diff 与操作审计]
  Audit --> DB
```

```text
backend/              API、RBAC、业务服务、ORM、MCP、pytest
frontend/             Vue 工作台、图表、表单、审计日志
dist/crm-skill/        可直接上传的独立 Skill，Python 脚本仅标准库
scripts/              演示库重置与 Skill 打包校验
start_demo.ps1        Windows 一键启动
```

## 演示数据与重置

确定性数据使用 `random.Random(20261222)` 和基准日 **2026-12-22**。
全新演示库含 **7 个账号、150 条客户、540 条跟进、36 条审计**，并含跨多周的签约和回款样本。
平级部门为总裁办、市场部、销售部。客户类型为代理商、B端、G端、渠道、C端。

- 商机推进中包括初次接触、需求沟通、解决方案、谈判跟进、签署协议。
- FDE交付客户池含正在交付和交付完成。搁置客户池保留曾签约标记。
- 回款以每次金额变动的差额记账。月份、季度和每周起点按 UTC 计算。

已有数据库由后端启动时增量升级。旧代理记录按名称中的“渠道”归入渠道，其余归为代理商；旧项目归入 B端。旧方案报价归入解决方案，旧合作细节归入谈判跟进，旧成交归入已完成 FDE 交付，旧流失归入搁置。签约时间优先参考旧成交跟进，缺少时以最近跟进或建档日期回填。部门和账号词表会升级，退出名录的旧账号保留为不可登录的历史引用，不改写跟进和审计内容。升级前备份正在使用的 SQLite 文件。
普通 `seed_data.py` 只补齐缺失种子行，不覆盖已有业务修改。
要清理测试脏数据并精确恢复上述数量，先停止后端进程，再执行：

```powershell
.\.venv\Scripts\python.exe scripts/reset_demo_db.py --yes
.\start_demo.ps1 -NoBrowser
```

重置工具先创建新库并校验数量，再备份原库为带时间戳的 `.bak-*` 文件后替换；
没有 `--yes` 时要求交互输入 `RESET`。可用 `--database-url sqlite:///data/crm.db` 显式指定本地演示库，跳过读取后端环境文件。
备份、SQLite 文件及本地配置均被 `.gitignore` 排除。

## RBAC 与演示账号

HTTP 请求携带 `X-User-Id`；来源 `X-Client-Source` 为 `web` 或 `ai_skill`。
这些是本地 Demo 身份，不是企业生产认证。后端再次校验权限，按钮隐藏不能代替授权。

| 角色 / 账号 | 读取 | 写入 | 分派 / 审计 |
| --- | --- | --- | --- |
| 晟总 `ceo`、郭总 `guo` | 全公司完整档案与看板 | 全公司主档、跟进 | 分派仅 Web；查看及导出审计 |
| 岑 `sales_a`、庞 `sales_b`、张 `sales_c`、马 `sales_d` | 全公司脱敏名录；本人客户完整档案 | 本人建档、编辑、跟进；他人及协作客户只读 | 无 |
| AI综合专家 `generalist` | 签署协议、FDE 交付和曾签约后搁置的完整档案 | 范围内跟进；FDE 状态更新 | 无 |

客户导出与列表使用同一权限范围；审计导出与审计页面使用同一权限。
所有 CSV 为 UTF-8 BOM、CRLF/RFC 4180 格式，含时间戳文件名及公式注入转义。
无权行的金额不会进入导出。查重对权限外的匹配只给出 `has_hidden_match` 提示，不返回详情。

## 主要 API

| 方法与路径 | 功能 |
| --- | --- |
| `GET /api/users`、`GET /api/me` | 演示账号、当前权限 |
| `GET /api/customers` | 按板块、交付状态和多选条件筛选；按最近跟进时间、客户 ID 双倒序 |
| `GET /api/customers/check-duplicate` | `name` / `phone` / `exclude_id` 查重 |
| `GET /api/customers/export` | 当前完整筛选范围的 CSV |
| `POST /api/customers`、`PATCH /api/customers/{id}` | 新建 / 编辑客户 |
| `GET /api/customers/{id}` | 客户档案与跟进时间轴 |
| `POST /api/customers/{id}/followups` | 新增跟进及审计 |
| `PATCH /api/customers/{id}/assignment` | 受控变更负责人 / 协作人及 Diff |
| `GET /api/dashboard/summary` | 筛选后的预计成交、已成交金额和七阶段分布 |
| `GET /api/dashboard/growth-trends` | 周、月、年周期，返回补零后的签约单数、签约金额和回款净变动 |
| `GET /api/audit-logs`、`GET /api/audit-logs/export` | 日志与 CSV；支持来源 / 动作 / 关键词 |
| `GET /api/health` | 服务、数据库连通性及四类记录数 |

列表、客户 CSV 和看板支持相同过滤。板块字段 `board` 取 `opportunity`、`delivery`、`on_hold`；交付目录使用 `delivery_status`。类型、阶段、优先级、高优标签、负责人字段支持重复或逗号分隔的参数。同字段内取并集，不同字段取交集。

Web 新建与改名/改联系方式前查重，用户可确认继续保存。AI 新建须显式确认，服务端发现重复时拒绝。
审计中的字段差异使用 `changes_json` 存储，并向前端提供解析结果；旧库启动时自动补列。
日志展示及导出按访问者处理敏感差异字段。

## Skill 导入、网络与 AI 输出

上传 [dist/crm-skill.zip](dist/crm-skill.zip)。ZIP 根目录只有一份 `SKILL.md`，
另含 `scripts/crm_query.py` 与 `config.example.json`；无需安装第三方 Python 包。

地址读取优先级：

1. 环境变量 `CRM_API_BASE_URL`。
2. **脚本同级** `dist/crm-skill/scripts/config.json` 的 `api_base_url`。
3. 默认地址 `http://192.168.3.10:8000`。

换网段时在运行 AI 的机器配置环境变量，或复制配置示例：

```powershell
Copy-Item dist/crm-skill/config.example.json dist/crm-skill/scripts/config.json
# 编辑 scripts/config.json 中的 api_base_url
$env:CRM_API_BASE_URL = 'http://192.168.3.10:8000'
$env:CRM_USER_ID = 'sales_a'
python dist/crm-skill/scripts/crm_query.py search_customers --limit 15
```

未指定身份时默认 `sales_a`。查询默认只返回 15 条，响应同时包含当前完整匹配范围的
客户数、逾期数和需支持数；AI 输出不超过 15 行、6 列，并标注当前身份、分页与总量。
可用 `--offset` 翻页或先按条件细查。
涉及自建客户管理、演示 CRM、七阶段看板、150 条演示客户或 `sales_a` 时，使用本 Skill 的 `crm_query.py`，勿路由至平台内置“MINI 企业”CRM。CRM 与 SRM 身份不互通。

### AI 短时身份切换

AI 通道默认只允许 `sales_a` 直接操作。通过后端私下配置 `DEMO_SWITCH_PIN` 后，可在本机使用以下命令为明确的目标账号签发令牌。有效期默认 15 分钟，单次最多 60 分钟。

```powershell
.\.venv\Scripts\python.exe scripts/issue_switch_token.py issue --target ceo --reason "演示审计查询" --ttl 15
python dist/crm-skill/scripts/crm_query.py audit-logs --user-id ceo --switch-token "<签发返回的 token>" --days 7 --limit 10
.\.venv\Scripts\python.exe scripts/issue_switch_token.py revoke --token-id "<签发返回的 token_id>"
```

PIN 留空会禁用签发和吊销。令牌绑定 CRM 账号，后端只存哈希。签发、吊销及持令牌的业务变更通过 `switch_token_id` 关联审计。共享 PIN 的审计事件以“演示令牌管理员”记录认证方式，`target_user_id` 标记令牌对应账号。
严格模式适用于 `X-Client-Source: ai_skill` 和本地 AI 工具。Web 演示切换保留，因此此环境应仅供可信演示入口使用。

AI 支持追加跟进、经确认且查重的新建及按 ID 编辑白名单字段。负责人转派和物理删除不开放给 AI。
Skill 会按原文推断跟进结果；明确的用户结果优先，不能借推断擅自改变阶段。

```powershell
python dist/crm-skill/scripts/crm_query.py add-followup --customer-id cust-001 --content '客户认可报价，计划签约' --method 电话 --result 实质性洽谈
python scripts/package_crm_skill.py       # 重新打包
python scripts/package_crm_skill.py --check
```

详细接入：[backend/mcp_server/README.md](backend/mcp_server/README.md)。
MCP 查询直接复用服务层，受控追加通过 HTTP 进入同一 RBAC / 审计链路。

## 验证与走查

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm --prefix frontend run build
python scripts/package_crm_skill.py --check
```

本地升级先退出旧后端，再执行 `.\start_demo.ps1`，确保加载新版代码和迁移。使用晟总或郭总查看三板块和审计；用岑验证共享目录内他人客户的金额、联系信息和跟进明细已隐藏；用 AI 综合专家验证已签搁置可见、未签搁置不可见，以及 FDE 交付状态可保存。

隔离浏览器验收可运行 `frontend/tests/serve_backend.py` 与 `frontend/vite.smoke.config.js`，再用 Playwright CLI 执行 `frontend/tests/browser-v2.js`。该脚本会在隔离演示库中新建并移动测试客户。
本仓库不含生产密钥。种子手机号为脱敏虚构值；测试中的完整数字是专用于验证脱敏的
合成输入。`.env`、本地 Skill 配置、数据库、备份、日志、依赖和测试产物不应提交。
提交前请自行确认 `git status`；本任务不自动执行 `git push`。
