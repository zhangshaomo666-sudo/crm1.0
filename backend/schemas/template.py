"""Allowed product settings. Connection, credential, and authentication settings live elsewhere."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Code = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Name = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[^,]+$")]
Group = Literal["public", "contact", "finance", "notes"]
Mode = Literal["plain", "masked", "hidden"]
Permission = Literal["read", "create", "update", "update_own", "followup_write", "followup_write_own",
                     "sub_status_update", "assign_web", "audit_logs_read", "export", "support_assignee"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Branding(StrictModel):
    app_title: Name
    company_name: Name
    logo_path: str = Field(pattern=r"^/[A-Za-z0-9_-][A-Za-z0-9_./-]*\.(?:png|svg|webp|jpg)$", max_length=200)
    entity_label: Name
    currency_symbol: str = Field(min_length=1, max_length=4)
    amount_unit: Name
    display_amount_multiplier: Literal[1, 10000] = 1


class Features(StrictModel):
    enable_department_isolation: bool = False
    enable_payment_tracking: bool = True
    enable_high_priority_tags: bool = True
    enable_sub_statuses: bool = True
    enable_collaborators: bool = True
    enable_export: bool = True


class PaymentRules(StrictModel):
    count_paused_in_won_amount: bool = True
    fallback_to_estimated_amount: bool = True
    pending_floor_zero: Literal[True] = True


class PriorityLinkage(StrictModel):
    priority_code: Code
    custom_tag_code: Code | None = None
    allow_custom_note: bool = True


class Rules(StrictModel):
    default_sort: Literal["last_followup_desc", "created_desc"] = "last_followup_desc"
    allow_multi_select_filters: bool = True
    payment: PaymentRules = PaymentRules()
    high_priority_linkage: PriorityLinkage


class NamedItem(StrictModel):
    code: Code
    name: Name


class SubStatus(NamedItem):
    is_default: bool = False


class Stage(NamedItem):
    sort_order: int
    is_default: bool = False
    is_won: bool = False
    auto_record_signed_at: bool = False
    is_paused: bool = False
    is_lost: bool = False
    overdue_exempt: bool = False
    sub_statuses: list[SubStatus] = Field(default_factory=list)


class Pool(NamedItem):
    sort_order: int
    stage_codes: list[Code] = Field(min_length=1)
    enable_sub_status: bool = False


class DictItem(NamedItem):
    sort_order: int
    parent_code: Code | None = None
    enabled: bool = True


class FieldPolicy(StrictModel):
    contact: Mode
    finance: Mode
    notes: Mode


class Policy(NamedItem):
    sort_order: int
    row_scope: Literal["all", "department", "owner_or_collab", "shared_masked", "stage_gated"]
    company_wide: bool = False
    visible_from_stages: list[Code] = Field(default_factory=list)
    include_paused_if_won: bool = False
    own_field_policy: FieldPolicy
    other_field_policy: FieldPolicy
    permissions: list[Permission]


class DashboardKpi(StrictModel):
    metric: Literal["estimated_amount_total", "closed_amount_total", "received_amount_total", "pending_amount_total"]
    label: Name


def default_kpis():
    return [
        DashboardKpi(metric="estimated_amount_total", label="预计成交金额"),
        DashboardKpi(metric="closed_amount_total", label="已成交金额"),
        DashboardKpi(metric="received_amount_total", label="已回款金额"),
        DashboardKpi(metric="pending_amount_total", label="待回款金额"),
    ]


class Dashboard(StrictModel):
    stage_chart: Literal["horizontal_bar"] = "horizontal_bar"
    trend_granularities: list[Literal["week", "month", "quarter", "year"]] = Field(min_length=1)
    show_collection_rate: bool = True
    kpis: list[DashboardKpi] = Field(default_factory=default_kpis, min_length=1, max_length=4)


class CustomField(NamedItem):
    type: Literal["text", "number", "date", "boolean", "select"]
    field_group: Group = "public"
    required: bool = False
    show_in_list: bool = False
    options: list[Name] = Field(default_factory=list)


class Redlines(StrictModel):
    forbid_assign_owner: Literal[True]
    forbid_physical_delete: Literal[True]
    require_switch_token: Literal[True]


def unique(items, title, *, names=True):
    if len({item.code for item in items}) != len(items) or (
        names and len({item.name for item in items}) != len(items)
    ):
        raise ValueError(f"{title}的代码或名称重复")
    codes = {item.code for item in items}
    if names and any(item.name in codes and item.name != item.code for item in items):
        raise ValueError(f"{title}的名称与另一配置代码冲突")


class ProductTemplate(StrictModel):
    template_code: Code
    template_name: Name
    version: str = Field(pattern=r"^\d+\.\d+(?:\.\d+)?$")
    branding: Branding
    features: Features
    rules: Rules
    dashboard: Dashboard
    custom_fields: list[CustomField] = Field(max_length=40)
    ai_redlines: Redlines
    pools: list[Pool] = Field(min_length=1)
    stages: list[Stage] = Field(min_length=1)
    dicts: dict[Code, list[DictItem]]
    roles: list[Policy] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_links(self):
        for title, items in (("板块", self.pools), ("阶段", self.stages), ("角色", self.roles),
                             ("自定义字段", self.custom_fields), *self.dicts.items()):
            unique(items, title)
        codes = {stage.code for stage in self.stages}
        assigned = [code for pool in self.pools for code in pool.stage_codes]
        if set(assigned) != codes or len(assigned) != len(codes) or sum(stage.is_default for stage in self.stages) != 1:
            raise ValueError("阶段须各归属一个板块，且须有一个默认阶段")
        for stage in self.stages:
            unique(stage.sub_statuses, stage.name)
            if sum((stage.is_won, stage.is_paused, stage.is_lost)) > 1:
                raise ValueError("成交、搁置、流失互斥")
            if stage.sub_statuses and sum(item.is_default for item in stage.sub_statuses) != 1:
                raise ValueError("配置子状态的阶段须有一个默认子状态")
        for role in self.roles:
            if set(role.visible_from_stages) - codes or (role.row_scope == "stage_gated" and not role.visible_from_stages):
                raise ValueError("阶段门控必须引用已定义的阶段代码")
            if "audit_logs_read" in role.permissions and (
                role.row_scope != "all" or self.features.enable_department_isolation and not role.company_wide
                or "read" not in role.permissions
                or any(mode != "plain" for fields in (role.own_field_policy, role.other_field_policy)
                       for mode in fields.model_dump().values())
            ):
                raise ValueError("审计历史包含全部敏感字段，仅能授权给全量明文角色")
            if "create" in role.permissions and ("read" not in role.permissions or role.own_field_policy.contact != "plain"):
                raise ValueError("建档角色必须能读取并填写本人客户的联系人信息")
        for required in ("department", "customer_type", "priority", "source_channel"):
            if not self.items(required):
                raise ValueError(f"字典 {required} 至少需一个启用项")
        for item in self.items("department"):
            seen = {item.code}
            parent = item.parent_code
            while parent:
                ancestor = next((row for row in self.items("department") if row.code == parent), None)
                if ancestor is None or parent in seen:
                    raise ValueError("部门父节点不存在或形成循环")
                seen.add(parent)
                parent = ancestor.parent_code
        linkage = self.rules.high_priority_linkage
        if linkage.priority_code not in {item.code for item in self.items("priority")}:
            raise ValueError("高优先级联动引用了不存在的优先级")
        if self.features.enable_high_priority_tags and linkage.allow_custom_note:
            if linkage.custom_tag_code not in {item.code for item in self.items("high_priority_tag")}:
                raise ValueError("自定义备注须引用已配置的标签")
        for field in self.custom_fields:
            if field.type == "select" and not field.options:
                raise ValueError("下拉自定义字段需要定义选项")
        if len({kpi.metric for kpi in self.dashboard.kpis}) != len(self.dashboard.kpis):
            raise ValueError("看板指标重复")
        if not any(kpi.metric in {"estimated_amount_total", "closed_amount_total"} for kpi in self.dashboard.kpis):
            raise ValueError("看板至少需要一项无需开启回款的指标")
        return self

    def items(self, kind):
        return sorted((item for item in self.dicts.get(kind, []) if item.enabled), key=lambda item: item.sort_order)

    def all_items(self, kind):
        return sorted(self.dicts.get(kind, []), key=lambda item: item.sort_order)

    def stage(self, value):
        return next((stage for stage in self.stages if value in (stage.code, stage.name)), None)

    def pool_for(self, stage):
        return next(pool for pool in self.pools if stage.code in pool.stage_codes)

    def counts_as_won(self, stage, signed_at):
        return stage.is_won or (stage.is_paused and signed_at is not None and self.rules.payment.count_paused_in_won_amount)

    def sub_statuses(self, stage):
        if self.features.enable_sub_statuses and self.pool_for(stage).enable_sub_status:
            return stage.sub_statuses
        return []

    @property
    def terminal_stages(self):
        return [stage.name for stage in self.stages if stage.is_paused or stage.is_lost or stage.overdue_exempt]
