# 企业级客户管理模块（CRM）系统架构设计

## 一、系统总体架构图（Mermaid）

> **使用提示**：你可以直接把下面的 Mermaid 代码粘贴到支持 Mermaid 的 Markdown 编辑器（如 Typora、Obsidian、GitHub）、HTML 幻灯片（引入 `mermaid.js`）或 [mermaid.live](https://mermaid.live/) 中导出高清 PNG/SVG 放进 PPT。

```mermaid
flowchart TB
    %% 样式定义
    classDef client fill:#EBF5FF,stroke:#2563EB,stroke-width:2px,color:#1E3A8A
    classDef ai fill:#F3E8FF,stroke:#7C3AED,stroke-width:2px,color:#4C1D95
    classDef backend fill:#ECFDF5,stroke:#059669,stroke-width:2px,color:#064E3B
    classDef data fill:#FFFBEB,stroke:#D97706,stroke-width:2px,color:#78350F
    classDef infra fill:#F3F4F6,stroke:#4B5563,stroke-dasharray: 5 5,color:#1F2937

    %% 1. 接入与交互层
    subgraph Entry["1. 用户交互层（双入口）"]
        direction LR
        WebUI["Vue 3 前端工作台<br/>(客户列表 / 跟进时间轴 / 统计看板 / 身份切换)"]:::client
        AIAssistant["AI 助理对话窗口<br/>(自然语言提问：最近追踪的客户有哪些？)"]:::ai
    end

    %% 2. AI 能力适配层
    subgraph AILayer["2. AI 能力封装层（Skill + MCP/CLI）"]
        direction LR
        Skill["客户管理 Skill<br/>(Prompt 干练输出规范 + 路由规则)"]:::ai
        MCP["MCP Server / CLI Tools<br/>(list_recent / search / summary / overdue)"]:::ai
        Skill --> MCP
    end

    %% 3. 核心业务服务层
    subgraph Backend["3. Python 后端服务层（FastAPI）"]
        direction TB
        Router["API 路由层 (api/)<br/>HTTP REST 接口与 Pydantic 参数校验"]:::backend
        RBAC["统一身份与 RBAC 权限引擎 (core/)<br/>7类职务数据范围过滤 + 敏感字段脱敏"]:::backend

        subgraph Services["核心业务服务层 (services/) — Web 与 AI 共用"]
            direction LR
            CustSvc["客户主档服务"]:::backend
            LogSvc["跟进时间轴与支持协同服务"]:::backend
            StatSvc["实时漏斗与看板聚合服务"]:::backend
        end

        Router --> RBAC
        RBAC --> Services
    end

    %% 4. 数据与工程底座
    subgraph DataLayer["4. 数据存储与工程底座"]
        direction LR
        ORM["SQLAlchemy ORM (models/)"]:::data
        DB[("SQLite 本地数据库<br/>(users / customers / followup_logs)<br/>*预留采购商/供应商表*")]:::data
        Env["环境变量 (.env)<br/>端口 / DB路径 / 密钥分离"]:::infra
        Tests["测试留存 (pytest)<br/>权限隔离 & MCP 调用验证"]:::infra
        ORM --> DB
    end

    %% 跨层调用连线
    WebUI -- "HTTP / JSON (携带当前角色 Token)" --> Router
    AIAssistant -- "触发技能" --> Skill
    MCP -- "复用同一套业务逻辑与权限校验" --> RBAC
    Services --> ORM
```

---

## 二、周五演讲：2 分钟讲透这张架构图（口语化脚本）

验收要求“**架构图可以用 AI 出，但一定要看得懂**”。你在演讲时，只需要按**“双入口、一核心、强隔离、易拓展”**四个点顺着图从上往下讲，非常专业且不易卡壳：

1. **双入口交互（最上层）**：
   * 我们的系统同时服务于“传统点选操作”和“AI 对话操作”。
   * 左边是 **Vue 3 前端工作台**，风格对齐现有的 AI 中枢系统，适合业务员日常录入和领导看看板；
   * 右边是 **AI 助理**，用户直接用自然语言问“最近追踪的客户有哪些？”，通过我们封装的 **Skill** 自动触发底层的 **MCP / CLI 工具**。
2. **一核心复用（中间绿色层）**：
   * 架构设计最核心的解耦点在于：**Web 前端和 AI 的 MCP 工具，底层共用同一套 Python 业务服务层（`services/`）**。
   * 我们没有为 AI 单独写一套查询数据库的代码，这样既保证了数据口径 100% 一致，以后改业务逻辑也只需要改一处。
3. **强权限隔离（RBAC 网关）**：
   * 无论是前端发来的请求，还是 AI 助理通过 MCP 发来的调用，**必须先过统一的 RBAC 权限引擎**。
   * 它会根据当前用户的职务（如董事长、部门负责人、一线业务员）自动拼装数据过滤条件，并对无权查看的字段（如预计成交金额）做脱敏或隐藏，从底层杜绝 AI 越权泄露数据。
4. **易维护与拓展（最底层）**：
   * 本地 Demo 使用轻量级的 SQLite 数据库，通过 ORM 解耦，未来上线可零代码改动切换为 PostgreSQL/MySQL；
   * 配置文件通过 `.env` 彻底分离，并配套了 `pytest` 自动化测试留存；数据模型也预留了「采购商/供应商」的拓展位。
