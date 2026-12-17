"""运行级 AI 分析报告测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from stsd.config import get_engine, get_session_factory
from stsd.shared.execution import CheckResult
from stsd.task.analysis import (
    ConfirmAnalysis,
    CreateAnalysis,
    EvidenceRef,
    GenerateRunReport,
    GetRunReport,
    GetRunReportStatus,
    ResultSnapshot,
    ReopenAnalysis,
    RunReportNotFound,
    TriageIncomplete,
    build_analysis_app,
)
from stsd.task.analysis.adapters import orm as analysis_orm


class FakeEvidence:
    def __init__(self, snapshots: tuple[ResultSnapshot, ...]) -> None:
        self.snapshots = snapshots

    def get_result(self, project_id, run_id, testpoint_id, revision_ver):
        for item in self.get_results(project_id, run_id) or ():
            if (
                item.testpoint_id == testpoint_id
                and item.revision_ver == revision_ver
            ):
                return item
        return None

    def get_results(self, project_id, run_id):
        items = tuple(
            item for item in self.snapshots if item.run_id == run_id
        )
        return items or None

    def get_traces(self, project_id, run_id, testpoint_id, revision_ver):
        return ()


class FakeProjectNames:
    def get_name(self, project_id: str) -> str | None:
        return "Demo"


class FakeRunAssistant:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, request):
        self.calls += 1
        self.request = request
        return f"# 运行分析\n\n已确认 {len(request.analyses)} 条。"


def snapshot(testpoint_id: str, status: str, name: str) -> ResultSnapshot:
    return ResultSnapshot(
        run_id="run-1",
        task_id="task-1",
        task_name="登录回归",
        project_version="v1.0",
        target_base_url="http://example.test",
        testpoint_id=testpoint_id,
        revision_ver=1,
        testpoint_name=name,
        status=status,
        duration_ms=1.0,
        received_at="2026-12-14T06:00:00.000Z",
    )


FAILED = snapshot("tp-1", "failed", "登录成功")
NOT_RUN = snapshot("tp-2", "not_run", "注销")
PASSED = snapshot("tp-3", "passed", "首页")


class RunReportServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.engine = get_engine(
            f'sqlite:///{Path(self._tmp.name) / "run-report.db"}'
        )
        analysis_orm.start_mappers()
        analysis_orm.metadata.create_all(self.engine)
        self.sf = get_session_factory(self.engine)
        self.assistant = FakeRunAssistant()
        self.app = build_analysis_app(
            self.sf,
            FakeEvidence((FAILED, NOT_RUN, PASSED)),
            project_names=FakeProjectNames(),
            run_assistant=self.assistant,
        )

    def tearDown(self) -> None:
        self.engine.dispose()
        self._tmp.cleanup()

    def create(self, **overrides):
        values = {
            "project_id": "project-1",
            "actor_id": "user-1",
            "run_id": "run-1",
            "testpoint_id": "tp-1",
            "revision_ver": 1,
            "category": "environment_issue",
            "basis": "目标服务拒绝连接",
            "evidence": (
                EvidenceRef.from_values("check", check_name="test_login"),
            ),
        }
        values.update(overrides)
        return self.app.create_analysis(CreateAnalysis(**values))

    def test_status_lists_missing_and_draft(self) -> None:
        draft = self.create(testpoint_id="tp-2")
        status = self.app.get_run_report_status(
            GetRunReportStatus(project_id="project-1", run_id="run-1")
        )
        self.assertEqual(status.required_count, 2)
        self.assertEqual(status.confirmed_count, 0)
        self.assertEqual(
            [(p.testpoint_id, p.reason) for p in status.pending],
            [("tp-1", "missing"), ("tp-2", "draft")],
        )
        self.assertFalse(status.has_report)
        self.assertIsNotNone(draft.analysis_id)

    def test_generate_requires_confirmed_triage(self) -> None:
        self.create()
        with self.assertRaises(TriageIncomplete):
            self.app.generate_run_report(
                GenerateRunReport(
                    project_id="project-1",
                    actor_id="user-1",
                    run_id="run-1",
                )
            )
        self.assertEqual(self.assistant.calls, 0)

    def test_generate_save_and_stale_after_reopen(self) -> None:
        first = self.create()
        second = self.create(testpoint_id="tp-2")
        for view in (first, second):
            self.app.confirm_analysis(
                ConfirmAnalysis(
                    project_id="project-1",
                    actor_id="user-1",
                    analysis_id=view.analysis_id,
                )
            )
        status = self.app.get_run_report_status(
            GetRunReportStatus(project_id="project-1", run_id="run-1")
        )
        self.assertEqual(status.confirmed_count, 2)
        self.assertEqual(status.pending, ())
        report = self.app.generate_run_report(
            GenerateRunReport(
                project_id="project-1",
                actor_id="user-2",
                run_id="run-1",
            )
        )
        self.assertEqual(self.assistant.calls, 1)
        self.assertEqual(len(self.assistant.request.analyses), 2)
        self.assertEqual(len(self.assistant.request.results), 3)
        self.assertEqual(self.assistant.request.project_name, "Demo")
        self.assertFalse(report.stale)
        self.assertTrue(report.file_name.endswith(".md"))
        self.assertIn("已确认 2 条", report.content)

        saved = self.app.get_run_report(
            GetRunReport(project_id="project-1", run_id="run-1")
        )
        self.assertFalse(saved.stale)
        self.assertEqual(saved.content, report.content)

        self.app.reopen_analysis(
            ReopenAnalysis(
                project_id="project-1",
                actor_id="user-1",
                analysis_id=first.analysis_id,
            )
        )
        status = self.app.get_run_report_status(
            GetRunReportStatus(project_id="project-1", run_id="run-1")
        )
        self.assertTrue(status.has_report)
        self.assertTrue(status.stale)
        stale = self.app.get_run_report(
            GetRunReport(project_id="project-1", run_id="run-1")
        )
        self.assertTrue(stale.stale)
        self.assertIn("标注：报告基于旧研判", stale.content)

        self.app.confirm_analysis(
            ConfirmAnalysis(
                project_id="project-1",
                actor_id="user-1",
                analysis_id=first.analysis_id,
            )
        )
        regenerated = self.app.generate_run_report(
            GenerateRunReport(
                project_id="project-1",
                actor_id="user-1",
                run_id="run-1",
            )
        )
        self.assertFalse(regenerated.stale)
        self.assertNotIn("标注：报告基于旧研判", regenerated.content)

    def test_missing_report_and_run(self) -> None:
        with self.assertRaises(RunReportNotFound):
            self.app.get_run_report(
                GetRunReport(project_id="project-1", run_id="run-1")
            )
        with self.assertRaises(Exception):
            self.app.get_run_report_status(
                GetRunReportStatus(project_id="project-1", run_id="nope")
            )


if __name__ == "__main__":
    unittest.main()


class RunReportApiTest(unittest.TestCase):
    def setUp(self) -> None:
        import os
        from unittest.mock import patch

        from fastapi.testclient import TestClient

        from stsd.agent.ports import LLMCompleted, LLMRequest
        from stsd.api import create_app
        from stsd.library.adapters.files import LocalFileStore
        from stsd.task.results import RecordTaskResults
        from stsd.shared.execution import RevisionResult
        from tests.auth_helpers import register_and_login

        class FakeLLM:
            def stream(self, request: LLMRequest):
                yield LLMCompleted(text="# 运行分析报告\n\n内容")

        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._env = patch.dict(
            os.environ,
            {
                "STSD_WORK_ROOT": str(base / "exec"),
                "STSD_RUNTIME": "local",
                "STSD_EXPORT_ROOT": str(base / "exports"),
            },
        )
        self._env.start()
        self.engine = get_engine(f'sqlite:///{base / "report-api.db"}')
        self.app = create_app(
            engine=self.engine,
            file_store=LocalFileStore(base / "files"),
            llm=FakeLLM(),
            start_worker=False,
        )
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.headers, self.user = register_and_login(
            self.client, "Alice", "a@example.com"
        )
        self.client.headers.update(self.headers)
        project = self.client.post(
            "/api/projects",
            headers=self.headers,
            json={
                "name": "Demo",
                "web_config": {
                    "default_env_id": "default",
                    "environments": [
                        {
                            "id": "default",
                            "name": "默认环境",
                            "base_url": "http://example.test",
                        }
                    ],
                },
            },
        ).json()
        self.project_id = project["project_id"]
        self.client.post(
            f"/api/projects/{self.project_id}/versions",
            headers=self.headers,
            json={
                "proj_ver": "v1.0",
                "docs": [{"kind": "requirements", "text": "需求"}],
            },
        )
        task = self.client.post(
            f"/api/projects/{self.project_id}/tasks",
            headers=self.headers,
            json={"project_version": "v1.0", "title": "回归"},
        ).json()
        self.app.state.context.task.results.record_task_results(
            RecordTaskResults(
                task_id=task["task_id"],
                run_id="run-1",
                task_name="回归",
                project_version="v1.0",
                target_base_url="http://example.test",
                results=(
                    RevisionResult(
                        testpoint_id="tp-1",
                        revision_ver=1,
                        status="failed",
                        output="boom",
                    ),
                ),
            )
        )
        self.base = f"/api/projects/{self.project_id}/runs/run-1/analysis-report"

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.engine.dispose()
        self._env.stop()
        self._tmp.cleanup()

    def test_status_generate_get(self) -> None:
        status = self.client.get(f"{self.base}/status")
        self.assertEqual(status.status_code, 200)
        body = status.json()
        self.assertEqual(body["required_count"], 1)
        self.assertEqual(len(body["pending"]), 1)
        self.assertFalse(body["has_report"])

        missing = self.client.get(self.base)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["error"]["code"], "RUN_REPORT_NOT_FOUND")

        blocked = self.client.post(self.base, headers=self.headers)
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["error"]["code"], "TRIAGE_INCOMPLETE")

        created = self.client.post(
            f"/api/projects/{self.project_id}/analyses",
            headers=self.headers,
            json={
                "run_id": "run-1",
                "testpoint_id": "tp-1",
                "revision_ver": 1,
                "category": "case_error",
                "basis": "断言写错",
            },
        ).json()
        self.client.post(
            f"/api/projects/{self.project_id}/analyses/"
            f"{created['analysis_id']}/confirm",
            headers=self.headers,
        )
        generated = self.client.post(self.base, headers=self.headers)
        self.assertEqual(generated.status_code, 200)
        report = generated.json()
        self.assertTrue(report["file_name"].endswith(".md"))
        self.assertFalse(report["stale"])
        self.assertIn("运行分析报告", report["content"])

        saved = self.client.get(self.base)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["content"], report["content"])
