"""任务计划的领域层：Task 元数据、Planning 聚合、值对象与领域规则。"""

from .hashing import compute_testpoint_content_hash, compute_plan_content_hash
from .model import (
    TestPointRef,
    CopyMode,
    Planning,
    Status,
    Task,
    PlanItem,
    normalize_title,
    utc_now,
    validate_project_version,
)
from .versioning import normalize_software_version, version_key

__all__ = [
    "TestPointRef",
    "CopyMode",
    "Planning",
    "Status",
    "Task",
    "PlanItem",
    "compute_testpoint_content_hash",
    "compute_plan_content_hash",
    "normalize_software_version",
    "normalize_title",
    "utc_now",
    "validate_project_version",
    "version_key",
]
