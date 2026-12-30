"""Deterministic, fictional CRM fixtures with stable anchor IDs.

Run ``python -m backend.seed_data`` to insert missing fixtures only. The default
baseline is 2026-12-22; reset_demo_db.py recreates the complete clean dataset.
"""

from collections import Counter
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from itertools import cycle
import json
import random

from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.database import create_db_engine, create_tables, make_session_factory
from backend.core.product_config import get_product
from backend.core.migrate_v2 import V2_DEPARTMENTS, V2_USERS
from backend.models import (
    AuditLog, Customer, CustomerPaymentLog, CustomerStage, CustomerType, Department, DeliveryStatus,
    FollowupLog, FollowupMethod, FollowupResult, HighPriorityTag, Priority, Role, SourceChannel, User,
)
from backend.models.enums import SIGNED_STAGES, TERMINAL_STAGES

BASE_DATE = date(2026, 12, 22)
RANDOM_SEED = 20261222
TOTAL_CUSTOMERS = 150
TOTAL_FOLLOWUPS = 540
TOTAL_AUDIT_LOGS = 36
STAGE_COUNTS = {
    CustomerStage.INITIAL_CONTACT: 30, CustomerStage.REQUIREMENTS: 28,
    CustomerStage.PROPOSAL: 24, CustomerStage.NEGOTIATION: 18,
    CustomerStage.SIGNED: 12, CustomerStage.DELIVERY: 18, CustomerStage.ON_HOLD: 20,
}
TYPE_COUNTS = {CustomerType.BUSINESS: 30, CustomerType.GOVERNMENT: 15, CustomerType.AGENT: 35,
               CustomerType.CHANNEL: 20, CustomerType.CONSUMER: 50}
DEMO_USERS = tuple((key, name, title, Role(role), dept) for key, name, title, role, dept in V2_USERS)

# name, type, owner, stage, priority, amount (万元), next-date offset,
# support assignee.
DEMO_CUSTOMERS = (
    ("华东启航代理商", CustomerType.AGENT, "sales_a", CustomerStage.NEGOTIATION, Priority.HIGH, "85.00", -5, "generalist"),
    ("南城远联渠道商", CustomerType.CHANNEL, "sales_b", CustomerStage.REQUIREMENTS, Priority.MEDIUM, "36.50", 0, None),
    ("北区和序经销商", CustomerType.AGENT, "sales_a", CustomerStage.PROPOSAL, Priority.HIGH, "68.00", 6, "generalist"),
    ("西岭新澜代理商", CustomerType.AGENT, "sales_c", CustomerStage.INITIAL_CONTACT, Priority.LOW, None, -2, None),
    ("江滨云桥渠道商", CustomerType.CHANNEL, "sales_b", CustomerStage.DELIVERY, Priority.HIGH, "42.00", -10, None),
    ("滨江智能实验室", CustomerType.BUSINESS, "sales_a", CustomerStage.PROPOSAL, Priority.HIGH, "120.00", -3, "generalist"),
    ("青禾科创园数字化项目", CustomerType.BUSINESS, "sales_b", CustomerStage.REQUIREMENTS, Priority.MEDIUM, "260.00", 3, "generalist"),
    ("安澜医院信息中心", CustomerType.GOVERNMENT, "sales_a", CustomerStage.SIGNED, Priority.HIGH, "180.00", 0, None),
    ("明川材料研究所", CustomerType.BUSINESS, "sales_b", CustomerStage.ON_HOLD, Priority.LOW, "95.00", -12, None),
    ("澄岳精工产线试点", CustomerType.BUSINESS, "sales_d", CustomerStage.NEGOTIATION, Priority.MEDIUM, "73.00", 7, None),
    ("张景然", CustomerType.CONSUMER, "sales_a", CustomerStage.INITIAL_CONTACT, Priority.LOW, "0.80", -1, None),
    ("李芷宁", CustomerType.CONSUMER, "sales_b", CustomerStage.REQUIREMENTS, Priority.MEDIUM, "1.20", 2, None),
    ("王承泽", CustomerType.CONSUMER, "sales_a", CustomerStage.ON_HOLD, Priority.LOW, None, -8, None),
    ("赵明远", CustomerType.CONSUMER, "sales_c", CustomerStage.PROPOSAL, Priority.HIGH, "2.50", 0, "generalist"),
    ("刘书航", CustomerType.CONSUMER, "sales_d", CustomerStage.DELIVERY, Priority.MEDIUM, "1.60", 4, None),
)

# Allocate these names in fixture order without consuming the business-data RNG.
EXPANSION_NAMES = {
    CustomerType.AGENT: (
        "海岑科贸", "嘉衡渠道服务", "临浦恒声商贸", "拓帆设备销售", "云汀区域代理",
        "格桐商业服务", "津穗机电贸易", "新洲汇达分销", "尚泽经贸", "岳栖设备经销",
        "青湾启明科贸", "景越商贸", "宁川衡嘉渠道", "启岑科技贸易", "岚浦嘉序供应链",
        "川海联信代理", "星槐商贸", "德澜渠道运营", "辰浦设备贸易", "望川云越经销",
        "禾谷新程分销", "岳海科贸", "柏川明越贸易", "东湾泽远代理", "青栎科技分销",
        "昱禾机电商行", "万汀商贸", "景澄数码经销", "泓桥渠道服务", "金澜区域分销",
        "恒晟设备贸易", "澜港致新商贸", "栖云协盛经销", "启垣供应链服务", "桐海瑞联商贸",
        "明峪机电经销", "松岸汇程代理", "沐辰科贸", "澄海维序商贸", "景原渠道服务",
        "凌川致远分销", "禾星数码商贸", "望海启元贸易", "谷汀嘉合代理", "溪湾恒越经销",
        "隽禾设备商贸", "朗域渠道运营", "昆澜合川商贸", "新棠设备分销", "南麓合序代理",
    ),
    CustomerType.BUSINESS: (
        "松岚园区运营中心", "棠溪智慧仓储项目", "星浦电子质检中心", "海岳机电装备园", "云屿环境监测站",
        "锦澜教育实训中心", "沧麓材料检测中心", "江淮澄星研发中心", "竹湾社区服务中心", "临溪数据中心",
        "长汀智能装备基地", "景峪物流调度中心", "澜溪图书馆", "清浦交付中心", "溪岭节能改造项目",
        "沐河新材料产线", "云桐智慧园区", "滨岭实验教学中心", "千帆项目管理中心", "栖湖环境技术研究院",
        "青岳智慧水务项目", "岳澜能源管理中心", "澄禾农产品加工基地", "临江科教协同中心", "星湾产品研发实验室",
        "杉桥轨道实训基地", "青岑医疗器械验证中心", "宁澜物流园", "听松社区健康中心", "岚桥光学实验室",
        "嘉浦冷链配送中心", "望江精密加工基地", "锦原公共实训中心", "东麓工业软件验证中心", "鸣沙园区信息中心",
        "云岫数字档案馆", "松汀新能源试验场", "杉湾智慧教学项目", "丰栖工业设计中心", "景澜机械制造基地",
    ),
    CustomerType.CONSUMER: (
        "陈予安", "周宁秋", "林知远", "许文秋", "何嘉宁", "梁承宇", "沈亦初", "宋若兰", "罗晓霁",
        "唐可歆", "邵景禾", "顾新晴", "魏修远", "程意岚", "徐言蹊", "方海宁", "蒋舒桐", "邹景文",
        "秦思澄", "乔亦舟", "苏乐妍", "叶维宁", "郁晨依", "贺其峰", "孟知予", "韩沐秋", "袁以澄",
        "简芮宁", "丁润泽", "陆青庭", "温予晴", "姚远清", "邱怀瑾", "祝向晨", "潘予舟", "夏千语",
        "范一川", "纪书言", "彭思衡", "郝雨禾", "霍知微", "龚子谦", "雷明汐", "戴宛秋", "白若棠",
    ),
}


def _result(stage):
    return {
        CustomerStage.SIGNED: FollowupResult.WON,
        CustomerStage.DELIVERY: FollowupResult.WON,
        CustomerStage.ON_HOLD: FollowupResult.ON_HOLD,
    }.get(stage, FollowupResult.SUBSTANTIVE_DISCUSSION)


def _add_history(session, customer, now, offsets):
    """Offsets run oldest to newest; all dates stay in the 60-day baseline window."""
    methods = [FollowupMethod.PHONE, FollowupMethod.ONLINE_MEETING, FollowupMethod.WECHAT, FollowupMethod.EMAIL]
    for position, days in enumerate(offsets, 1):
        latest = position == len(offsets)
        anchor = int(customer.customer_id[-3:]) <= 15
        content = ("已确认本轮沟通结论并记录下一步计划。" if latest else "虚构演示跟进：核对使用场景、预算范围与方案安排。")
        if anchor and not latest:
            content = (
                "首次沟通并记录使用场景，客户同意后续了解演示方案。" if position == 1
                else "已演示基础功能，确认预算范围和实施周期仍需进一步核实。"
            )
        session.add(FollowupLog(
            log_id=f"seed-log-{customer.customer_id[-3:]}-{position}",
            customer_id=customer.customer_id,
            operator_id=customer.owner_id,
            followup_date=now - timedelta(days=days),
            followup_method=methods[(position - 1) % len(methods)],
            content=content
            + ("已发起技术支持需求，等待指派工程师反馈。" if latest and customer.need_support else ""),
            result=_result(customer.stage) if latest else (FollowupResult.INTERESTED if anchor and position == 1 else FollowupResult.FOLLOW_UP_NEEDED),
            next_plan="按约定日期回访并更新状态" if latest else ("整理需求清单" if anchor and position == 1 else "核对方案与参与人员"),
            next_followup_at=customer.next_followup_at if latest else (now - timedelta(days=days - 2)).date(),
            stage_after=(customer.stage if latest else (CustomerStage.INITIAL_CONTACT if anchor and position == 1 else CustomerStage.REQUIREMENTS)),
        ))


def _new_specs(rng):
    anchor_stages = Counter(row[3] for row in DEMO_CUSTOMERS)
    anchor_types = Counter(row[1] for row in DEMO_CUSTOMERS)
    stages = [stage for stage, count in STAGE_COUNTS.items() for _ in range(count - anchor_stages[stage])]
    kinds = [kind for kind, count in TYPE_COUNTS.items() for _ in range(count - anchor_types[kind])]
    rng.shuffle(stages)
    rng.shuffle(kinds)
    return list(zip(kinds, stages))


def _seed_business_fields(session, customer, number, now):
    customer.created_at = datetime.combine(customer.start_date, time.min)
    customer.high_priority_tags = [list(HighPriorityTag)[number % 4].value] if customer.priority == Priority.HIGH else []
    if customer.priority == Priority.HIGH and number % 5 == 0:
        customer.high_priority_tags = list(dict.fromkeys([*customer.high_priority_tags, HighPriorityTag.CUSTOM.value]))
        customer.high_priority_note = "重点项目，需按周同步进展。"
    if customer.stage == CustomerStage.DELIVERY:
        customer.delivery_status = DeliveryStatus.COMPLETE if number % 2 else DeliveryStatus.IN_PROGRESS
    if customer.stage in SIGNED_STAGES or customer.stage == CustomerStage.ON_HOLD and (number == 9 or number % 4 == 0):
        customer.signed_at = now - timedelta(days=number % 50 + 7)
        if customer.estimated_amount is not None:
            customer.contract_amount = customer.estimated_amount if number % 3 else None
            balance = (customer.estimated_amount / 2).quantize(Decimal("0.01"))
            customer.received_amount = balance
            if balance:
                session.add(CustomerPaymentLog(id=f"seed-payment-{number:03d}", customer_id=customer.customer_id,
                                               owner_id=customer.owner_id, delta_amount=balance,
                                               recorded_at=customer.signed_at + timedelta(days=3)))


def seed_database(session: Session, *, base_date: date = BASE_DATE) -> None:
    """Insert only missing fixture rows; retain existing user edits and history."""
    product = get_product(session)
    if product.template_code != "ai_solution" or {stage.name for stage in product.stages} != set(CustomerStage):
        return  # The AI demo fixtures must not inject stages into a different active template.
    now = datetime.combine(base_date, time(4, 0))
    for department_id, name in V2_DEPARTMENTS:
        if session.get(Department, department_id) is None:
            session.add(Department(department_id=department_id, name=name))
            session.flush()
    for user_id, name, job_title, role, department_id in DEMO_USERS:
        if session.get(User, user_id) is None:
            session.add(User(user_id=user_id, name=name, job_title=job_title, role=role,
                             department_id=department_id, is_active=True))
    session.flush()

    channels = list(SourceChannel)
    for number, row in enumerate(DEMO_CUSTOMERS, 1):
        customer_id = f"cust-{number:03d}"
        if session.get(Customer, customer_id) is not None:
            continue
        name, kind, owner_id, stage, priority, amount, next_offset, assignee = row
        owner = session.get(User, owner_id)
        last_days = (number % 5) + 1
        customer = Customer(
            customer_id=customer_id, customer_name=name, customer_type=kind,
            contact_name=f"联系人{number:02d}（已脱敏）", contact_info=f"138****{number:04d}",
            start_date=base_date - timedelta(days=60 + number), owner_id=owner_id,
            created_by_id=owner_id,
            department_id=owner.department_id, source_channel=channels[(number - 1) % len(channels)],
            stage=stage, priority=priority, estimated_amount=Decimal(amount) if amount else None,
            need_support=assignee is not None,
            support_detail="技术支持：请已指派的售前工程师核对演示环境并反馈方案兼容性。" if assignee else None,
            support_assignee_id=assignee, last_followup_at=now - timedelta(days=last_days),
            next_followup_at=base_date + timedelta(days=next_offset),
            remark="虚构演示数据；联系人和联系方式已脱敏。",
        )
        if number == 2:
            customer.collaborators.append(session.get(User, "sales_a"))
        session.add(customer)
        session.flush()
        _seed_business_fields(session, customer, number, now)
        _add_history(session, customer, now, [40 + number, 15 + number % 3, last_days])

    rng = random.Random(RANDOM_SEED)
    specs = _new_specs(rng)
    active_indices = [i for i, (_, stage) in enumerate(specs) if stage not in TERMINAL_STAGES]
    overdue_indices = set(rng.sample(active_indices, 18))  # four active overdue anchors + 18 = 22
    support_indices = set(rng.sample(active_indices, 15))  # five supported anchors + 15 = 20
    recent_indices = set(rng.sample(range(135), 15))       # 15 anchors + 15 = 30 recent logs
    owners = cycle(("sales_a", "sales_b", "sales_c", "sales_d"))
    names_by_type = {kind: iter(names) for kind, names in EXPANSION_NAMES.items()}
    for index, (kind, stage) in enumerate(specs):
        number = index + 16
        name_pool = {CustomerType.GOVERNMENT: CustomerType.BUSINESS, CustomerType.CHANNEL: CustomerType.AGENT}.get(kind, kind)
        name = next(names_by_type[name_pool])
        owner_id = next(owners)
        owner = session.get(User, owner_id)
        amount_range = {CustomerType.AGENT: (1000, 8000), CustomerType.BUSINESS: (3000, 25000), CustomerType.CONSUMER: (20, 500)}[name_pool]
        amount = Decimal(rng.randint(*amount_range)) / 100
        last_days = rng.randint(1, 6) if index in recent_indices else rng.randint(8, 28)
        next_offset = -rng.randint(1, 12) if index in overdue_indices else rng.randint(0, 25)
        # Inactive opportunities may retain an old plan, but are never classified overdue.
        if stage in TERMINAL_STAGES:
            next_offset = -rng.randint(1, 20)
        assignee = "generalist" if index in support_indices else None
        history_count = 4 if index < 90 else 3
        offsets = sorted(rng.sample(range(max(last_days + 1, 15), 61), history_count - 1), reverse=True) + [last_days]
        channel = channels[rng.randrange(len(channels))]
        chosen_priority = rng.choice(list(Priority))
        customer_id = f"cust-{number:03d}"
        if session.get(Customer, customer_id) is not None:
            continue
        customer = Customer(
            customer_id=customer_id, customer_name=name,
            customer_type=kind, contact_name=f"测试联系人{number:03d}（虚构）",
            contact_info=f"199****{number:04d}", start_date=base_date - timedelta(days=offsets[0]),
            owner_id=owner_id, created_by_id=owner_id,
            department_id=owner.department_id, source_channel=channel,
            stage=stage, priority=chosen_priority, estimated_amount=amount,
            need_support=assignee is not None,
            support_detail="虚构技术支持需求：核对测试环境与演示方案。" if assignee else None,
            support_assignee_id=assignee, last_followup_at=now - timedelta(days=last_days),
            next_followup_at=base_date + timedelta(days=next_offset), remark="固定种子生成的虚构演示资料，禁止用于真实联系。",
        )
        if index % 9 == 0:
            peer_id = "sales_b" if owner_id == "sales_a" else "sales_a"
            customer.collaborators.append(session.get(User, peer_id))
        session.add(customer)
        session.flush()
        _seed_business_fields(session, customer, number, now)
        _add_history(session, customer, now, offsets)

    # Stable IDs preserve the original four audit anchors and make reset reproducible.
    for index in range(TOTAL_AUDIT_LOGS):
        audit_id = f"audit-demo-{index + 1:03d}"
        if session.get(AuditLog, audit_id) is not None:
            continue
        if index < 4:
            actor_id, source, action, target_id = [
                ("sales_a", "web", "create_customer", "cust-001"),
                ("ceo", "web", "update_customer", "cust-006"),
                ("sales_a", "ai_skill", "add_followup", "cust-003"),
                ("sales_b", "ai_skill", "add_followup", "cust-007"),
            ][index]
        else:
            action = ["create_customer", "update_customer", "add_followup", "update_assignment"][index % 4]
            source = "ai_skill" if action == "add_followup" else "web"
            target_id = f"cust-{16 + (index * 7) % 135:03d}"
            owner_id = session.get(Customer, target_id).owner_id
            actor_id = owner_id if action in {"create_customer", "add_followup"} else "ceo"
        target = session.get(Customer, target_id)
        actor = session.get(User, actor_id)
        changes = {
            "create_customer": [{"field": "customer_name", "label": "客户名称", "old": None, "new": target.customer_name}],
            "update_customer": [{"field": "priority", "label": "优先级", "old": "中" if target.priority == "低" else "低", "new": target.priority}],
            "add_followup": [{"field": "stage", "label": "阶段", "old": "需求沟通" if target.stage == "初次接触" else "初次接触", "new": target.stage}],
            "update_assignment": [{"field": "owner_id", "label": "负责人", "old": "sales_b" if target.owner_id == "sales_a" else "sales_a", "new": target.owner_id}],
        }[action]
        kwargs = {"changes_json": json.dumps(changes, ensure_ascii=False)} if hasattr(AuditLog, "changes_json") else {}
        session.add(AuditLog(id=audit_id, created_at=now - timedelta(hours=36 - index),
            actor_id=actor_id, actor_name=actor.name, source=source, action=action,
            target_type="customer", target_id=target_id, target_name=target.customer_name,
            summary={"create_customer": "新建客户档案", "update_customer": "编辑客户档案", "add_followup": "新增跟进记录", "update_assignment": "变更负责人及协作人"}[action], **kwargs))
    session.flush()


def main():
    engine = create_db_engine(get_settings())
    try:
        create_tables(engine)
        with make_session_factory(engine)() as session:
            seed_database(session)
            session.commit()
        print(f"Demo seed ready: {len(DEMO_USERS)} accounts, {TOTAL_CUSTOMERS} customers, "
              f"{TOTAL_FOLLOWUPS} follow-ups, {TOTAL_AUDIT_LOGS} audit examples; baseline {BASE_DATE} (existing data preserved).")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
