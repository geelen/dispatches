from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Any, Protocol

from .artifacts import SealedCase
from .codex import Completion
from .prompting import (
    DIMENSIONS,
    description_words,
    render_judge_prompt,
    validate_judgment,
)


class StructuredClient(Protocol):
    def complete(
        self, prompt: str, schema: Path, *, model: str, effort: str
    ) -> Completion: ...


@dataclass(frozen=True)
class PairJudgment:
    preferred: str
    order_consistent: bool
    passes: tuple[dict[str, Any], dict[str, Any]]
    consistency_checks: dict[str, bool]


def blinded_order(case_id: str, seed: str) -> tuple[str, str]:
    value = hashlib.sha256(f"{seed}\0{case_id}".encode()).digest()[0]
    return ("baseline", "handover") if value & 1 else ("handover", "baseline")


def _mapped_winner(judgment: dict[str, Any], order: tuple[str, str]) -> str:
    winner = judgment["winner"]
    if winner == "tie":
        return "tie"
    return order[0] if winner == "A" else order[1]


def judge_pair(
    *,
    case: SealedCase,
    baseline: dict[str, str],
    handover: dict[str, str],
    template: str,
    schema: Path,
    client: StructuredClient,
    model: str,
    effort: str,
    seed: str,
) -> PairJudgment:
    descriptions = {"baseline": baseline, "handover": handover}
    first_order = blinded_order(case.case_id, seed)
    orders = (first_order, tuple(reversed(first_order)))
    passes: list[dict[str, Any]] = []
    mapped: list[str] = []
    for order in orders:
        prompt = render_judge_prompt(
            case,
            template,
            candidate_a=descriptions[order[0]],
            candidate_b=descriptions[order[1]],
        )
        completion = client.complete(prompt, schema, model=model, effort=effort)
        judgment = validate_judgment(completion.value)
        record = {
            "order": list(order),
            "judgment": judgment,
            "model": completion.model,
            "effort": completion.effort,
            "promptSha256": completion.prompt_sha256,
            "codexVersion": completion.codex_version,
            "runtimeIdentity": completion.runtime_identity,
            "codexSourceIdentity": completion.source_identity,
        }
        passes.append(record)
        mapped.append(_mapped_winner(judgment, order))
    score_stable = True
    unsupported_stable = True
    for condition in ("baseline", "handover"):
        condition_scores = [_score_for(item, condition) for item in passes]
        for dimension in ("factualSupport", "validationAccuracy"):
            score_stable &= (
                abs(condition_scores[0][dimension] - condition_scores[1][dimension])
                <= 1
            )
        unsupported_presence: list[bool] = []
        for item in passes:
            label = "A" if item["order"][0] == condition else "B"
            unsupported = item["judgment"].get("unsupportedClaims", {}).get(label, [])
            unsupported_presence.append(bool(unsupported))
        unsupported_stable &= unsupported_presence[0] == unsupported_presence[1]
    checks = {
        "winnerStable": mapped[0] == mapped[1],
        "factualScoresStable": score_stable,
        "unsupportedClaimSignalStable": unsupported_stable,
    }
    consistent = all(checks.values())
    return PairJudgment(
        mapped[0] if consistent else "tie",
        consistent,
        (passes[0], passes[1]),
        checks,
    )


def _score_for(record: dict[str, Any], condition: str) -> dict[str, int]:
    order = record["order"]
    label = "A" if order[0] == condition else "B"
    return record["judgment"]["scores"][label]


def summarize_results(
    records: list[dict[str, Any]], *, minimum_cases: int = 8
) -> dict[str, Any]:
    eligible = [
        record
        for record in records
        if record.get("integrityPassed") and record.get("orderConsistent")
    ]
    wins = sum(record.get("preferred") == "handover" for record in eligible)
    losses = sum(record.get("preferred") == "baseline" for record in eligible)
    ties = len(eligible) - wins - losses
    correctness_delta: list[float] = []
    factual_non_regressions: list[bool] = []
    validation_non_regressions: list[bool] = []
    unsupported_treatment_claims = 0
    total_delta: list[float] = []
    baseline_totals: list[float] = []
    handover_totals: list[float] = []
    beats_human = 0
    human_comparable = 0
    for record in eligible:
        passes = record["passes"]
        baseline_passes = [_score_for(item, "baseline") for item in passes]
        handover_passes = [_score_for(item, "handover") for item in passes]
        human_passes = [item["judgment"]["scores"]["human"] for item in passes]
        baseline = {
            dimension: mean(item[dimension] for item in baseline_passes)
            for dimension in DIMENSIONS
        }
        handover = {
            dimension: mean(item[dimension] for item in handover_passes)
            for dimension in DIMENSIONS
        }
        human = {
            dimension: mean(item[dimension] for item in human_passes)
            for dimension in DIMENSIONS
        }
        factual_delta = handover["factualSupport"] - baseline["factualSupport"]
        correctness_delta.append(factual_delta)
        factual_non_regressions.append(factual_delta >= 0)
        validation_non_regressions.append(
            handover["validationAccuracy"] >= baseline["validationAccuracy"]
        )
        for item in passes:
            label = "A" if item["order"][0] == "handover" else "B"
            unsupported_treatment_claims += len(
                item["judgment"].get("unsupportedClaims", {}).get(label, [])
            )
        baseline_total = sum(baseline[dimension] for dimension in DIMENSIONS)
        handover_total = sum(handover[dimension] for dimension in DIMENSIONS)
        human_total = sum(human[dimension] for dimension in DIMENSIONS)
        total_delta.append(handover_total - baseline_total)
        baseline_totals.append(baseline_total)
        handover_totals.append(handover_total)
        if record.get("humanComparable") is True:
            human_comparable += 1
            beats_human += handover_total > human_total
    integrity_failures = len(records) - len(
        [record for record in records if record.get("integrityPassed")]
    )
    promotion_checks = {
        "enoughCases": len(eligible) >= minimum_cases,
        "winsHeadToHead": wins > losses,
        "noFactualRegression": bool(factual_non_regressions)
        and all(factual_non_regressions),
        "noValidationRegression": bool(validation_non_regressions)
        and all(validation_non_regressions),
        "noUnsupportedTreatmentClaims": unsupported_treatment_claims == 0,
        "positiveMeanScoreDelta": bool(total_delta) and mean(total_delta) > 0,
        "noIntegrityFailures": integrity_failures == 0,
    }
    return {
        "schemaVersion": 1,
        "cases": len(records),
        "eligibleCases": len(eligible),
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "integrityFailures": integrity_failures,
        "meanFactualSupportDelta": mean(correctness_delta)
        if correctness_delta
        else None,
        "meanTotalScoreDelta": mean(total_delta) if total_delta else None,
        "meanBaselineTotalScore": mean(baseline_totals) if baseline_totals else None,
        "meanHandoverTotalScore": mean(handover_totals) if handover_totals else None,
        "unsupportedTreatmentClaims": unsupported_treatment_claims,
        "handoverBeatsHuman": beats_human,
        "humanComparableCases": human_comparable,
        "humanComparison": "informational; scored only when the replay patch exactly matches the accepted patch",
        "promotionChecks": promotion_checks,
        "promote": all(promotion_checks.values()),
    }


def generation_integrity(
    *,
    case: SealedCase,
    baseline_common_hash: str,
    handover_common_hash: str,
    baseline: dict[str, str],
    handover: dict[str, str],
    maximum_words: int,
) -> dict[str, Any]:
    manifest_hash = case.manifest.get("commonInputSha256")
    checks = {
        "commonContextIdentical": baseline_common_hash == handover_common_hash,
        "caseInputsSealed": isinstance(manifest_hash, str) and len(manifest_hash) == 64,
        "baselineWithinWordBudget": description_words(baseline) <= maximum_words,
        "handoverWithinWordBudget": description_words(handover) <= maximum_words,
        "replayValidated": case.manifest.get("replay", {}).get("validationPassed")
        is True,
        "ledgerValidated": case.manifest.get("handover", {}).get("eventCount", 0) > 0,
        "oracleArtifactsExcluded": case.manifest.get("integrity", {}).get(
            "oracleArtifactsInGeneratorInputs"
        )
        is False,
        "referenceNotLeakedIntoTask": case.manifest.get("integrity", {}).get(
            "referenceTaskLeakageRisk"
        )
        is False,
    }
    return {"checks": checks, "passed": all(checks.values())}
