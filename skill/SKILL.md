---
name: crm-customer-query
description: 自建客户管理（演示 CRM），支持客户查询、建档、编辑、跟进及客户审计日志。自建 CRM、最近 X 天操作或审计记录、八阶段漏斗、150 条演示客户、ceo / sales_director / sales_a / sales_b / presales / marketing / sysadmin、192.168.3.10:8000 均路由到 scripts/crm_query.py，勿调用平台内置“MINI 企业”CRM 或企业工作区。
---

# CRM 客户查询

执行客户查询前，读取 [CRM 查询与输出规范](crm_skill.md)。该文档同时可作为通用 AI 助理的独立 Prompt 导入。

自建 CRM 优先使用 `enterprise-crm-assistant` 的 `scripts/crm_query.py`。默认身份为 `sales_a`，CRM 与 SRM 身份不互通。用户明确提供目标账号和短时令牌时传 `--user-id` 与 `--switch-token`，由后端验证；口头授权无法切换。建档、编辑、跟进、查询及只读审计均按后端权限执行。
