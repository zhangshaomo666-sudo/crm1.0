# 企业客户管理 Demo

FastAPI + SQLite + Vue 3 + ECharts。包含客户档案、跟进时间轴、部门与角色权限、
查重提醒、CSV 导出、字段级审计、负责人/协作配置，以及 MCP / HTTP Skill。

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
  MCP -->|受控追加跟进 HTTP| API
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
新建干净演示库含 **18 个账号、150 条客户、540 条跟进、36 条审计**。
保留原 10 个账号及 `cust-001`～`cust-015` 锚点客户的 ID、归属和核心协作关系。演示客户使用自然风格的虚构名称。

- 销售一部沿用 `sales` 部门 ID，并包含 `sales_east` 子部门。
- 销售二部沿用 `operations` 部门 ID。两个销售部门负责人互不跨部查看客户。
- 八名业务员为 `sales_a`～`sales_h`；支持人员与市场人员也有独立角色。
- 类型：项目 45、代理 55、C端 50。阶段分布为 30 / 28 / 24 / 18 / 12 / 18 / 10 / 10。
- 基准日有约 30 条近七天跟进、22 条非终态逾期客户、20 条需支持客户。
- 时间戳存储 UTC，前端显示北京时间；逾期按当前 UTC 日期动态判断。
  日后查看固定历史演示数据时，逾期和最近七天数量会随真实日期变化。

普通 `seed_data.py` 只补齐缺失种子行，不覆盖已有业务修改。
要清理测试脏数据并精确恢复上述数量，先停止后端进程，再执行：

```powershell
.\.venv\Scripts\python.exe scripts/reset_demo_db.py --yes
.\start_demo.ps1 -NoBrowser
```

重置工具先创建新库并校验数量，再备份原库为带时间戳的 `.bak-*` 文件后替换；
没有 `--yes` 时要求交互输入 `RESET`。可用 `--database-url` 显式指定测试数据库。
备份、SQLite 文件及本地配置均被 `.gitignore` 排除。

## RBAC 与演示账号

HTTP 请求携带 `X-User-Id`；来源 `X-Client-Source` 为 `web` 或 `ai_skill`。
这些是本地 Demo 身份，不是企业生产认证。后端再次校验权限，按钮隐藏不能代替授权。

| 角色 / 账号示例 | 客户范围 | 主档 / 跟进 | 分配负责人和协作人 | 审计 |
| --- | --- | --- | --- | --- |
| 决策层 `chairman` | 全公司 | 主档只读；可追加批示 | 允许 | 允许 |
| 公司负责人 `ceo` | 全公司 | 可编辑 / 跟进 | 允许 | 允许 |
| 部门负责人 `sales_director`、`sales_director_b` | 本部及子部门 | 范围内编辑 / 跟进 | 仅本部及子部门 | 禁止 |
| 一线 `sales_a`～`sales_h` | 本人及显式协作 | 本人可编辑 / 跟进；协作只读且隐藏金额 | 禁止 | 禁止 |
| 售前 `presales` 等 | 指派给本人的支持客户 | Web 可技术反馈；AI 写入禁止；金额隐藏 | 禁止 | 禁止 |
| 市场 `marketing` 等 | 自己录入的线索 | 未分配前可编辑；跟进禁止；金额隐藏 | 禁止 | 禁止 |
| 系统管理员 `sysadmin` | 无普通业务读取权限 | 不可编辑主档 / 跟进 | 管理入口允许分配，不返回敏感业务资料 | 允许 |

客户导出与列表使用同一权限范围；审计导出与审计页面使用同一权限。
所有 CSV 为 UTF-8 BOM、CRLF/RFC 4180 格式，含时间戳文件名及公式注入转义。
无权行的金额不会进入导出。查重对权限外的匹配只给出 `has_hidden_match` 提示，不返回详情。

## 主要 API

| 方法与路径 | 功能 |
| --- | --- |
| `GET /api/users`、`GET /api/me` | 演示账号、当前权限 |
| `GET /api/customers` | 分页列表与完整筛选范围的风险统计 |
| `GET /api/customers/check-duplicate` | `name` / `phone` / `exclude_id` 查重 |
| `GET /api/customers/export` | 当前完整筛选范围的 CSV |
| `POST /api/customers`、`PATCH /api/customers/{id}` | 新建 / 编辑客户 |
| `GET /api/customers/{id}` | 客户档案与跟进时间轴 |
| `POST /api/customers/{id}/followups` | 新增跟进及审计 |
| `PATCH /api/customers/{id}/assignment` | 受控变更负责人 / 协作人及 Diff |
| `GET /api/dashboard/summary` | 全量筛选 KPI 与图表数据 |
| `GET /api/audit-logs`、`GET /api/audit-logs/export` | 日志与 CSV；支持来源 / 动作 / 关键词 |
| `GET /api/health` | 服务、数据库连通性及四类记录数 |

新建与编辑前执行查重，重复是提醒而不是数据库唯一约束。用户可确认继续保存。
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

仅允许 AI 追加跟进和明确指定的阶段 / 下次日期修改，不暴露删除、转派或任意主档修改。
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

推荐走查：公司负责人查看 150 条并翻页 / 导出 → 业务员尝试查重权限外客户 →
新建重复客户确认提醒 → 编辑并查看字段 Diff → 转移负责人 / 协作人 →
售前查看金额隐藏 → 两部门负责人分别查看范围 → 管理员查看和导出审计 → AI 追加跟进。

本仓库不含生产密钥。种子手机号为脱敏虚构值；测试中的完整数字是专用于验证脱敏的
合成输入。`.env`、本地 Skill 配置、数据库、备份、日志、依赖和测试产物不应提交。
提交前请自行确认 `git status`；本任务不自动执行 `git push`。
