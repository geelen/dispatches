from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from dispatches_eval.ledger import export_ledger, read_ledger, validate_ref_name
from dispatches_eval.util import EvaluationError


REF = "refs/dispatches/v1/session/test-trial"


def git(repository: Path, *arguments: str, input_text: str | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(repository), *arguments],
        input=input_text,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return result.stdout.strip()


class LedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.repository = Path(self.temporary.name) / "repo"
        self.repository.mkdir()
        git(self.repository, "init", "-q")
        git(self.repository, "config", "user.name", "Test")
        git(self.repository, "config", "user.email", "test@example.invalid")
        self.empty = git(self.repository, "mktree", input_text="")
        first = git(
            self.repository, "commit-tree", self.empty, input_text="plan: start\n"
        )
        second = git(
            self.repository,
            "commit-tree",
            self.empty,
            "-p",
            first,
            input_text="test: verified\n\nDispatch-Evidence: unit test\n",
        )
        git(self.repository, "update-ref", REF, second)
        self.first = first
        self.second = second

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_reads_exact_linear_empty_tree_chain(self) -> None:
        events = read_ledger(self.repository, REF)
        self.assertEqual([event.oid for event in events], [self.first, self.second])
        self.assertEqual(events[1].trailers["Dispatch-Evidence"], ["unit test"])

    def test_rejects_merge_parent_even_when_first_parent_is_linear(self) -> None:
        side = git(
            self.repository, "commit-tree", self.empty, input_text="risk: side\n"
        )
        merge = git(
            self.repository,
            "commit-tree",
            self.empty,
            "-p",
            self.second,
            "-p",
            side,
            input_text="resolution: merged\n",
        )
        git(self.repository, "update-ref", REF, merge, self.second)
        with self.assertRaisesRegex(EvaluationError, "exact linear chain"):
            read_ledger(self.repository, REF)

    def test_rejects_non_empty_tree(self) -> None:
        (self.repository / "event.json").write_text("{}\n", encoding="utf-8")
        git(self.repository, "add", "event.json")
        tree = git(self.repository, "write-tree")
        event = git(
            self.repository,
            "commit-tree",
            tree,
            "-p",
            self.second,
            input_text="risk: bad format\n",
        )
        git(self.repository, "update-ref", REF, event, self.second)
        with self.assertRaisesRegex(EvaluationError, "non-empty tree"):
            read_ledger(self.repository, REF)

    def test_rejects_subject_outside_protocol_allowlist(self) -> None:
        event = git(
            self.repository,
            "commit-tree",
            self.empty,
            "-p",
            self.second,
            input_text="validation: unsupported subject\n",
        )
        git(self.repository, "update-ref", REF, event, self.second)
        with self.assertRaisesRegex(EvaluationError, "unsupported subject"):
            read_ledger(self.repository, REF)

    def test_export_is_self_verifying(self) -> None:
        skill = Path(self.temporary.name) / "SKILL.md"
        skill.write_text("---\nname: test\n---\n", encoding="utf-8")
        output = Path(self.temporary.name) / "export"
        manifest = export_ledger(self.repository, REF, output, skill_path=skill)
        self.assertEqual(manifest["eventCount"], 2)
        self.assertTrue((output / "objects.bundle").is_file())
        git(self.repository, "bundle", "verify", str(output / "objects.bundle"))

    def test_rejects_normal_code_branch_ref(self) -> None:
        with self.assertRaisesRegex(EvaluationError, "Not a Dispatches"):
            validate_ref_name("refs/heads/main")


if __name__ == "__main__":
    unittest.main()
