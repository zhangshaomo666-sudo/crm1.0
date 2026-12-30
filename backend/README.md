# CRM 后端与 AI 查询能力

当前包含 FastAPI、SQLite、统一权限引擎、MCP/CLI 查询和测试。需求来源是当前仓库中的
`docs/prd.md`（CRM PRD）和 `docs/code_artifact.md`（系统架构）。

## 启动（PowerShell，在项目根目录执行）

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
# 已提供本地 backend/.env；新检出项目时从示例创建：
Copy-Item backend/.env.example backend/.env
.\.venv\Scripts\python.exe -m backend.seed_data
.\.venv\Scripts\python.exe -m backend
```

默认配置可在 `backend/.env` 修改：数据库地址 `DATABASE_URL`、监听地址 `HOST`、
端口 `PORT`、名称 `APP_NAME`、演示身份开关 `DEMO_AUTH_ENABLED`。
进程环境变量优先于 `.env`。数据库与端口必须配置，不在代码中回退到固定值。
相对 SQLite 路径始终以 `backend/` 为基准；示例会创建 `backend/data/crm.db`。
`.env`、数据库和虚拟环境均由根目录 `.gitignore` 排除。

示例配置下可访问：

- Swagger：<http://127.0.0.1:8000/docs>
- 健康检查：`GET /health`

`requirements.lock.txt` 记录本次 Windows / Python 3.14 实测的精确依赖版本；
需要复现该环境时可用它代替 `requirements.txt` 安装。

## 结构与复用边界

```text
backend/
  api/          HTTP 路由、请求头身份解析与数据库会话注入
  core/         环境配置、数据库连接、统一 RBAC、业务异常和 UTC 时钟
  services/     客户查询、跟进写入、实时看板；不依赖 FastAPI
  models/       SQLAlchemy ORM 与七类角色/业务枚举
  schemas/      Pydantic 入参及安全的用户输出
  tests/        独立内存 SQLite 的权限与联动测试
  mcp_server/   官方 MCP SDK stdio 服务、CLI 与共用查询适配
  seed_data.py  幂等模拟数据初始化
  main.py       应用工厂与 ASGI 入口
```

核心表为 `users`、`customers`、`followup_logs`；另有 `departments` 与
`customer_collaborators`，分别支撑部门树继承和显式客户协作。
MCP/CLI 直接调用 `services/` 并传入已验证的数据库 `User`，复用同一套
`core/rbac.py`。本项目实际路径是 `backend/services/`，不另建重复的
`backend/app/services/`。Vue 3 前端位于 `frontend/`，启动方式见
[前端 README](../frontend/README.md)。新建及编辑客户通过 `POST /api/customers` 与
`PATCH /api/customers/{customer_id}` 调用同一服务层，服务端验证角色、数据范围和字段权限。

## AI 查询（阶段 2）

已提供 PRD 的五个只读工具：`list_recent_customers`、`search_customers`、
`get_customer_detail`、`get_overdue_followups`、`get_pipeline_summary`。
五个查询工具仍使用只读 SQLite 连接；新增的 `add-followup` 通过 HTTP 调用
FastAPI 的跟进接口，并强制携带 `X-Client-Source: ai_skill`。
默认身份依次取显式参数、`CRM_USER_ID`、兼容配置 `CRM_DEMO_USER_ID`；均未配置时使用
`sales_a`。显式传入的无效身份仍会拒绝。

```powershell
# MCP stdio，由客户端托管；不需要 FastAPI 已启动
.\.venv\Scripts\python.exe -m backend.mcp_server
# CLI：stdout 为单个 JSON，失败返回非零退出码
.\.venv\Scripts\python.exe -m backend.mcp_server.crm_cli list_recent_customers --user-id sales_a --days 7
.\.venv\Scripts\python.exe -m pytest backend/tests/test_ai_tools.py -q
```

连接配置、参数和返回值见 [MCP / CLI 说明](mcp_server/README.md)。
AI 助理 Prompt 见 [crm_skill.md](../skill/crm_skill.md)，支持技能目录导入的客户端可加载
`skill/`。示例配置不会自动安装到当前 AI 助理。

## 审计与受控 AI 写入

`audit_logs` 记录操作时间、操作人快照、来源、动作、目标及摘要。
新建客户、编辑主档、新增跟进均在同一事务中写入审计，业务失败不会留下成功审计。
初始化脚本会幂等插入 4 条演示日志，已有业务数据保持不变。

`GET /api/audit-logs` 只允许决策层、公司负责人、系统管理员，可用 `source`、`action`、
`offset`、`limit` 筛选和分页。其他业务角色返回 403。摘要只包含操作及字段名，
不复制联系方式、金额或跟进正文。

Web 默认来源为 `web`，也可显式发送 `X-Client-Source: web`。AI 追加跟进仅允许
`content`、`followup_method`、`result`、`stage_after`、`next_followup_at`，
不接受操作人、负责人、金额或其他主档字段。未传阶段和日期时保留原值。
AI 入口拒绝售前支持、协作客户和其他无权角色；Web 售前技术反馈的原有权限保留。
MCP、CLI 及独立 Skill 均不提供删除工具或删除命令。

可上传包为 `dist/crm-skill.zip`，默认 HTTP 地址保持 `http://192.168.3.10:8000`：

```powershell
python dist/crm-skill/scripts/crm_query.py add-followup --customer-id cust-001 --content "已确认需求" --method 电话 --result 需再跟进
python scripts/package_crm_skill.py --check
```

## 演示账号与规则

每次 HTTP 业务请求必须携带 `X-User-Id`。`GET /api/users` 仅在演示开关开启时
提供启用账号的安全基础信息，便于后续身份切换器使用。演示开关关闭时无法通过请求头登录。
这是一套本地演示身份机制，上线前须替换为实际认证机制。

| X-User-Id | 角色 | 客户范围 |
| --- | --- | --- |
| `ceo` / `guo` | 总负责人 | 全公司完整档案、Web 分派与审计 |
| `sales_a` / `sales_b` / `sales_c` / `sales_d` | AI 专家 | 共享脱敏名录，本人负责客户可完整查看和写入 |
| `generalist` | AI综合专家 | 已签、FDE交付和曾签约后搁置的完整档案；可追加跟进与编辑 FDE 子状态 |

专家不能查看他人客户的金额、联系方式、内部备注或跟进明细。汇总金额和成长趋势按本人负责客户过滤。
越权详情与不存在客户均返回 `404`；操作权限不足返回 `403`；
未提供有效身份返回 `401`；入参不合法返回 `422`。

## HTTP 接口

| 方法 / 路径 | 用途 |
| --- | --- |
| `GET /api/users` | 演示身份列表 |
| `GET /api/me` | 当前身份 |
| `GET /api/customers` | 权限内客户列表与总数 |
| `GET /api/customers/{customer_id}` | 主档及全部倒序跟进记录 |
| `POST /api/customers/{customer_id}/followups` | 新增跟进；自动绑定操作人 |
| `GET /api/dashboard/summary` | 权限内预计成交、已成交金额和七阶段分布 |
| `GET /api/dashboard/growth-trends` | 按 UTC 周、月或年返回完整周期；`period` 分别用 YYYY-Www、YYYY-MM 或 YYYY |

列表支持 `keyword`、`customer_type`、`stage`、`priority`、`owner_id`、
`department_id`、`source_channel`、`need_support`、`last_followup_from`、
`last_followup_to`、`overdue`、`due_today`，以及 `offset`、`limit`（1–200）。
板块由 `board` 指定：`opportunity`、`delivery`、`on_hold`。交付目录用 `delivery_status`。类型、阶段、优先级、高优标签和负责人支持重复参数和逗号分隔。

示例：

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/customers?overdue=true' -Headers @{'X-User-Id'='sales_a'}

$body = @{
  followup_method = '电话'
  content = '已核对需求，待发送演示方案。'
  result = '需再跟进'
  next_plan = '发送方案'
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/customers/cust-001/followups' -Headers @{'X-User-Id'='sales_a'} -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($body))
```

金额单位为万元。时间在数据库中使用无时区 UTC；带偏移的输入会先转换为 UTC，
日期筛选、“今天”、本月和逾期计算也统一使用 UTC。
`created_at` 由服务端记录且不可修改。新建时可传 `last_followup_at`，留空则使用建档时间。新增跟进可传 `followup_at`，留空则使用当前时间；旧 Web 调用仍可使用 `followup_date`。补录旧记录不会倒退主档时间、阶段或计划。
省略 `next_followup_at` 保留原计划，显式传 `null` 清空计划；AI 综合专家填写的建议日期记录在跟进中。拒绝未来跟进时间。
逾期指下次日期早于今天且阶段不为“FDE交付 / 搁置”。

## 模拟数据与测试

种子包含 7 个账号、150 条客户、540 条历史跟进、36 条审计及回款流水。
固定基准日为 2026-12-22；覆盖逾期、今日待跟进、未来计划、终态、支持指派、协作、板块流转和已签转搁置样本。
重复执行种子不覆盖已有数据。清理测试数据可先停后端，运行
`python scripts/reset_demo_db.py --yes`；具体工程化启动和角色表见根目录 `README.md`。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
# 留存 JUnit 报告：
.\.venv\Scripts\python.exe -m pytest -q --junitxml=backend/test-results/pytest.xml
```

测试不读写本地演示数据库。

## v3 产品模板

默认模板与通用 B2B 模板位于根目录 `templates/`。首次启动自动创建配置表并载入默认模板，已应用的模板在重启后继续生效。使用 `scripts/apply_template.py --file … --dry-run` 预检，正式应用前先停止数据库写入进程。映射、备份及元数据接口见[模板使用说明](../README.md#行业模板)。
