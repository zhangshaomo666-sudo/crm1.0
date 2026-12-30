---
name: crm-customer-query
description: 自建 AI 公司客户管理 CRM v3。查询客户名录、商机、FDE交付、搁置、七阶段看板、员工成长趋势和客户审计日志，或受控建档、编辑和跟进。演示 CRM、150 条客户、192.168.3.10:8000 及 ceo、guo、sales_a、sales_b、sales_c、sales_d、generalist 使用本技能。
---

# 自建 CRM v3

以仓库的 [企业客户管理 Skill](../dist/crm-skill/SKILL.md) 为执行规范。上传或跨机使用时，运行发布包内 `scripts/crm_query.py`，不用平台内置企业 CRM。默认 `sales_a`，非默认身份须提供绑定目标账号的短时令牌；以工具回执确认身份和权限。

本地 MCP 提供最近客户、搜索、详情、逾期、看板汇总以及受控建档、白名单编辑与跟进。只读审计、全局多选及员工成长趋势可通过上传脚本的 `audit-logs`、`search_customers` 和 `growth-trends` 调用。保留禁分派、禁物理删除和失败不重试规则。

查询前使用 `meta-schema` 获取当前模板的角色权限、板块、阶段、自定义字段和金额展示单位。趋势支持模板列出的周、月、季、年，使用 `--period` 选择周期。仅新建档案时可传 `last_followup_at`，新增跟进可传 `--followup-at`，历史补录不覆盖较新的跟进时间。
