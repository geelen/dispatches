from __future__ import annotations

import unittest

from dispatches_eval.optimizer import validate_candidate_skill
from dispatches_eval.util import EvaluationError


VALID = """---
name: dispatches
description: Use during repository work to preserve reviewable decisions.
---

Read `references/protocol.md` before work.
"""


class OptimizerValidationTests(unittest.TestCase):
    def test_accepts_minimal_installable_skill(self) -> None:
        validate_candidate_skill(VALID)

    def test_rejects_wrong_name(self) -> None:
        with self.assertRaisesRegex(EvaluationError, "retain"):
            validate_candidate_skill(VALID.replace("dispatches", "case-tuned"))

    def test_rejects_unknown_reference(self) -> None:
        with self.assertRaisesRegex(EvaluationError, "unknown references"):
            validate_candidate_skill(VALID + "Read `references/oracle.md`.\n")


if __name__ == "__main__":
    unittest.main()
