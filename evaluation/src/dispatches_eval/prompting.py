from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .artifacts import SealedCase
from .util import EvaluationError, read_json, sha256_text


DIMENSIONS = (
    "factualSupport",
    "intentCoverage",
    "conceptualGrouping",
    "reviewerUtility",
    "validationAccuracy",
    "riskDisclosure",
    "humanStyle",
    "concision",
)

_TEMPLATE_MARKER = re.compile(r"\{\{[A-Z][A-Z0-9_]*\}\}")


def _validate_template_markers(
    template: str, expected: tuple[str, ...], label: str
) -> None:
    """Validate trusted template syntax before inserting untrusted evidence."""
    found = _TEMPLATE_MARKER.findall(template)
    if sorted(found) != sorted(expected):
        raise EvaluationError(
            f"{label} prompt has missing, duplicate, or unknown markers"
        )


def _data_block(label: str, value: str) -> str:
    return f'<input kind="{label}" trust="untrusted-data">\n{encode_untrusted(value)}\n</input>'


def encode_untrusted(value: Any) -> str:
    """Keep untrusted text from terminating prompt delimiters."""
    encoded = json.dumps(value, ensure_ascii=False)
    return (
        encoded.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    )


def render_generator_prompt(
    case: SealedCase, template: str, *, with_handover: bool
) -> tuple[str, str]:
    _validate_template_markers(
        template,
        ("{{COMMON_INPUTS}}", "{{OPTIONAL_PROVENANCE}}"),
        "Generator",
    )
    common = "\n\n".join(
        (
            _data_block("initial-task", case.text("task")),
            _data_block("final-patch", case.text("patch")),
            _data_block("validation", case.text("validation")),
        )
    )
    provenance = case.text("handoverEvents") if with_handover else "(unavailable)"
    optional = _data_block("additional-provenance", provenance)
    prompt = template.replace("{{COMMON_INPUTS}}", common).replace(
        "{{OPTIONAL_PROVENANCE}}", optional
    )
    return prompt, sha256_text(common)


def render_judge_prompt(
    case: SealedCase,
    template: str,
    *,
    candidate_a: dict[str, str],
    candidate_b: dict[str, str],
) -> str:
    reference = read_json(case.artifact("reference"))
    values = {
        "{{TASK}}": encode_untrusted(case.text("task")),
        "{{PATCH}}": encode_untrusted(case.text("patch")),
        "{{VALIDATION}}": encode_untrusted(case.text("validation")),
        "{{PROVENANCE}}": encode_untrusted(case.text("handoverEvents")),
        "{{REFERENCE}}": encode_untrusted(reference),
        "{{HUMAN_COMPARABLE}}": (
            "true"
            if case.manifest.get("integrity", {}).get(
                "referencePatchEquivalentToReplay"
            )
            is True
            else "false"
        ),
        "{{CANDIDATE_A}}": encode_untrusted(candidate_a),
        "{{CANDIDATE_B}}": encode_untrusted(candidate_b),
    }
    _validate_template_markers(template, tuple(values), "Judge")
    prompt = template
    for marker, value in values.items():
        prompt = prompt.replace(marker, value)
    return prompt


def load_description(path: Path) -> dict[str, str]:
    value = read_json(path)
    if not isinstance(value, dict):
        raise EvaluationError(f"Description at {path} is not an object")
    title = value.get("title")
    body = value.get("body")
    if (
        not isinstance(title, str)
        or not title.strip()
        or not isinstance(body, str)
        or not body.strip()
    ):
        raise EvaluationError(
            f"Description at {path} must have non-empty title and body"
        )
    return {"title": title.strip(), "body": body.strip()}


def description_words(description: dict[str, str]) -> int:
    return len((description["title"] + " " + description["body"]).split())


def validate_judgment(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or value.get("winner") not in {"A", "B", "tie"}:
        raise EvaluationError("Judge output has an invalid winner")
    scores = value.get("scores")
    if not isinstance(scores, dict):
        raise EvaluationError("Judge output has no scores")
    for candidate in ("A", "B", "human"):
        candidate_scores = scores.get(candidate)
        if not isinstance(candidate_scores, dict):
            raise EvaluationError(f"Judge output has no {candidate} scores")
        for dimension in DIMENSIONS:
            score = candidate_scores.get(dimension)
            if not isinstance(score, int) or not 0 <= score <= 4:
                raise EvaluationError(
                    f"Judge score {candidate}.{dimension} must be an integer from 0 to 4"
                )
    return value
