'''Agent 用例库写端口的用例库适配。

只有审批通过后 Agent 才会调用这里。用例库的业务错误（目录已删除、修订已
冻结、版本不存在等）统一折叠成 ``ToolFailure``，写工具把它作为工具结果交回
模型，不让库异常穿透 Agent；返回写进工具回执的实体标识。
'''

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from stsd.agent.errors import ToolFailure
from stsd.agent.ports import LibraryWriter
from stsd.library import (
    AddTestPoint,
    CreateSection,
    LibraryApp,
    LibraryError,
    RequirementRef,
    ReviseTestPoint,
    RevisionDetail,
    RevisionProvenance,
    SetImplementation,
    TestCaseSpec,
)
from stsd.shared.implementation import InvalidImplementation, parse_implementation


class LibraryWriterAdapter(LibraryWriter):
    '''用用例库的写接口实现 ``LibraryWriter``。'''

    def __init__(self, library: LibraryApp) -> None:
        self._library = library

    def create_section(
        self,
        actor_id: str,
        project_id: str,
        parent_id: str | None,
        name: str,
    ) -> dict[str, Any]:
        try:
            section = self._library.create_section(
                CreateSection(
                    actor_id=actor_id,
                    project_id=project_id,
                    parent_id=parent_id,
                    name=name,
                )
            )
        except LibraryError as exc:
            raise _tool_failure(exc) from exc
        return {'node_id': section.node_id}

    def add_testpoint(
        self,
        actor_id: str,
        project_id: str,
        section_id: str,
        name: str,
        proj_ver: str,
        description: str,
        requirements: Sequence[Mapping[str, Any]] = (),
        spec: Mapping[str, Any] | None = None,
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            req_refs = tuple(
                RequirementRef.from_dict(item) for item in requirements
            )
            parsed_spec = TestCaseSpec.from_dict(spec)
            parsed_provenance = (
                RevisionProvenance.from_dict(provenance)
                if provenance is not None
                else None
            )
            testpoint = self._library.add_testpoint(
                AddTestPoint(
                    actor_id=actor_id,
                    project_id=project_id,
                    section_id=section_id,
                    name=name,
                    proj_ver=proj_ver,
                    description=description,
                    requirements=req_refs,
                    spec=parsed_spec,
                    provenance=parsed_provenance,
                )
            )
        except LibraryError as exc:
            raise _tool_failure(exc) from exc
        return {
            'testpoint_id': testpoint.node_id,
            'revision_ver': testpoint.latest_revision_ver,
        }

    def revise_testpoint(
        self,
        actor_id: str,
        testpoint_id: str,
        proj_ver: str,
        name: str,
        description: str,
        requirements: Sequence[Mapping[str, Any]] = (),
        spec: Mapping[str, Any] | None = None,
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            req_refs = tuple(
                RequirementRef.from_dict(item) for item in requirements
            )
            parsed_spec = TestCaseSpec.from_dict(spec)
            parsed_provenance = (
                RevisionProvenance.from_dict(provenance)
                if provenance is not None
                else None
            )
            detail = self._library.revise_testpoint(
                ReviseTestPoint(
                    actor_id=actor_id,
                    testpoint_id=testpoint_id,
                    proj_ver=proj_ver,
                    revision_detail=RevisionDetail(
                        name=name,
                        description=description,
                        requirements=req_refs,
                        spec=parsed_spec,
                    ),
                    provenance=parsed_provenance,
                )
            )
        except LibraryError as exc:
            raise _tool_failure(exc) from exc
        return {
            'testpoint_id': detail.testpoint_id,
            'revision_ver': detail.revision_ver,
        }

    def set_implementation(
        self,
        actor_id: str,
        testpoint_id: str,
        revision_ver: int,
        implementation: Mapping[str, Any],
        files: Mapping[str, str],
        provenance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            declaration = parse_implementation(implementation)
        except InvalidImplementation as exc:
            raise ToolFailure('INVALID_IMPLEMENTATION', str(exc)) from exc
        try:
            parsed_provenance = (
                RevisionProvenance.from_dict(provenance)
                if provenance is not None
                else None
            )
            detail = self._library.set_implementation(
                SetImplementation(
                    actor_id=actor_id,
                    testpoint_id=testpoint_id,
                    revision_ver=revision_ver,
                    implementation=declaration,
                    files=files,
                    provenance=parsed_provenance,
                )
            )
        except LibraryError as exc:
            raise _tool_failure(exc) from exc
        return {
            'testpoint_id': detail.testpoint_id,
            'revision_ver': detail.revision_ver,
        }


def _tool_failure(exc: LibraryError) -> ToolFailure:
    return ToolFailure(exc.code, exc.message)
