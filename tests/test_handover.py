from __future__ import annotations

import json
import os
import pathlib
import shlex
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

    def test_start_initializes_and_reuses_ledger(self) -> None:
        first = self.handover("start", "--ref", REF)
        self.assertIn("events: 1", first.stdout)
        second = self.handover("start", "--ref", REF)
        self.assertIn("events: 1", second.stdout)
        self.handover("verify", "--ref", REF)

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

    def test_resolved_test_failure_is_not_review_focus(self) -> None:
        self.append_sample_events()
        failure = self.handover(
            "append",
            "--ref",
            REF,
            "--type",
            "test_failure",
            "--summary",
            "Fixture failed",
            "--change-unit",
            "fixture",
        ).stdout.split()[-1]
        failure_event = json.loads(
            self.command("git", "show", f"{failure}:event.json").stdout
        )
        self.handover(
            "append",
            "--ref",
            REF,
            "--type",
            "test_run",
            "--summary",
            "Fixture passes",
            "--change-unit",
            "fixture",
            "--resolves",
            failure_event["event_id"],
            "--resolution",
            "confirmed",
        )
        pr = self.handover("pr", "--ref", REF).stdout
        review_focus = pr.split("## Review Focus", 1)
        if len(review_focus) == 2:
            self.assertNotIn("Fixture failed", review_focus[1])

    def test_explicit_resolution_removes_review_warning(self) -> None:
        self.append_sample_events()
        risk = self.handover(
            "append",
            "--ref",
            REF,
            "--type",
            "review_risk",
            "--summary",
            "Check JSON errors",
            "--change-unit",
            "cli",
        ).stdout.split()[-1]
        risk_event = json.loads(
            self.command("git", "show", f"{risk}:event.json").stdout
        )
        self.handover(
            "append",
            "--ref",
            REF,
            "--type",
            "decision",
            "--summary",
            "JSON errors verified",
            "--change-unit",
            "shared-contract",
            "--resolves",
            risk_event["event_id"],
            "--resolution",
            "confirmed",
        )
        review = self.handover(
            "review",
            "--ref",
            REF,
            "--base",
            "HEAD",
        ).stdout
        self.assertNotIn("## Reviewer Warnings", review)
        self.assertIn("## Resolved Warnings", review)
        self.assertIn("Check JSON errors", review)
        self.assertIn("Resolution (confirmed): JSON errors verified", review)

    def test_invalid_resolution_is_rejected_before_append(self) -> None:
        self.append_sample_events()
        before = self.command("git", "rev-parse", REF).stdout.strip()
        result = self.command(
            sys.executable,
            str(CLI),
            "append",
            "--ref",
            REF,
            "--type",
            "decision",
            "--summary",
            "Invalid resolution",
            "--change-unit",
            "validation",
            "--resolves",
            "not-an-event-id",
            "--resolution",
            "confirmed",
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown event ID", result.stderr)
        after = self.command("git", "rev-parse", REF).stdout.strip()
        self.assertEqual(before, after)

    def test_start_publishes_local_only_events(self) -> None:
        self.append_sample_events()
        for index in range(7):
            self.handover(
                "append",
                "--ref",
                REF,
                "--type",
                "decision",
                "--summary",
                f"Additional local event {index}",
            )
        local = self.command("git", "rev-parse", REF).stdout.strip()
        remote = self.repo / "remote.git"
        self.command("git", "init", "-q", "--bare", str(remote))
        self.command("git", "remote", "add", "origin", str(remote))
        self.command("git", "push", "-q", "origin", "main")

        self.handover("start", "--ref", REF, "--remote", "origin")
        published = self.command(
            "git",
            "ls-remote",
            "--refs",
            "origin",
            REF,
        ).stdout.split()[0]
        self.assertEqual(local, published)

        fresh = self.repo / "fresh"
        self.command("git", "clone", "-q", str(remote), str(fresh))
        started = subprocess.run(
            [
                sys.executable,
                str(CLI),
                "start",
                "--ref",
                REF,
                "--remote",
                "origin",
            ],
            cwd=fresh,
            text=True,
            capture_output=True,
            env={**os.environ, "HANDOVER_AGENT_ID": "test-agent"},
        )
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertIn("Initialize the handover ledger", started.stdout)
        self.assertIn("Additional local event 6", started.stdout)

        self.handover(
            "append",
            "--ref",
            REF,
            "--type",
            "decision",
            "--summary",
            "Local-only follow-up",
        )
        ahead = self.command("git", "rev-parse", REF).stdout.strip()
        self.handover("start", "--ref", REF, "--remote", "origin")
        published = self.command(
            "git",
            "ls-remote",
            "--refs",
            "origin",
            REF,
        ).stdout.split()[0]
        self.assertEqual(ahead, published)

    def test_remote_append_preserves_simultaneous_local_append(self) -> None:
        self.append_sample_events()
        remote = self.repo / "remote.git"
        self.command("git", "init", "-q", "--bare", str(remote))
        self.command("git", "remote", "add", "origin", str(remote))
        self.command("git", "push", "-q", "origin", "main")
        self.handover("start", "--ref", REF, "--remote", "origin")

        hook = self.repo / ".git" / "hooks" / "pre-push"
        hook.write_text(
            "#!/bin/sh\n"
            f"{shlex.quote(sys.executable)} {shlex.quote(str(CLI))} append "
            f"--ref {shlex.quote(REF)} --type decision "
            "--summary 'Concurrent local event'\n",
            encoding="utf-8",
        )
        hook.chmod(0o755)

        result = self.command(
            sys.executable,
            str(CLI),
            "append",
            "--ref",
            REF,
            "--remote",
            "origin",
            "--type",
            "decision",
            "--summary",
            "Remote event",
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no local event was discarded", result.stderr)

        local = self.command("git", "rev-parse", REF).stdout.strip()
        remote_head = self.command(
            "git",
            "ls-remote",
            "--refs",
            "origin",
            REF,
        ).stdout.split()[0]
        local_event = json.loads(
            self.command("git", "show", f"{local}:event.json").stdout
        )
        remote_event = json.loads(
            self.command("git", "show", f"{remote_head}:event.json").stdout
        )
        self.assertEqual(local_event["summary"], "Concurrent local event")
        self.assertEqual(remote_event["summary"], "Remote event")
        self.assertNotEqual(local, remote_head)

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

    def test_review_maps_dotfiles_without_stripping_the_dot(self) -> None:
        self.append_sample_events()
        base = self.command("git", "rev-parse", "HEAD").stdout.strip()
        (self.repo / ".config").write_text("mapped\n", encoding="utf-8")
        self.command("git", "add", ".config")
        self.command("git", "commit", "-q", "-m", "add mapped dotfile")
        self.handover(
            "append",
            "--ref",
            REF,
            "--type",
            "implementation_note",
            "--summary",
            "Add dotfile configuration",
            "--code-ref",
            ".config",
        )
        review = self.handover(
            "review",
            "--ref",
            REF,
            "--base",
            base,
        ).stdout
        self.assertIn("Changed files without ledger code refs: none", review)
        self.assertIn("Ledger code refs outside the diff: app.txt", review)
        self.assertNotIn("Ledger code refs outside the diff: .config", review)

    def test_remote_writer_must_review_advanced_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as root_value:
            root = pathlib.Path(root_value)
            seed = root / "seed"
            remote = root / "remote.git"
            writer_one = root / "writer-one"
            writer_two = root / "writer-two"

            def run_at(
                cwd: pathlib.Path,
                *args: str,
                check: bool = True,
            ) -> subprocess.CompletedProcess[str]:
                result = subprocess.run(
                    args,
                    cwd=cwd,
                    text=True,
                    capture_output=True,
                    env={**os.environ, "HANDOVER_AGENT_ID": "test-agent"},
                )
                if check and result.returncode != 0:
                    self.fail(
                        f"{' '.join(args)} failed\n"
                        f"stdout={result.stdout}\nstderr={result.stderr}"
                    )
                return result

            seed.mkdir()
            run_at(seed, "git", "init", "-q", "-b", "main")
            run_at(seed, "git", "config", "user.name", "Test Agent")
            run_at(seed, "git", "config", "user.email", "agent@example.test")
            (seed / "README.md").write_text("seed\n", encoding="utf-8")
            run_at(seed, "git", "add", "README.md")
            run_at(seed, "git", "commit", "-q", "-m", "seed")
            run_at(root, "git", "init", "-q", "--bare", str(remote))
            run_at(seed, "git", "remote", "add", "origin", str(remote))
            run_at(seed, "git", "push", "-q", "-u", "origin", "main")
            run_at(root, "git", "clone", "-q", str(remote), str(writer_one))
            run_at(root, "git", "clone", "-q", str(remote), str(writer_two))
            for writer in (writer_one, writer_two):
                run_at(writer, "git", "config", "user.name", "Test Agent")
                run_at(
                    writer,
                    "git",
                    "config",
                    "user.email",
                    "agent@example.test",
                )
                run_at(
                    writer,
                    sys.executable,
                    str(CLI),
                    "start",
                    "--ref",
                    REF,
                    "--remote",
                    "origin",
                )

            run_at(
                writer_one,
                sys.executable,
                str(CLI),
                "append",
                "--ref",
                REF,
                "--remote",
                "origin",
                "--type",
                "decision",
                "--summary",
                "Writer one decision",
            )
            writer_two_before = run_at(
                writer_two,
                "git",
                "rev-parse",
                REF,
            ).stdout.strip()
            status = run_at(
                writer_two,
                sys.executable,
                str(CLI),
                "status",
                "--ref",
                REF,
                "--remote",
                "origin",
                check=False,
            )
            self.assertNotEqual(status.returncode, 0)
            self.assertIn("run `handover start", status.stderr)
            writer_two_after = run_at(
                writer_two,
                "git",
                "rev-parse",
                REF,
            ).stdout.strip()
            self.assertEqual(writer_two_before, writer_two_after)

            stale = run_at(
                writer_two,
                sys.executable,
                str(CLI),
                "append",
                "--ref",
                REF,
                "--remote",
                "origin",
                "--type",
                "decision",
                "--summary",
                "Writer two decision",
                check=False,
            )
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("remote ledger advanced", stale.stderr)
            self.assertIn("Writer one decision", stale.stderr)

            still_stale = run_at(
                writer_two,
                sys.executable,
                str(CLI),
                "append",
                "--ref",
                REF,
                "--remote",
                "origin",
                "--type",
                "decision",
                "--summary",
                "Writer two decision",
                check=False,
            )
            self.assertNotEqual(still_stale.returncode, 0)
            self.assertIn("--reviewed-head", still_stale.stderr)

            remote_head = run_at(
                writer_two,
                "git",
                "ls-remote",
                "--refs",
                "origin",
                REF,
            ).stdout.split()[0]
            writer_one_event = json.loads(
                run_at(
                    writer_two,
                    "git",
                    "show",
                    f"{remote_head}:event.json",
                ).stdout
            )
            appended = run_at(
                writer_two,
                sys.executable,
                str(CLI),
                "append",
                "--ref",
                REF,
                "--remote",
                "origin",
                "--type",
                "decision",
                "--summary",
                "Writer one decision does not affect writer two",
                "--reviewed-head",
                remote_head,
                "--resolves",
                writer_one_event["event_id"],
                "--resolution",
                "no-effect",
            )
            appended_head = appended.stdout.split()[-1]
            appended_event = json.loads(
                run_at(
                    writer_two,
                    "git",
                    "show",
                    f"{appended_head}:event.json",
                ).stdout
            )
            self.assertEqual(appended_event["reviewed_remote_head"], remote_head)
            verified = run_at(
                writer_two,
                sys.executable,
                str(CLI),
                "verify",
                "--ref",
                REF,
                "--remote",
                "origin",
            )
            self.assertIn("events=3", verified.stdout)


if __name__ == "__main__":
    unittest.main()
