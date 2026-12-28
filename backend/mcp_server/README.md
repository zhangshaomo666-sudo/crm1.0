# CRM MCP 与 CLI

MCP 和 CLI 直接调用 `backend/services/`，共用阶段 1 的 RBAC、客户字段脱敏和金额权限。
当前仓库实际服务路径是 `backend/services/`，没有 `backend/app/services/`。
保留 PRD 第五章的五个查询工具。写入工具包括 `create-customer`、`update-customer` 和 `add-followup`。
工具只接受约定字段，客户转派及删除不在 AI 工具范围内。

## 本地准备

在项目根目录使用同一个虚拟环境：

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
# 新检出项目且尚无 .env 时执行：
Copy-Item backend/.env.example backend/.env
.\.venv\Scripts\python.exe -m backend.seed_data
```

`backend/.env` 提供 `DATABASE_URL`、`HOST`、`PORT` 和 `DEMO_AUTH_ENABLED`；
`CRM_USER_ID` 是可选默认演示账号；兼容既有 `CRM_DEMO_USER_ID`，无配置时使用 `sales_a`。
进程环境变量优先于 `.env`。
数据库相对路径以 `backend/` 为基准。MCP 使用 stdio，不需要额外端口，也不依赖 FastAPI 进程已启动。
五个查询工具使用 SQLite 只读连接；数据库不存在时返回错误，不自动创建目录或空数据库。
写入通过 HTTP 调用 FastAPI，使用 `CRM_API_BASE_URL`（默认
`http://192.168.3.10:8000`），自动附带 `X-Client-Source: ai_skill` 和 `X-User-Id`。

```dotenv
DEMO_AUTH_ENABLED=true
CRM_DEMO_USER_ID=sales_a
```

未传 `user_id` 时依次使用 `CRM_USER_ID`、`CRM_DEMO_USER_ID`、`sales_a`。
显式账号无效、账号停用、演示认证关闭时拒绝业务操作，不回退身份。
显式 `user_id`（CLI 的 `--user-id`）必须对应启用的 CRM 账号。严格模式下，非默认账号还需在 MCP 或本地 CLI 进程中提供本账号的短时 `CRM_SWITCH_TOKEN`。上传 Skill 可直接传 `--switch-token`，无需平台配置。
部署正式认证时必须替换该机制，不能把由调用者选择的账号当作企业身份凭证。

## 连接 MCP

启动入口：

```powershell
.\.venv\Scripts\python.exe -m backend.mcp_server
```

进程通过 stdin/stdout 交换 MCP 消息，由支持 MCP 的客户端托管。
不要在协议 stdout 中输出调试文本；普通诊断写入 stderr。
客户端可参考 [mcp_config.example.json](mcp_config.example.json)。将两个 `<PROJECT_ROOT>`
占位符替换成项目绝对路径，并保留 JSON 的反斜杠转义。配置使用 `cwd` 指定工作目录；
若客户端不支持 `cwd`，在环境中设置 `PYTHONPATH` 为项目绝对路径后再运行模块。
示例不会修改当前 AI 助理的连接配置。

## CLI

CLI 在 stdout 输出一个 JSON 对象；成功退出码为 0，失败为非 0。可通过 `--help` 查看选项。
两种入口等价：

```powershell
.\.venv\Scripts\python.exe -m backend.mcp_server.crm_cli --help
.\.venv\Scripts\python.exe backend/mcp_server/crm_cli.py --help
```

五个命令示例：

```powershell
.\.venv\Scripts\python.exe -m backend.mcp_server.crm_cli list_recent_customers --user-id sales_a --days 7 --limit 10
.\.venv\Scripts\python.exe -m backend.mcp_server.crm_cli search_customers --user-id sales_a --need-support true
.\.venv\Scripts\python.exe -m backend.mcp_server.crm_cli get_customer_detail --user-id sales_a --customer-id cust-001
.\.venv\Scripts\python.exe -m backend.mcp_server.crm_cli get_overdue_followups --user-id sales_a --days-overdue 3
.\.venv\Scripts\python.exe -m backend.mcp_server.crm_cli get_pipeline_summary --user-id sales_a --dimension stage --start-date 2026-12-01 --end-date 2026-12-31
```

`--user-id` 可放在子命令前后；不传时沿用环境身份。
示例的固定日期仅演示参数格式，实际查询应传所需期间。

## 工具约定

三个列表查询默认每页 15 条，显式 `limit` 可取 1–200。
响应的 `summary.total_customers`、`summary.overdue_count`、`summary.need_support_count`
来自同一筛选范围的全量结果，不能用当前页行数替代。

| 名称 | 主要参数 | 返回口径 |
| --- | --- | --- |
| `list_recent_customers` | `days=7`、`customer_type`、`priority`、`limit`、`offset` | 最近 N×24 小时内跟进的可见客户 |
| `search_customers` | `keyword`、`stage`、`owner_name`、`need_support`、`limit`、`offset` | 范围内交集筛选；负责人完整姓名精确匹配 |
| `get_customer_detail` | `customer_id` 或 `customer_name` | 主档及最近 5 条历史；名称精确匹配，重名必须用 ID |
| `get_overdue_followups` | `days_overdue=1`、`limit`、`offset` | 至少逾期 N 天的未终态客户 |
| `get_pipeline_summary` | `dimension=stage`、`date_range` | 按 owner / stage / type 汇总当前可见客户 |
| `add-followup` | `customer_id` 或 `customer_name`、`content`、`followup_method`、`result`、可选 `stage_after` / `next_followup_at` | 通过 HTTP 追加跟进并记录审计；协作人、售前和无权角色拒绝 |
| `create-customer` | `customer` 对象、`confirm: true` | 用户确认、名称和联系方式查重通过后新建，服务端复查 |
| `update-customer` | `customer_id`、`changes` 对象 | 仅更新白名单字段并记录新旧值 |

全部工具都接受可选 `user_id`。MCP 的 `date_range` 使用
`{"start":"YYYY-MM-DD","end":"YYYY-MM-DD"}`；CLI 对应 `--start-date` 和 `--end-date`。
范围按 `last_followup_at` 筛选，起止日均包含，统一 UTC；不是历史快照或成交日统计。

成功结果结构：

```json
{
  "ok": true,
  "context": {
    "user_id": "sales_a",
    "role": "ai_expert",
    "scope": "当前账号的权限范围",
    "as_of_date": "2026-12-22",
    "timezone": "UTC"
  },
  "data": {}
}
```

列表 `data` 包含 `items`、`total`、`offset`、`limit`；每条客户附 `latest_followup` 和
`overdue_days`。详情含 `followup_logs`。汇总含 `dimension`、`items`、`total_customers` 和
`date_range`，仅有金额权限时返回 `estimated_amount_total`。日期和枚举使用 JSON 字符串，
金额以十进制字符串保留精度。

错误结果包含 `ok:false` 与 `error:{code,message}`；MCP 同时标记 `isError`。
权限错误不会返回客户正文，身份无效不会回退到管理员。
SDK 层对不符合工具 JSON Schema 的请求也可能直接返回协议工具错误。

追加跟进示例：

```powershell
.\.venv\Scripts\python.exe -m backend.mcp_server.crm_cli add-followup --customer-id cust-001 --content "已确认需求，等待方案" --method 电话 --result 需再跟进
```

可选 `--followup-at 2026-12-21T11:30:00+08:00`、`--stage 解决方案`、`--next-date 2027-01-10`。省略跟进时间时由后端记录当前时间；省略阶段或下次日期时保留原值。
不支持其他修改字段，且不能删除客户或记录。网络中断时写入状态可能未确认，应先查询，
禁止自动重复提交。正常 Web 端售前技术反馈规则保持不变，AI 来源售前写入被阻止。

## Skill 与验证

CLI 的 `create-customer --data '<JSON>' --confirm` 对应 MCP 的 `customer` 与 `confirm`，
`update-customer --customer-id cust-001 --data '<JSON>'` 对应 MCP 的 `customer_id` 与 `changes`。
编辑禁止修改负责人、创建人、部门、最近跟进时间及协作人。公司负责人可在全公司建档与编辑，
AI 专家只可编辑本人负责的客户，AI 综合专家只可在其范围内追加跟进及更新 FDE 子状态。AI 建档只能由当前账号负责。
成功返回客户 ID 和写入回执。失败或结果未确认时先查询核实，禁止自动重试。

通用 AI 助理可导入 [crm_skill.md](../../skill/crm_skill.md) 作为 Prompt。
使用 `SKILL.md` 发现机制的客户端可加载整个 `skill/` 目录；入口引用同一份规范。
Skill 不授予数据权限，也不自动安装 MCP 连接。

从项目根目录运行：

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_ai_tools.py -q
.\.venv\Scripts\python.exe -m pytest -q
```

测试使用临时 SQLite，并验证真实 CLI 进程、MCP stdio 协议及其权限结果，不读写本地演示库。
