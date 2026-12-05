"""SQLAlchemy 映射：tasks / task_items。

一个任务一行；条目只保存 ``(seq, testpoint_id, revision_ver)``。任务锁定
后的不可变性和条目顺序由领域对象保证，表结构只保存事实。
"""

from __future__ import annotations

from sqlalchemy import (
    Column,
    Enum,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.orm import registry, relationship

from ...orm_common import UTCDateTime, enum_values
from ..domain.model import Status, Task, TaskItem

metadata = MetaData()
mapper_registry = registry(metadata=metadata)

tasks = Table(
    "tasks",
    metadata,
    Column("task_id", String, primary_key=True),
    Column("project_id", String, nullable=False, index=True),
    Column("project_version", String, nullable=False),
    Column("title", String),
    Column(
        "status",
        Enum(
            Status,
            values_callable=enum_values,
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
            name="task_status",
        ),
        nullable=False,
    ),
    Column("rev", Integer, nullable=False, default=0),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
)

task_items = Table(
    "task_items",
    metadata,
    Column(
        "task_id",
        String,
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("testpoint_id", String, primary_key=True),
    Column("revision_ver", Integer, nullable=False),
    Column("name", String, nullable=False, default=""),
    Column("seq", Integer, nullable=False),
    UniqueConstraint("task_id", "seq", name="uq_task_items_seq"),
)


def start_mappers() -> None:
    """装配映射。重复调用安全：已装配时直接返回。"""

    if mapper_registry.mappers:
        return
    mapper_registry.map_imperatively(TaskItem, task_items)
    mapper_registry.map_imperatively(
        Task,
        tasks,
        properties={
            "items": relationship(
                TaskItem,
                order_by=task_items.c.seq,
                cascade="all, delete-orphan",
                lazy="selectin",
            ),
        },
    )
