"""SQLAlchemy 映射：failure_analyses 与 run_analysis_reports。

一条执行结果一行研判；证据只保存引用与人工补充的短文本，HTTP 正文仍按需
从结果模块读取。一次运行只保留最近生成的一份 AI 分析报告及其研判指纹。
"""

from __future__ import annotations

import json

from sqlalchemy import (
    Column,
    Connection,
    Enum,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    TypeDecorator,
    UniqueConstraint,
    delete,
)
from sqlalchemy.orm import registry

from ...orm_common import UTCDateTime, enum_values
from ..domain.model import (
    AnalysisCategory,
    AnalysisStatus,
    EvidenceRef,
    FailureAnalysis,
    RegressionVerification,
    ReportBasisItem,
    RunAnalysisReport,
)

metadata = MetaData()
mapper_registry = registry(metadata=metadata)


class EvidenceJSON(TypeDecorator):
    """把判据引用列表序列化成 TEXT。"""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        items = () if value is None else value
        return json.dumps(
            [item.to_dict() for item in items],
            ensure_ascii=False,
            separators=(",", ":"),
        )

    def process_result_value(self, value, dialect):
        if value is None:
            return ()
        return tuple(
            EvidenceRef.from_dict(item) for item in json.loads(value)
        )


class VerificationsJSON(TypeDecorator):
    """把回归验证记录列表序列化成 TEXT。"""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        items = () if value is None else value
        return json.dumps(
            [item.to_dict() for item in items],
            ensure_ascii=False,
            separators=(",", ":"),
        )

    def process_result_value(self, value, dialect):
        if value is None:
            return ()
        return tuple(
            RegressionVerification.from_dict(item)
            for item in json.loads(value)
        )


failure_analyses = Table(
    "failure_analyses",
    metadata,
    Column("analysis_id", String, primary_key=True),
    Column("project_id", String, nullable=False, index=True),
    Column("run_id", String, nullable=False),
    Column("task_id", String, nullable=False),
    Column("task_name", String, nullable=False, default=""),
    Column("project_version", String, nullable=False, default=""),
    Column("target_base_url", String, nullable=False, default=""),
    Column("testpoint_id", String, nullable=False),
    Column("revision_ver", Integer, nullable=False),
    Column("testpoint_name", String, nullable=False, default=""),
    Column("result_status", String, nullable=False, default=""),
    Column(
        "category",
        Enum(
            AnalysisCategory,
            values_callable=enum_values,
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
            name="analysis_category",
        ),
        nullable=True,
    ),
    Column(
        "status",
        Enum(
            AnalysisStatus,
            values_callable=enum_values,
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
            name="analysis_status",
        ),
        nullable=False,
    ),
    Column("basis", Text, nullable=False, default=""),
    Column(
        "suggested_category",
        Enum(
            AnalysisCategory,
            values_callable=enum_values,
            native_enum=False,
            validate_strings=True,
            create_constraint=True,
            name="analysis_suggested_category",
        ),
        nullable=True,
    ),
    Column("model_analysis", Text, nullable=False, default=""),
    Column("evidence_json", EvidenceJSON, nullable=False, default=()),
    Column(
        "verifications_json",
        VerificationsJSON,
        nullable=False,
        default=(),
        server_default="[]",
    ),
    Column("expected", Text, nullable=False, default=""),
    Column("actual", Text, nullable=False, default=""),
    Column("repro_steps", Text, nullable=False, default=""),
    Column("environment", Text, nullable=False, default=""),
    Column("created_by", String, nullable=False),
    Column("created_at", UTCDateTime, nullable=False),
    Column("updated_by", String, nullable=False),
    Column("updated_at", UTCDateTime, nullable=False),
    Column("confirmed_by", String, nullable=True),
    Column("confirmed_at", UTCDateTime, nullable=True),
    UniqueConstraint(
        "run_id",
        "testpoint_id",
        "revision_ver",
        name="uq_failure_analyses_result",
    ),
    Index(
        "ix_failure_analyses_project_run",
        "project_id",
        "run_id",
    ),
)


class ReportBasisJSON(TypeDecorator):
    """把报告引用的研判指纹列表序列化成 TEXT。"""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        items = () if value is None else value
        return json.dumps(
            [item.to_dict() for item in items],
            ensure_ascii=False,
            separators=(",", ":"),
        )

    def process_result_value(self, value, dialect):
        if value is None:
            return ()
        return tuple(
            ReportBasisItem.from_dict(item)
            for item in json.loads(value)
        )


run_analysis_reports = Table(
    "run_analysis_reports",
    metadata,
    Column("run_id", String, primary_key=True),
    Column("project_id", String, nullable=False, index=True),
    Column("task_id", String, nullable=False),
    Column("content", Text, nullable=False),
    Column("generated_by", String, nullable=False),
    Column("generated_at", UTCDateTime, nullable=False),
    Column("based_on_json", ReportBasisJSON, nullable=False, default=()),
)


def start_mappers() -> None:
    """装配映射。重复调用安全：已装配时直接返回。"""

    if mapper_registry.mappers:
        return
    mapper_registry.map_imperatively(
        FailureAnalysis,
        failure_analyses,
        properties={
            "evidence": failure_analyses.c.evidence_json,
            "verifications": failure_analyses.c.verifications_json,
        },
    )
    mapper_registry.map_imperatively(
        RunAnalysisReport,
        run_analysis_reports,
        properties={"based_on": run_analysis_reports.c.based_on_json},
    )


def upgrade_schema(engine) -> None:
    """给旧版 failure_analyses 表补上回归验证列；重复执行安全。"""

    from sqlalchemy import inspect
    from sqlalchemy import text as sql_text

    inspector = inspect(engine)
    if "failure_analyses" not in set(inspector.get_table_names()):
        return
    columns = {
        column["name"]
        for column in inspector.get_columns("failure_analyses")
    }
    if "verifications_json" in columns:
        return
    with engine.begin() as connection:
        connection.execute(
            sql_text(
                "ALTER TABLE failure_analyses ADD COLUMN verifications_json "
                "TEXT NOT NULL DEFAULT '[]'"
            )
        )


def purge_project(connection: Connection, project_id: str) -> None:
    '''清理项目在本模块下的失败分析与运行报告；不自行提交事务。'''

    connection.execute(
        delete(failure_analyses).where(
            failure_analyses.c.project_id == project_id
        )
    )
    connection.execute(
        delete(run_analysis_reports).where(
            run_analysis_reports.c.project_id == project_id
        )
    )
