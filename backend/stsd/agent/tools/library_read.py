"""用例树、测试点详情与实现文件只读工具。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from stsd.agent.errors import ToolFailure
from stsd.agent.records import RevisionDetail, SectionNode

from .common import (
    _NULLABLE_STRING,
    ToolContext,
    ToolSpec,
    _optional_positive_int,
    _optional_text,
    _parameters,
    _required_positive_int,
    _required_text,
)


def tool_specs() -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name='get_section_tree',
            description=(
                '读取某个目录下未删除的直接子节点；不传 section_id 时读项目根。'
                '测试点节点带最新修订号与状态。'
            ),
            parameters_schema=_parameters(
                {'section_id': _NULLABLE_STRING}
            ),
            requires_approval=False,
            execute=_get_section_tree,
        ),
        ToolSpec(
            name='get_testpoint_detail',
            description=(
                '读取测试点某一修订的名称、描述、状态与实现声明；不传 '
                'revision_ver 时读最新修订（草稿或已冻结）。'
            ),
            parameters_schema=_parameters(
                {
                    'testpoint_id': {'type': 'string'},
                    'revision_ver': {'type': ['integer', 'null']},
                },
                ('testpoint_id',),
            ),
            requires_approval=False,
            execute=_get_testpoint_detail,
        ),
        ToolSpec(
            name='get_implementation_files',
            description=(
                '读取某修订实现包内路径到代码文本的映射，用于生成或修复实现前'
                '了解现有代码。'
            ),
            parameters_schema=_parameters(
                {
                    'testpoint_id': {'type': 'string'},
                    'revision_ver': {'type': 'integer'},
                },
                ('testpoint_id', 'revision_ver'),
            ),
            requires_approval=False,
            execute=_get_implementation_files,
        ),
    )


def _get_section_tree(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    section_id = _optional_text(arguments, 'section_id')
    nodes = context.library.get_section_tree(
        context.project_id, section_id
    )
    if nodes is None:
        raise ToolFailure(
            'SECTION_NOT_FOUND',
            f'section {section_id!r} not found'
            if section_id
            else 'project root is not readable',
        )
    return {
        'section_id': section_id,
        'nodes': [_section_node_dict(node) for node in nodes],
    }


def _get_testpoint_detail(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    testpoint_id = _required_text(arguments, 'testpoint_id')
    revision_ver = _optional_positive_int(arguments, 'revision_ver')
    if revision_ver is None:
        detail = context.library.get_testpoint_latest(
            context.project_id, testpoint_id
        )
        if detail is None:
            raise ToolFailure(
                'TESTPOINT_NOT_FOUND',
                f'testpoint {testpoint_id!r} not found',
            )
    else:
        detail = context.library.get_testpoint_detail(
            context.project_id, testpoint_id, revision_ver
        )
        if detail is None:
            raise ToolFailure(
                'REVISION_NOT_FOUND',
                f'revision {revision_ver} of testpoint {testpoint_id!r} '
                'not found',
            )
    return _detail_dict(detail)


def _get_implementation_files(
    context: ToolContext, arguments: Mapping[str, Any]
) -> Mapping[str, Any]:
    testpoint_id = _required_text(arguments, 'testpoint_id')
    revision_ver = _required_positive_int(arguments, 'revision_ver')
    # 先用项目作用域内的详情确认归属，不能凭 ID 读其他项目的实现。
    detail = context.library.get_testpoint_detail(
        context.project_id, testpoint_id, revision_ver
    )
    if detail is None:
        raise ToolFailure(
            'REVISION_NOT_FOUND',
            f'revision {revision_ver} of testpoint {testpoint_id!r} '
            'not found',
        )
    files = context.library.get_implementation_files(
        testpoint_id, revision_ver
    )
    if files is None:
        raise ToolFailure(
            'IMPLEMENTATION_REQUIRED',
            f'revision {revision_ver} of testpoint {testpoint_id!r} has no '
            'readable implementation',
        )
    return {
        'testpoint_id': testpoint_id,
        'revision_ver': revision_ver,
        'files': dict(files),
    }


def _section_node_dict(node: SectionNode) -> dict[str, Any]:
    payload: dict[str, Any] = {
        'node_type': node.node_type,
        'node_id': node.node_id,
        'parent_id': node.parent_id,
        'name': node.name,
        'latest_revision_ver': node.latest_revision_ver,
        'latest_revision_status': node.latest_revision_status,
        'latest_frozen_revision_ver': node.latest_frozen_revision_ver,
    }
    if node.node_type == 'testpoint':
        payload['requirement_ids'] = list(node.requirement_ids)
        payload['category'] = node.category
    return payload


def _detail_dict(detail: RevisionDetail) -> dict[str, Any]:
    return {
        'testpoint_id': detail.testpoint_id,
        'project_id': detail.project_id,
        'revision_ver': detail.revision_ver,
        'name': detail.name,
        'description': detail.description,
        'proj_ver': detail.proj_ver,
        'status': detail.status,
        'testpoint_deleted': detail.testpoint_deleted,
        'requirements': [dict(item) for item in detail.requirements],
        'spec': None if detail.spec is None else dict(detail.spec),
        'implementation': (
            detail.implementation.to_dict()
            if detail.implementation is not None
            else None
        ),
    }
