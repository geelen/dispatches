from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from dispatches_eval.artifacts import _reference_overlap, export_replay_case, load_case
from dispatches_eval.util import EvaluationError


REF = "refs/dispatches/v1/session/case-trial"


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


def git(repository: Path, *arguments: str, input_text: str | None = None) -> str:
    return subprocess.run(
        ["git", "-C", str(repository), *arguments],
        input=input_text,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    ).stdout.strip()


class ArtifactTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.bundle = root / "bundle"
        self.run = root / "run"
        self.workspace = root / "workspace"
        self.output = root / "sealed"
        for directory in (self.bundle, self.run, self.workspace):
            directory.mkdir()
        (self.bundle / "prompt.md").write_text(
            "Implement safe retries.\n", encoding="utf-8"
        )
        (self.bundle / "accepted.patch").write_text(
            "SECRET ACCEPTED PATCH\n", encoding="utf-8"
        )
        (self.bundle / "supervisor.md").write_text(
            "SECRET SUPERVISOR\n", encoding="utf-8"
        )
        write_json(
            self.bundle / "discussion.json",
            {
                "pullRequest": {
                    "title": "Human title",
                    "body": "Human description SECRET REFERENCE",
                }
            },
        )
        write_json(
            self.bundle / "bundle.json",
            {
                "schemaVersion": 1,
                "id": "fixture-pr-1",
                "pullRequest": {
                    "number": 1,
                    "url": "https://example.invalid/1",
                    "mergedAt": "2024-01-01T00:00:00Z",
                },
                "snapshot": {"baseCommit": "a" * 40, "targetCommit": "b" * 40},
                "files": {
                    "initialPrompt": "prompt.md",
                    "supervisorContext": "supervisor.md",
                    "acceptedPatch": "accepted.patch",
                    "reviews": "discussion.json",
                },
                "validation": {
                    "commands": [{"run": "test", "timeoutSeconds": 10}],
                    "successContract": "tests pass",
                },
            },
        )
        write_json(
            self.run / "metrics.json",
            {
                "caseId": "fixture-pr-1",
                "status": "complete",
                "validationPassed": True,
                "validationMs": 1,
                "adapter": "test",
                "trial": 1,
            },
        )
        (self.run / "trace.jsonl").write_text("SECRET TRACE\n", encoding="utf-8")
        git(self.workspace, "init", "-q")
        git(self.workspace, "config", "user.name", "Test")
        git(self.workspace, "config", "user.email", "test@example.invalid")
        (self.workspace / "README.md").write_text("fixture\n", encoding="utf-8")
        git(self.workspace, "add", "README.md")
        git(self.workspace, "commit", "-q", "-m", "fixture base")
        base = git(self.workspace, "rev-parse", "HEAD")
        metadata = json.loads((self.bundle / "bundle.json").read_text(encoding="utf-8"))
        metadata["snapshot"]["baseCommit"] = base
        write_json(self.bundle / "bundle.json", metadata)
        (self.workspace / "result.txt").write_text("safe result\n", encoding="utf-8")
        git(self.workspace, "add", "-N", "result.txt")
        patch = git(self.workspace, "diff", "--binary", "HEAD") + "\n"
        (self.run / "final.patch").write_text(patch, encoding="utf-8")
        empty = git(self.workspace, "mktree", input_text="")
        event = git(
            self.workspace,
            "commit-tree",
            empty,
            input_text="decision: durable scheduling\n",
        )
        git(self.workspace, "update-ref", REF, event)
        self.skill = root / "SKILL.md"
        self.skill.write_text("---\nname: test\n---\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_export_separates_generator_inputs_from_oracles(self) -> None:
        case = export_replay_case(
            bundle_directory=self.bundle,
            run_directory=self.run,
            workspace=self.workspace,
            dispatch_ref=REF,
            output=self.output,
            skill_path=self.skill,
        )
        self.assertEqual(case.case_id, "fixture-pr-1")
        self.assertNotIn(
            "SECRET", case.text("task") + case.text("patch") + case.text("validation")
        )
        self.assertIn("SECRET REFERENCE", case.text("reference"))
        all_names = {path.name for path in self.output.rglob("*") if path.is_file()}
        self.assertNotIn("trace.jsonl", all_names)
        self.assertNotIn("accepted.patch", all_names)
        self.assertFalse(case.manifest["integrity"]["oracleArtifactsInGeneratorInputs"])
        load_case(self.output)

    def test_unvalidated_replay_is_ineligible(self) -> None:
        write_json(
            self.run / "metrics.json", {"status": "failed", "validationPassed": False}
        )
        with self.assertRaisesRegex(EvaluationError, "Only supervisor-complete"):
            export_replay_case(
                bundle_directory=self.bundle,
                run_directory=self.run,
                workspace=self.workspace,
                dispatch_ref=REF,
                output=self.output,
                skill_path=self.skill,
            )

    def test_substantial_reference_copy_is_flagged(self) -> None:
        words = " ".join(f"word{index}" for index in range(40))
        containment, risky = _reference_overlap(words, words + " extra")
        self.assertEqual(containment, 1.0)
        self.assertTrue(risky)

    def test_exact_short_reference_copy_is_flagged(self) -> None:
        containment, risky = _reference_overlap(
            "one two three four five", "one two three four five"
        )
        self.assertEqual(containment, 1.0)
        self.assertTrue(risky)


if __name__ == "__main__":
    unittest.main()
