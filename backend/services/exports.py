"""Authorized full-result CSV streams, safe for spreadsheet applications."""

import csv
from io import StringIO
from itertools import chain
import json

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.core.rbac import serialize_customer
from backend.models import AuditLog, Customer
from backend.services.audit import audit_statement, serialize_audit
from backend.services.customers import filtered_customers_statement


def safe_cell(value):
    if value is None:
        return ""
    if hasattr(value, "value"):
        value = value.value
    if hasattr(value, "isoformat"):
        value = value.isoformat()
    value = str(value)
    # Spreadsheet parsers may ignore leading whitespace before a formula.
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        value = "'" + value
    return value


def csv_chunks(headers, rows):
    yield "\ufeff".encode("utf-8")
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, dialect="excel", lineterminator="\r\n")
    for row in chain([headers], rows):
        buffer.seek(0)
        buffer.truncate(0)
        writer.writerow([safe_cell(value) for value in row])
        yield buffer.getvalue().encode("utf-8")


def customer_export_rows(session: Session, actor, filters):
    statement = filtered_customers_statement(session, actor, filters).options(
        selectinload(Customer.owner), selectinload(Customer.collaborators)
    ).order_by(Customer.customer_id)
    headers = ["客户ID", "客户名称", "类型", "联系人", "电话", "负责人", "阶段", "优先级",
               "预计金额（万元）", "需支持", "支持事项", "最近跟进", "下次跟进", "来源", "备注"]
    def rows():
        for customer in session.scalars(statement.execution_options(yield_per=100)):
            safe = serialize_customer(actor, customer)
            yield [safe["customer_id"], safe["customer_name"], safe["customer_type"], safe["contact_name"],
                   safe["contact_info"], customer.owner.name, safe["stage"], safe["priority"],
                   safe.get("estimated_amount", ""), "是" if safe["need_support"] else "否", safe["support_detail"],
                   safe["last_followup_at"], safe["next_followup_at"], safe["source_channel"], safe["remark"]]
    return headers, rows()


def audit_export_rows(session: Session, actor, *, source=None, action=None, keyword=None):
    statement = audit_statement(session, actor, source=source, action=action, keyword=keyword).order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
    headers = ["日志ID", "操作时间", "操作人", "来源", "操作", "客户ID", "客户名称", "摘要", "变更明细"]
    def rows():
        for record in session.scalars(statement.execution_options(yield_per=100)):
            safe = serialize_audit(record, actor)
            diff = "；".join(f"{item.get('label', item.get('field', ''))}：{json.dumps(item.get('old'), ensure_ascii=False)} → {json.dumps(item.get('new'), ensure_ascii=False)}" for item in safe["changes"] if isinstance(item, dict))
            yield [safe["id"], safe["created_at"], safe["actor_name"], safe["source"], safe["action"],
                   safe["target_id"], safe["target_name"], safe["summary"], diff]
    return headers, rows()
