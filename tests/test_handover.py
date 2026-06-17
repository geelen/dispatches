from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "handover.py"
REF = "refs/dispatches/v1/session/test"


class HandoverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.repo = pathlib.Path(self.tempdir.name)
        self.command("git", "init", "-q", "-b", "main")
        self.command("git", "config", "user.name", "Test Agent")
        self.command("git", "config", "user.email", "agent@example.test")
        (self.repo / "app.txt").write_text("alpha\n", encoding="utf-8")
        self.command("git", "add", "app.txt")
        self.command("git", "commit", "-q", "-m", "initial")

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def command(
        self,
        *args: str,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            args,
            cwd=self.repo,
            text=True,
            capture_output=True,
            env={**os.environ, "HANDOVER_AGENT_ID": "test-agent"},
        )
        if check and result.returncode != 0:
            self.fail(
                f"{' '.join(args)} failed\nstdout={result.stdout}\nstderr={result.stderr}"
            )
        return result

    def handover(self, *args: str) -> subprocess.CompletedProcess[str]:
        return self.command(sys.executable, str(CLI), *args)

    def append_sample_events(self) -> None:
        self.handover(
            "init",
            "--ref",
            REF,
            "--session",
            "test-session",
            "--timestamp",
            "2026-06-17T09:00:00Z",
        )
        self.handover(
            "append",
            "--ref",
            REF,
            "--type",
            "decision",
            "--summary",
            "Keep validation in the service",
            "--change-unit",
            "validation",
            "--code-ref",
            "app.txt:1",
            "--timestamp",
            "2026-06-17T09:05:00Z",
        )
        self.handover(
            "append",
            "--ref",
            REF,
            "--type",
            "test_run",
            "--summary",
            "Unit tests passed",
            "--change-unit",
            "validation",
            "--evidence",
            "python -m unittest",
            "--timestamp",
            "2026-06-17T09:10:00Z",
        )

    def test_append_log_and_verify(self) -> None:
        self.append_sample_events()
        verified = self.handover("verify", "--ref", REF)
        self.assertIn("events=3", verified.stdout)

        logged = self.handover("log", "--ref", REF, "--jsonl")
        events = [json.loads(line) for line in logged.stdout.splitlines()]
        self.assertEqual(
            [event["type"] for event in events],
            ["ledger_initialized", "decision", "test_run"],
        )
        self.assertEqual(
            events[1]["parent_event_ids"],
            [events[0]["event_id"]],
        )

    def test_renderers(self) -> None:
        self.append_sample_events()
        daily = self.handover(
            "daily",
            "--ref",
            REF,
            "--date",
            "2026-06-17",
        ).stdout
        self.assertIn("# Daily Dispatch: 2026-06-17", daily)
        self.assertIn("Keep validation in the service", daily)

        pr = self.handover("pr", "--ref", REF).stdout
        self.assertIn("# Pull Request Handover", pr)
        self.assertIn("### validation", pr)
        self.assertIn("Unit tests passed", pr)
        self.assertNotIn("### general", pr)

    def test_attach_amends_head_with_trailers(self) -> None:
        self.append_sample_events()
        self.handover("attach", "--ref", REF, "--unit", "validation")
        message = self.command("git", "show", "-s", "--format=%B", "HEAD").stdout
        self.assertIn(f"Handover-Ref: {REF}", message)
        self.assertIn("Handover-Head:", message)
        self.assertIn("Handover-Unit: validation", message)

    def test_review_reports_unmapped_files(self) -> None:
        self.append_sample_events()
        base = self.command("git", "rev-parse", "HEAD").stdout.strip()
        (self.repo / "other.txt").write_text("unmapped\n", encoding="utf-8")
        self.command("git", "add", "other.txt")
        self.command("git", "commit", "-q", "-m", "add unmapped file")
        review = self.handover(
            "review",
            "--ref",
            REF,
            "--base",
            base,
        ).stdout
        self.assertIn("other.txt", review)
        self.assertIn("Commits missing handover trailers", review)


if __name__ == "__main__":
    unittest.main()
