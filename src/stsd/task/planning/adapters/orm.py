'''SQLAlchemy ORM 映射：tasks / plans / plan_items。

Task（身份与元数据）与 Planning（计划状态与条目）是两个 1:1 的聚合，
分别落在 ``tasks`` 与 ``plans`` 表；计划条目在 ``plan_items``。执行记录
（``runs``）只引用 ``task_id``，不进入这两个聚合。

与 library 使用同一套 imperative mapping 约定。
'''

from __future__ import annotations

from sqlalchemy import (Boolean, Column, Enum, ForeignKey, Integer, MetaData,
                        String, Table, UniqueConstraint)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import composite, registry, relationship

from ...orm_common import UTCDateTime, enum_values
from ..domain.model import (CopyMode, Planning, Status, Task, PlanItem,
                            TestPointRef)

metadata = MetaData()
mapper_registry = registry(metadata=metadata)


tasks = Table(
    'tasks', metadata,
    Column('task_id', String, primary_key=True),
    Column('proj_id', String, nullable=False, index=True),
    Column('project_version', String, nullable=False),
    Column('task_title', String),
    Column('source_task_id', String),
    Column('copy_mode', Enum(
        CopyMode, values_callable=enum_values, native_enum=False,
        validate_strings=True, create_constraint=True, name='task_copy_mode',
    ), nullable=True),
    Column('created_at', UTCDateTime, nullable=False),
    Column('updated_at', UTCDateTime, nullable=False),
)

plans = Table(
    'plans', metadata,
    Column('task_id', String,
           ForeignKey('tasks.task_id', ondelete='CASCADE'),
           primary_key=True),
    Column('status', Enum(
        Status, values_callable=enum_values, native_enum=False,
        validate_strings=True, create_constraint=True, name='plan_status',
    ), nullable=False),
    Column('rev', Integer, nullable=False, default=0),
    Column('content_hash', String),
    Column('updated_at', UTCDateTime, nullable=False),
)

plan_items = Table(
    'plan_items', metadata,
    Column('task_id', String,
           ForeignKey('plans.task_id', ondelete='CASCADE'),
           primary_key=True),
    # PlanItem 上有同名的委托属性，映射键加 ref_ 前缀避免冲突；
    # 数据库列名仍是 testpoint_id / revision_ver / content_hash。
    Column('testpoint_id', String, key='ref_testpoint_id', primary_key=True),
    Column('seq', Integer, nullable=False),
    Column('revision_ver', Integer, key='ref_revision_ver',
           nullable=False),
    Column('content_hash', String, key='ref_content_hash', nullable=False),
    Column('pinned', Boolean, nullable=False, default=False),
    Column('title', String, key='ref_title', nullable=True),
    UniqueConstraint('task_id', 'seq', name='uq_plan_items_seq'),
)


def start_mappers() -> None:
    """建立 Task / Planning / PlanItem 的 imperative mapping（幂等）。"""

    global _mappers_started
    if _mappers_started:
        return
    mapper_registry.map_imperatively(Task, tasks)
    mapper_registry.map_imperatively(
        PlanItem, plan_items,
        properties={
            # TestPointRef 是冻结值对象：标识 + 指纹作为一个整体映射。
            'testpoint_ref': composite(
                TestPointRef,
                plan_items.c.ref_testpoint_id,
                plan_items.c.ref_revision_ver,
                plan_items.c.ref_content_hash,
                plan_items.c.pinned,
                plan_items.c.ref_title,
            ),
        },
    )
    mapper_registry.map_imperatively(
        Planning, plans,
        properties={
            'items': relationship(
                PlanItem,
                order_by=plan_items.c.seq,
                cascade='all, delete-orphan',
                lazy='selectin',  # 聚合查出来就带着条目，会话关闭后也能读
            ),
        },
    )
    _mappers_started = True


def init_db(engine: Engine) -> None:
    '''建表；组合根在启动时调用一次。旧库不会自动迁移。'''
    metadata.create_all(engine)


_mappers_started = False
