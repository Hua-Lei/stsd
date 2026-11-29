"""用例库读接口的执行器适配。

执行器只通过这里读取修订声明和实现文件，不引用用例库的聚合或仓储。
"""

from __future__ import annotations

from collections.abc import Mapping

from stsd.executor.records import RevisionDetail
from stsd.library import (
    GetImplementationFiles,
    GetTestPointDetail,
    LibraryApp,
    LibraryError,
)


class LibraryRevisionReader:
    '''执行器读取修订声明和实现文件。'''

    def __init__(self, library: LibraryApp) -> None:
        self._library = library

    def get_revision(
        self, testpoint_id: str, revision_ver: int
    ) -> RevisionDetail | None:
        try:
            detail = self._library.get_testpoint_detail(
                GetTestPointDetail(
                    testpoint_id=testpoint_id, revision_ver=revision_ver
                )
            )
        except LibraryError:
            return None
        return RevisionDetail(
            testpoint_id=detail.testpoint_id,
            revision_ver=detail.revision_ver,
            project_id=detail.project_id,
            status=detail.status,
            implementation=detail.implementation,
            testpoint_deleted=detail.testpoint_deleted,
        )

    def get_files(
        self, testpoint_id: str, revision_ver: int
    ) -> Mapping[str, str] | None:
        try:
            return self._library.get_implementation_files(
                GetImplementationFiles(
                    testpoint_id=testpoint_id, revision_ver=revision_ver
                )
            )
        except LibraryError:
            return None
