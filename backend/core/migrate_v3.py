"""Remove fixed vocabulary checks while preserving rows, dependent FKs, and history."""

from sqlalchemy.schema import CreateTable

from backend.core.database import Base


def migrate_v3(engine):
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.exec_driver_sql("PRAGMA legacy_alter_table=ON")
        try:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            columns = {row[1] for row in connection.exec_driver_sql("PRAGMA table_info(customers)")}
            if columns and "extra_fields" not in columns:
                for name in ("users", "customers"):
                    table = Base.metadata.tables[name]
                    connection.exec_driver_sql(f"ALTER TABLE {name} RENAME TO {name}_v2")
                    connection.execute(CreateTable(table))
                    names = ", ".join(column.name for column in table.columns if column.name != "extra_fields")
                    connection.exec_driver_sql(f"INSERT INTO {name} ({names}) SELECT {names} FROM {name}_v2")
                    connection.exec_driver_sql(f"DROP TABLE {name}_v2")
                    for index in table.indexes:
                        index.create(connection)
                if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
                    raise RuntimeError("CRM v3 迁移外键校验失败")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.exec_driver_sql("PRAGMA legacy_alter_table=OFF")
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
