"""研判 Markdown 的本地文件存储。

每个项目一个子目录，先写临时文件再原子替换，重复导出同一研判会覆盖原文件。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from ..ports import ExportedFile


class LocalAnalysisExporter:
    def __init__(self, root: str | Path) -> None:
        self._root = Path(root)

    def save(
        self, project_id: str, file_name: str, content: str
    ) -> ExportedFile:
        directory = self._root / "triage" / _safe_segment(project_id, "project")
        directory.mkdir(parents=True, exist_ok=True)
        name = _safe_file_name(file_name)
        path = directory / name
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(content, encoding="utf-8")
        temp.replace(path)
        return ExportedFile(
            file_name=name,
            file_path=str(path),
            saved_at=datetime.now(timezone.utc),
        )


def _safe_segment(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._")
    return cleaned or fallback


def _safe_file_name(value: str) -> str:
    name = Path(value).name
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", name).strip("._")
    if not cleaned:
        return "triage.md"
    return cleaned if cleaned.lower().endswith(".md") else f"{cleaned}.md"
