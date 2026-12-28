"""The official Python MCP SDK, using the stdio transport only."""

from contextlib import asynccontextmanager
import json
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from backend.core.config import Settings
from backend.mcp_server.runtime import TOOL_INPUTS, ToolRuntime, error_result
from backend.models import CustomerStage, CustomerType, FollowupMethod, FollowupResult, Priority
from datetime import date, datetime
from backend.schemas.ai_tools import DateRange
from backend.schemas.customer_write import CustomerCreate, CustomerUpdate


DayCount = Annotated[int, Field(ge=1, le=3650)]
PageLimit = Annotated[int, Field(ge=1, le=200)]
PageOffset = Annotated[int, Field(ge=0)]


def mcp_result(result: dict) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
        structuredContent=result,
        isError=not result["ok"],
    )


class CRMFastMCP(FastMCP):
    """Reject misspelled filters before FastMCP's permissive argument parsing."""

    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            tool.inputSchema["additionalProperties"] = False
        return tools

    async def call_tool(self, name: str, arguments: dict):
        model = TOOL_INPUTS.get(name)
        if model is not None:
            unknown = sorted(set(arguments) - set(model.model_fields))
            if unknown:
                return mcp_result(error_result(
                    "INVALID_ARGUMENT", f"未知参数：{', '.join(unknown)}"
                ))
        return await super().call_tool(name, arguments)


def create_mcp_server(settings: Settings | None = None) -> FastMCP:
    runtime: ToolRuntime | None = None

    @asynccontextmanager
    async def lifespan(server: FastMCP):
        nonlocal runtime
        runtime = ToolRuntime(settings)
        try:
            yield
        finally:
            runtime.close()
            runtime = None

    server = CRMFastMCP(
        name="CRM", lifespan=lifespan,
        instructions=(
            "CRM 查询与受控客户建档、编辑和跟进。身份采用 user_id、CRM_USER_ID 或 CRM_DEMO_USER_ID，无配置默认 sales_a。"
            "非默认身份需要后端认可的短时令牌（本地配置 CRM_SWITCH_TOKEN）。"
            "所有操作复用服务层 RBAC。先报告 context 的范围、日期和结果数量，"
            "再用精简表格展示；高亮逾期和需支持项。不推测被隐藏的金额。"
        ),
    )
    annotations = ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    )
    append_annotations = ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False,
    )

    def call(name: str, values: dict) -> CallToolResult:
        if runtime is None:
            raise RuntimeError("MCP lifespan is not active")
        result = runtime.execute(name, values)
        return mcp_result(result)

    @server.tool(annotations=annotations, structured_output=False)
    def list_recent_customers(
        days: DayCount = 7, customer_type: CustomerType | None = None,
        priority: Priority | None = None, limit: PageLimit = 15, offset: PageOffset = 0,
        user_id: str | None = None,
    ) -> CallToolResult:
        """最近 N×24 小时（默认7天）内跟进的可见客户，附最近跟进和逾期天数。"""
        return call("list_recent_customers", {
            "days": days, "customer_type": customer_type, "priority": priority,
            "limit": limit, "offset": offset, "user_id": user_id,
        })

    @server.tool(annotations=annotations, structured_output=False)
    def search_customers(
        keyword: str | None = None, stage: CustomerStage | None = None,
        owner_name: str | None = None, need_support: bool | None = None,
        limit: PageLimit = 15, offset: PageOffset = 0, user_id: str | None = None,
    ) -> CallToolResult:
        """在当前权限内搜索客户；owner_name 为负责人完整姓名精确匹配。"""
        return call("search_customers", {
            "keyword": keyword, "stage": stage, "owner_name": owner_name,
            "need_support": need_support, "limit": limit, "offset": offset,
            "user_id": user_id,
        })

    @server.tool(annotations=annotations, structured_output=False)
    def get_customer_detail(
        customer_id: str | None = None, customer_name: str | None = None,
        user_id: str | None = None,
    ) -> CallToolResult:
        """ID或精确名称二选一，返回可见主档和最近5条跟进；同名客户需改用ID。"""
        return call("get_customer_detail", {
            "customer_id": customer_id, "customer_name": customer_name,
            "user_id": user_id,
        })

    @server.tool(annotations=annotations, structured_output=False)
    def get_overdue_followups(
        days_overdue: DayCount = 1, limit: PageLimit = 15, offset: PageOffset = 0,
        user_id: str | None = None,
    ) -> CallToolResult:
        """查询至少逾期指定天数的可见客户；FDE交付与搁置不视为逾期。"""
        return call("get_overdue_followups", {
            "days_overdue": days_overdue, "limit": limit, "offset": offset,
            "user_id": user_id,
        })

    @server.tool(annotations=annotations, structured_output=False)
    def get_pipeline_summary(
        dimension: Literal["owner", "stage", "type"] = "stage", date_range: DateRange | None = None,
        user_id: str | None = None,
    ) -> CallToolResult:
        """按owner/stage/type汇总；日期范围按最新跟进的UTC日期筛选，包含首尾日。"""
        return call("get_pipeline_summary", {
            "dimension": dimension, "date_range": date_range, "user_id": user_id,
        })

    @server.tool(name="add-followup", structured_output=False, annotations=append_annotations)
    def add_followup(
        content: Annotated[str, Field(min_length=1, max_length=10000)],
        followup_method: FollowupMethod,
        result: FollowupResult,
        customer_id: str | None = None,
        customer_name: str | None = None,
        stage_after: CustomerStage | None = None,
        next_followup_at: date | None = None,
        user_id: str | None = None,
        followup_at: datetime | None = None,
    ) -> CallToolResult:
        """追加跟进；ID 与精确名称二选一，可选本次跟进时间、阶段及下次日期。"""
        return call("add-followup", {
            "content": content, "followup_method": followup_method, "result": result,
            "customer_id": customer_id, "customer_name": customer_name,
            "stage_after": stage_after, "next_followup_at": next_followup_at, "user_id": user_id,
            "followup_at": followup_at,
        })

    @server.tool(name="create-customer", structured_output=False, annotations=append_annotations)
    def create_customer(customer: CustomerCreate, confirm: Literal[True], user_id: str | None = None) -> CallToolResult:
        """用户确认后建档；按名称和联系方式查重，遇到同名或同号停止。"""
        return call("create-customer", {
            "customer": customer.model_dump(exclude_unset=True), "confirm": confirm, "user_id": user_id,
        })

    @server.tool(name="update-customer", structured_output=False, annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False,
    ))
    def update_customer(customer_id: str, changes: CustomerUpdate, user_id: str | None = None) -> CallToolResult:
        """按客户 ID 编辑白名单字段，省略的字段保持原值。"""
        return call("update-customer", {
            "customer_id": customer_id, "changes": changes.model_dump(exclude_unset=True), "user_id": user_id,
        })

    return server


def main() -> None:
    create_mcp_server().run(transport="stdio")


if __name__ == "__main__":
    main()
