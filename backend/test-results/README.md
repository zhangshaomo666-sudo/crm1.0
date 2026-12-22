# 后端与 AI 查询验证记录

## 企业细节与确定性扩量

- 全量结果：**193 passed, 1 warning in 56.96s**；报告 `pytest-all.xml`。
- 新增查重/RBAC 防泄密、CSV 全量/过滤/金额脱敏/公式安全、字段 Diff、人员分配、
  健康检查与旧 SQLite 自动补列测试，原有功能测试继续通过。
- 新增确定性数据、18/150/540/36 数量、两部门隔离、重置备份及 Skill 配置优先级/分页测试。
- Vue 生产构建通过；真实浏览器验证记录见 `frontend/VALIDATION.md`。
- `start_demo.ps1 -NoBrowser` 已实际执行，正确复用健康的 8000 后端和 5173 前端。
- Skill ZIP 校验通过：唯一根 `SKILL.md`、独立脚本、`config.example.json`；
  真正解压后逐文件一致，脚本只使用标准库，本地 `config.json` 不入包。
- 数据库已先备份再重建为 150 客户；所有新建/分配的浏览器测试写入隔离数据库。
- 密钥扫描无生产凭据；完整电话号码命中仅为测试标准化/脱敏所用的合成号码。
- 未创建远程提交或执行 `git push`。

## 企业级增量升级

- 最终全量命令：`.\.venv\Scripts\python.exe -m pytest -q --junitxml=backend/test-results/pytest-all.xml`
- 结果：**166 passed, 1 warning in 45.94s**；明细 `pytest-all.xml`。
- 新增审计专项 25 项：角色访问、来源校验、4 条种子幂等、三类写入自动审计与失败原子回滚。
- 新增 AI 写专项 27 项：真实 HTTP/CLI/MCP 追加成功、阶段和日期白名单、默认身份、
  售前/协作/无权拦截，以及不完整响应/错误对象/HTTP 异常不报告成功、不重复提交。
- 原有查询、客户编辑、权限、Skill 包与独立脚本测试继续通过。
- `npm run build` 通过；真实浏览器验证 ECharts、金额权限切换、审计来源筛选和原客户操作。
- `python scripts/package_crm_skill.py --check` 通过，ZIP 根目录仍仅有 `SKILL.md`、
  `scripts/crm_query.py`；CRC、实际解压、源文件一致性及标准库依赖检查通过。
- 唯一 warning 是已有 Starlette/httpx TestClient 弃用提示，不影响执行。

## 前端联调与客户写入

- 后端全量测试：**114 passed, 1 warning in 49.86s**；明细 `pytest-all.xml`。
- 本次新增 25 项客户新建/主档编辑权限及字段校验测试。
- Vue 构建与真实浏览器联调详情见 `frontend/VALIDATION.md`。
- 保留真实数据库原记录，浏览器写入验证使用独立临时 SQLite。

## 独立上传包

- 目录：`dist/crm-skill/`；ZIP：`dist/crm-skill.zip`。
- ZIP 根目录恰为 `SKILL.md`、`scripts/crm_query.py`，只有一个 `SKILL.md`。
- `python scripts/package_crm_skill.py --check`：结构、CRC、实际解压、逐字节一致性、标准库依赖校验通过。
- 独立 HTTP 脚本专项：**16 passed**，报告 `pytest-skill-package.xml`。
- 最终全量：**89 passed, 1 warning in 23.78s**，报告 `pytest-all.xml`。
- 测试使用临时真实 HTTP 服务及 `python -I -B` 从任意工作目录运行独立脚本，覆盖五类查询、
  跨客户拒绝、售前金额隐藏、中文名称、日期范围及连接错误；未测试公司内网实际连通性。
- Skill 官方格式校验通过；未修改原始 `skill/`、客户端连接配置或防火墙。
- 为远程按日期统计复用既有业务服务，`GET /api/dashboard/summary` 支持可选客户过滤参数；
  默认无过滤行为与原接口一致。

## 阶段 2

- 环境：Windows、Python 3.14.3、MCP SDK 1.30.0；精确版本见 `../requirements.lock.txt`。
- 全量命令：`.\.venv\Scripts\python.exe -m pytest -q --junitxml=backend/test-results/pytest-all.xml`
- 最终结果：**73 passed, 1 warning in 28.81s**；其中新增 AI 测试 23 项，阶段 1 回归 50 项。
- 全量 JUnit：`pytest-all.xml`；AI 专项运行记录：`pytest-stage2.xml`（23 passed）。
- `pip check`：No broken requirements found。
- Skill 官方 `quick_validate.py`：Skill is valid；MCP 示例 JSON 可解析。

AI 测试通过真实 CLI 子进程和 MCP stdio ClientSession 验证五工具的发现与调用、
结构化结果、默认/显式身份、权限拒绝、售前金额隐藏、历史限制、重名歧义、
日期区间、未知参数拒绝以及数据库只读与错误路径不创建文件。
测试使用临时数据库，不修改本地演示业务数据，也不修改 AI 客户端连接配置。

唯一警告仍为 Starlette 对 httpx TestClient 的弃用提示，不影响执行结果。

## 阶段 1

- 环境：Windows、Python 3.14.3，本次依赖版本见 `../requirements.lock.txt`。
- 命令：`.\.venv\Scripts\python.exe -m pytest -q --junitxml=backend/test-results/pytest.xml`
- 结果：**50 passed, 1 warning in 3.76s**；无失败或错误。
- 警告来自 Starlette 对 `httpx` TestClient 适配器的弃用提示，不影响测试结果。
- JUnit 明细：`pytest.xml`。

覆盖业务员跨客户隔离、7 角色范围、部门向下继承、售前/市场金额隐藏、
协作只读、看板范围一致、直接服务调用的 RBAC、跟进与主档联动、
历史补录、操作人防伪造、批示/技术反馈权限、身份开关、参数校验与种子幂等。

另外使用 `.env` 启动服务并验证了 `/health`、OpenAPI、客户列表和看板：
全公司 15 条客户、5 条待支持；售前可见本人指派的 3 条支持客户且没有金额字段。
临时验证进程已停止，可按后端 README 再次启动。
