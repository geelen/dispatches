from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dispatches_eval.replay import (
    ReplayProfile,
    _copy_profiled_bundle,
    _create_worker_skill,
    _find_replay_staging,
    _require_worker_suffix_interface,
    _worker_skill_digest,
    _write_replay_staging_identity,
    replay_source_identity,
)
from dispatches_eval.util import EvaluationError


class ReplayProfileTests(unittest.TestCase):
    def test_missing_worker_suffix_interface_fails_before_replay(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "src").mkdir()
            (root / "src" / "cli.ts").write_text("--headless\n", encoding="utf-8")
            with self.assertRaisesRegex(
                EvaluationError, "worker-instruction-suffix-file"
            ):
                _require_worker_suffix_interface(root)

    def test_profile_uses_native_worker_skill_without_public_input_advertising(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "bundle.json").write_text(
                json.dumps(
                    {"schemaVersion": 1, "setup": {"commands": [], "environment": {}}}
                ),
                encoding="utf-8",
            )
            skill = root / "SKILL.md"
            skill.write_text("---\nname: dispatches\n---\n", encoding="utf-8")
            references = root / "references"
            references.mkdir()
            for name in ("protocol.md", "evaluation.md", "reviewer.md"):
                (references / name).write_text(name, encoding="utf-8")
            profiled = _copy_profiled_bundle(
                bundle=bundle,
                destination=root / "profiled",
                skill_path=skill,
                references=references,
                dispatch_ref="refs/dispatches/v1/session/test",
            )
            metadata = json.loads(
                (profiled / "bundle.json").read_text(encoding="utf-8")
            )
            visible = json.dumps(
                [
                    {
                        "destination": item["destination"],
                        "description": item["description"],
                    }
                    for item in metadata["setup"]["publicInputs"]
                ]
            ).lower()
            self.assertNotIn("handover", visible)
            self.assertNotIn("skill", visible)
            self.assertNotIn(
                "dispatches", json.dumps(metadata["setup"]["publicInputs"]).lower()
            )
            self.assertIn(
                ".agents/skills/dispatches",
                metadata["setup"]["commands"][0]["run"],
            )
            self.assertEqual(
                metadata["setup"]["environment"]["DISPATCH_REF"],
                "refs/dispatches/v1/session/test",
            )
            installed = _create_worker_skill(
                destination=root / "worker-skill",
                skill_path=skill,
                references=references,
            )
            digest, count = _worker_skill_digest(installed)
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
            self.assertEqual(count, 4)
            self.assertEqual((installed / "SKILL.md").read_text(), skill.read_text())

    def test_replay_source_identity_binds_reference_tree(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pr_replay = root / "pr-replay"
            bundle = root / "bundle"
            references = root / "references"
            for path in (pr_replay, bundle, references):
                path.mkdir()
            subprocess.run(["git", "init", "-q", str(pr_replay)], check=True)
            (bundle / "bundle.json").write_text("{}\n", encoding="utf-8")
            skill = root / "SKILL.md"
            skill.write_text("skill\n", encoding="utf-8")
            suffix = root / "suffix.md"
            suffix.write_text("suffix\n", encoding="utf-8")
            protocol = references / "protocol.md"
            protocol.write_text("first\n", encoding="utf-8")
            arguments = {
                "pr_replay_root": pr_replay,
                "bundle": bundle,
                "skill_path": skill,
                "references": references,
                "worker_instruction_suffix": suffix,
                "dispatch_ref": "refs/dispatches/v1/session/test",
                "profile": ReplayProfile("worker", "supervisor"),
                "worker_container_image": "image",
            }
            with patch("dispatches_eval.replay._image_identity", return_value="image-id"):
                first = replay_source_identity(**arguments)  # type: ignore[arg-type]
                protocol.write_text("second\n", encoding="utf-8")
                second = replay_source_identity(**arguments)  # type: ignore[arg-type]
            self.assertNotEqual(
                first["referencesTreeSha256"], second["referencesTreeSha256"]
            )

    def test_completed_replay_staging_is_bound_to_exact_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            final_output = root / "replay"
            staging = root / ".replay.tmp-123"
            profiled_bundle = staging / "profiled-bundle"
            profiled_bundle.mkdir(parents=True)
            (profiled_bundle / "bundle.json").write_text("{}\n", encoding="utf-8")
            worker_skill = staging / "worker-skill" / "dispatches"
            worker_skill.mkdir(parents=True)
            (worker_skill / "SKILL.md").write_text("skill\n", encoding="utf-8")
            source_identity = {"sourceBundleTreeSha256": "source"}
            _write_replay_staging_identity(
                output=staging,
                source_identity=source_identity,
                profiled_bundle=profiled_bundle,
                worker_skill=worker_skill,
            )

            self.assertEqual(
                _find_replay_staging(
                    final_output=final_output, source_identity=source_identity
                ),
                staging,
            )
            (profiled_bundle / "bundle.json").write_text(
                '{"changed": true}\n', encoding="utf-8"
            )
            with self.assertRaisesRegex(EvaluationError, "identity changed"):
                _find_replay_staging(
                    final_output=final_output, source_identity=source_identity
                )


if __name__ == "__main__":
    unittest.main()
