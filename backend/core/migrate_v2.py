"""Upgrade the SQLite vocabulary without deleting customer or activity history."""

from sqlalchemy.schema import CreateTable

from backend.core.database import Base


# Keep the default AI identity and other existing IDs where the job remains compatible.
V2_USERS = (
    ("ceo", "晟总", "总负责人", "company_leader", "root"),
    ("guo", "郭总", "总负责人", "company_leader", "root"),
    ("sales_a", "岑", "AI 专家", "ai_expert", "sales"),
    ("sales_b", "庞", "AI 专家", "ai_expert", "sales"),
    ("sales_c", "张", "AI 专家", "ai_expert", "operations"),
    ("sales_d", "马", "AI 专家", "ai_expert", "sales"),
    ("generalist", "AI综合专家", "AI综合专家", "ai_generalist", "operations"),
)
V2_DEPARTMENTS = (("root", "总裁办"), ("operations", "市场部"), ("sales", "销售部"))


def migrate_v2(engine):
    with engine.connect() as conn:
        # DDL must be transactional on SQLite. With legacy rename + FK checks
        # temporarily disabled, dependent tables keep referring to live names.
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("PRAGMA legacy_alter_table=ON")
        try:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(customers)")}
            if not columns or "delivery_status" in columns:
                conn.commit()
                return
            if conn.exec_driver_sql("SELECT 1 FROM users WHERE user_id IN ('guo','generalist') LIMIT 1").first():
                raise RuntimeError("CRM v2 account IDs guo/generalist already exist; resolve the identity conflict before upgrading")
            for name in ("users", "customers", "followup_logs"):
                conn.exec_driver_sql(f"ALTER TABLE {name} RENAME TO {name}_v1")
                conn.execute(CreateTable(Base.metadata.tables[name]))
            for department_id, name in V2_DEPARTMENTS:
                conn.exec_driver_sql(
                    "INSERT INTO departments (department_id,name,parent_id) VALUES (?,?,NULL) "
                    "ON CONFLICT(department_id) DO UPDATE SET name=excluded.name,parent_id=NULL",
                    (department_id, name),
                )
            # Retired accounts remain inactive FK anchors for historical operators,
            # audits and existing tokens. The token store is never copied or edited.
            conn.exec_driver_sql("""
                INSERT INTO users (user_id,name,job_title,role,department_id,is_active)
                SELECT user_id,name,job_title,
                       CASE role WHEN 'company_leader' THEN 'company_leader' ELSE 'ai_expert' END,
                       CASE WHEN department_id IN ('root','sales','operations') THEN department_id ELSE 'sales' END,
                       CASE WHEN role='company_leader' AND user_id<>'sysadmin' THEN is_active ELSE 0 END
                FROM users_v1
            """)
            for user_id, name, title, role, dept in V2_USERS:
                conn.exec_driver_sql(
                    "INSERT INTO users (user_id,name,job_title,role,department_id,is_active) VALUES (?,?,?,?,?,1) "
                    "ON CONFLICT(user_id) DO UPDATE SET name=excluded.name,job_title=excluded.job_title,"
                    "role=excluded.role,department_id=excluded.department_id,"
                    "is_active=(SELECT old.is_active FROM users_v1 old WHERE old.user_id=excluded.user_id)",
                    (user_id, name, title, role, dept),
                )
            conn.exec_driver_sql("""
                INSERT INTO customers (
                    customer_id,customer_name,customer_type,contact_name,contact_info,start_date,created_at,
                    owner_id,created_by_id,department_id,source_channel,stage,priority,estimated_amount,
                    need_support,support_detail,support_assignee_id,last_followup_at,next_followup_at,remark,
                    delivery_status,high_priority_tags,signed_at,received_amount
                )
                SELECT c.customer_id,c.customer_name,
                       CASE c.customer_type WHEN '代理' THEN CASE WHEN instr(c.customer_name,'渠道')>0 THEN '渠道' ELSE '代理商' END
                           WHEN '项目' THEN 'B端' ELSE c.customer_type END,
                       c.contact_name,c.contact_info,c.start_date,c.start_date || ' 00:00:00.000000',
                       u.user_id,c.created_by_id,u.department_id,c.source_channel,
                       CASE c.stage WHEN '方案报价' THEN '解决方案' WHEN '合作细节' THEN '谈判跟进'
                           WHEN '成交' THEN 'FDE交付' WHEN '流失' THEN '搁置' ELSE c.stage END,
                       c.priority,c.estimated_amount,c.need_support,c.support_detail,
                       CASE WHEN c.support_assignee_id IS NOT NULL THEN 'generalist' END,
                       c.last_followup_at,c.next_followup_at,c.remark,
                       CASE WHEN c.stage='成交' THEN '交付完成' END,'[]',
                       coalesce(history.signed_at, CASE WHEN c.stage='成交'
                           THEN coalesce(c.last_followup_at,c.start_date || ' 00:00:00.000000') END),0
                FROM customers_v1 c JOIN users u ON u.user_id=CASE c.owner_id
                    WHEN 'marketing' THEN 'sales_c' WHEN 'sales_director' THEN 'sales_d'
                    WHEN 'sales_director_b' THEN 'sales_d' WHEN 'sales_e' THEN 'sales_c'
                    WHEN 'sales_f' THEN 'sales_d' WHEN 'sales_g' THEN 'sales_c' WHEN 'sales_h' THEN 'sales_d'
                    WHEN 'marketing_b' THEN 'sales_c' WHEN 'sysadmin' THEN 'ceo' ELSE c.owner_id END
                LEFT JOIN (SELECT customer_id,min(followup_date) AS signed_at FROM followup_logs_v1
                           WHERE stage_after='成交' GROUP BY customer_id) history ON history.customer_id=c.customer_id
            """)
            conn.exec_driver_sql("INSERT INTO followup_logs SELECT * FROM followup_logs_v1")
            # Preserve the old rows above, then remove the temporary schema copies.
            for name in ("followup_logs", "customers", "users"):
                conn.exec_driver_sql(f"DROP TABLE {name}_v1")
                for index in Base.metadata.tables[name].indexes:
                    index.create(conn)
            conn.exec_driver_sql("UPDATE departments SET parent_id=NULL")
            if conn.exec_driver_sql("PRAGMA foreign_key_check").first():
                raise RuntimeError("CRM v2 migration failed foreign key validation")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.exec_driver_sql("PRAGMA legacy_alter_table=OFF")
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
