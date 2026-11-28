from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from app.jobs import JobManager
from app.settings import Settings
from studio.memory.project import Project
from studio.params import ProjectParams


class JobManagerTests(unittest.TestCase):
    def test_cancel_sets_project_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = Project.create(
                mode="wish",
                brief="cancel",
                params=ProjectParams(),
                base_root=root / "projects",
            )
            settings = Settings.load(
                Path("/nonexistent/.env"),
                environ={"APP_PORT": "14112"},
                mock=True,
            )
            settings = settings.__class__(**{**settings.__dict__, "data_root": root})
            jobs = JobManager(settings, mock=True)

            def runner(cancel_event):
                while not cancel_event.is_set():
                    time.sleep(0.01)
                return {"project_id": project.data["id"]}

            self.assertTrue(jobs.start(project.data["id"], "wish", runner))
            time.sleep(0.05)
            self.assertTrue(jobs.running(project.data["id"]))
            self.assertTrue(jobs.cancel(project.data["id"]))
            self.assertTrue(jobs.wait(project.data["id"], 5))
            loaded = Project.load(project.data["id"], base_root=root / "projects")
            self.assertEqual(loaded.data["status"], "cancelled")
            self.assertFalse(jobs.cancel(project.data["id"]))

    def test_duplicate_start_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = Project.create(
                mode="wish",
                brief="dup",
                params=ProjectParams(),
                base_root=root / "projects",
            )
            settings = Settings.load(
                Path("/nonexistent/.env"),
                environ={"APP_PORT": "14112"},
                mock=True,
            )
            settings = settings.__class__(**{**settings.__dict__, "data_root": root})
            jobs = JobManager(settings, mock=True)
            gate = __import__("threading").Event()

            def runner(cancel_event):
                gate.wait(2)
                return {"project_id": project.data["id"]}

            self.assertTrue(jobs.start(project.data["id"], "wish", runner))
            self.assertFalse(jobs.start(project.data["id"], "wish", runner))
            gate.set()
            self.assertTrue(jobs.wait(project.data["id"], 5))


if __name__ == "__main__":
    unittest.main()
