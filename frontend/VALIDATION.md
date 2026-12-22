# 前端联调记录

## 150 客户与企业细节验收

- 后端全量 **193 passed, 1 warning in 56.96s**，`npm run build` 通过。
- 干净演示库为 18 人 / 150 客户 / 540 跟进 / 36 审计；重置前已备份旧库。
- `browser-enterprise.js` 实测 20 条真实分页、全量 150 客户 CSV 下载、可见与隐藏重复提醒、
  负责人转移和协作人变更、审计 Diff 及审计 CSV 下载。
- 下载文件经 Python `csv.DictReader` 使用 `utf-8-sig` 解码：客户 CSV 恰为 150 条数据，
  含中文表头；审计 CSV 含真实负责人变更明细。
- `browser-reset-and-scale.js` 实测所有客户筛选与审计来源/动作/关键词重置；
  确认 8 名业务员图表分组、漏斗合计 150，且点击“仍要继续创建”确实新增客户。
- 上述创建、转移等操作全部在临时隔离数据库完成；常用演示库仍保持干净 150 条。
- 后端密钥/手机号扫描未发现生产密钥或真实联系方式；匹配完整号码仅在合成测试输入中。
- 页面截图与下载测试产物位于 `output/playwright/`（Git 忽略）。

## 本轮企业增强（待统一浏览器复验）

- 查重防抖、提交前二次校验、黄色确认卡及权限外通用提醒已接入真实 API。
- 客户和审计 CSV 下载、20 条分页、完整重置筛选、审计 Diff、负责人 / 协作人配置均已接通。
- `npm run build` 已通过；浏览器实测由主任务统一运行 `tests/browser-enterprise.js` 等脚本记录。
- ECharts、KPI、CSV 不使用当前页限制，负责人图表使用后端完整汇总。

## 本次增量

- 新增 ECharts 漏斗图、负责人柱状图与审计表格，保留客户列表/详情/编辑/跟进流程。
- `tests/browser-upgrades.js` 为此次浏览器验收脚本，覆盖身份切换、金额序列隔离、
  审计角色范围与来源筛选，已通过真实浏览器运行。
- `npm run build` 通过，无构建错误或包体积警告；ECharts 按需加载并拆分图表引擎。
- 后端全量：**166 passed, 1 warning in 45.94s**。警告为既有 Starlette/httpx 弃用提示。
- 公司负责人可查看两张 ECharts 图表；切换售前后销毁旧图表并移除金额序列。
- 系统管理员可进入审计页面，不请求客户/KPI；切换到业务员时审计入口和旧记录消失。
- 来源筛选正确区分 AI 助理与 Web 端，390px 宽度图表无页面水平溢出。
- 原 `browser-smoke.js` 与 `browser-writes.js` 再次通过，新建/编辑/跟进/筛选/分页功能保留。
- 独立 Skill 的 AI 跟进已在临时 API 验证：默认 sales_a，追加记录与 ai_skill 审计同时出现。
- 浏览器写入测试仅使用临时 SQLite；常用后端初始化 4 条演示审计，未改动既有客户。
- 下方记录为上轮已完成的联调，系统管理员的旧行为本轮更新为直接进入审计页面。

## 上轮记录

- `npm run build`：通过，Vue 3 + Vite 生产构建生成至 `frontend/dist/`。
- 后端全量 `pytest`：114 项通过，含本次新增的 25 项客户创建/编辑及权限测试；
  1 条原有 Starlette/httpx 弃用警告。
- 浏览器使用实际 HTTP 接口验证，无 mock 客户数据。

已验证的交互：

- 默认业务员 A：8 位可见客户；项目筛选 2 位，再选逾期为 1 位；KPI 同步变化。
- 切换售前：3 位指派客户；所有行隐藏金额、KPI 显示权限受限，主档编辑和新建禁用。
- 在隔离 SQLite 数据库中创建客户、编辑主档、提交跟进，实时刷新列表、阶段、日期及时间轴。
- 系统管理员显示权限提示并清除上一个身份的业务数据。
- 公司负责人分页、阶段统计及负责人统计可用。
- 390px 手机布局文档无横向溢出，最小可见字号 12px；桌面表格正文 14px。
- 正常页面无控制台错误；系统管理员访问产生的 403 是预期权限拒绝。

测试辅助入口：

```powershell
# 两个独立终端；测试写入仅进入临时数据库
.\.venv\Scripts\python.exe frontend/tests/serve_backend.py
cd frontend
npx vite --config vite.smoke.config.js
```

`tests/browser-smoke.js` 和 `tests/browser-writes.js` 是 Playwright CLI 的 `run-code --filename`
脚本，分别检查权限/筛选和写入/响应式行为。使用测试页 `http://127.0.0.1:15173`，
按前者、后者顺序执行；运行后关闭测试服务。正常使用仍运行 `npm run dev`。
