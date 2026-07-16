from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from .artifacts import export_replay_case, load_case
from .codex import CodexClient
from .corpus import capture_public_corpus, revalidate_public_corpus
from .experiment import evaluate_case, generate_pair, summarize_files
from .ledger import read_ledger
from .loop import run_optimization_loop
from .optimizer import propose_candidate
from .replay import ReplayProfile, run_replay_and_export
from .util import EvaluationError, write_json


ROOT = Path(__file__).resolve().parents[3]
DEFAULTS = ROOT / "evaluation"


def _path(value: str) -> Path:
    return Path(value).expanduser().resolve()


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="dispatches-eval")
    commands = result.add_subparsers(dest="command", required=True)

    doctor = commands.add_parser(
        "doctor", help="check local Git, Codex, Bun, and PR Replay prerequisites"
    )
    doctor.add_argument(
        "--pr-replay", type=_path, default=Path("../pr-replay").resolve()
    )

    capture_corpus = commands.add_parser(
        "capture-corpus", help="capture or resume tracked public GitHub recipes"
    )
    capture_corpus.add_argument("--recipes", type=_path, required=True)
    capture_corpus.add_argument("--pr-replay", type=_path, required=True)
    capture_corpus.add_argument("--output", type=_path, required=True)

    revalidate_corpus = commands.add_parser(
        "revalidate-corpus", help="independently validate every captured accepted patch"
    )
    revalidate_corpus.add_argument("--capture", type=_path, required=True)
    revalidate_corpus.add_argument("--pr-replay", type=_path, required=True)
    revalidate_corpus.add_argument("--prepared-root", type=_path, required=True)
    revalidate_corpus.add_argument("--output", type=_path, required=True)
    revalidate_corpus.add_argument(
        "--container-image", default="pr-replay-runtime:latest"
    )
    revalidate_corpus.add_argument("--concurrency", type=int, default=2)

    ledger = commands.add_parser("validate-ledger")
    ledger.add_argument("--repository", type=_path, required=True)
    ledger.add_argument("--ref", required=True)

    export = commands.add_parser("export", help="seal one retained successful replay")
    export.add_argument("--bundle", type=_path, required=True)
    export.add_argument("--run", type=_path, required=True)
    export.add_argument("--workspace", type=_path, required=True)
    export.add_argument("--ref", required=True)
    export.add_argument("--skill", type=_path, default=ROOT / "SKILL.md")
    export.add_argument("--output", type=_path, required=True)

    replay = commands.add_parser(
        "replay",
        help="run PR Replay with an isolated candidate skill and seal artifacts",
    )
    replay.add_argument("--pr-replay", type=_path, required=True)
    replay.add_argument("--bundle", type=_path, required=True)
    replay.add_argument("--output", type=_path, required=True)
    replay.add_argument("--prepared-root", type=_path, required=True)
    replay.add_argument("--skill", type=_path, default=ROOT / "SKILL.md")
    replay.add_argument("--references", type=_path, default=ROOT / "references")
    replay.add_argument(
        "--worker-instruction-suffix",
        type=_path,
        default=DEFAULTS / "prompts" / "replay-worker-suffix.md",
    )
    replay.add_argument("--ref", required=True)
    replay.add_argument("--worker-model", default="gpt-5.4-mini")
    replay.add_argument("--supervisor-model", default="gpt-5.6-sol")
    replay.add_argument("--worker-effort", default="xhigh")
    replay.add_argument("--supervisor-effort", default="xhigh")
    replay.add_argument("--max-turns", type=int, default=8)
    replay.add_argument("--trial", type=int, default=1)

    generate = commands.add_parser("generate")
    generate.add_argument("--case", type=_path, required=True)
    generate.add_argument(
        "--prompt", type=_path, default=DEFAULTS / "prompts" / "pr-description.md"
    )
    generate.add_argument(
        "--schema", type=_path, default=DEFAULTS / "schemas" / "description.schema.json"
    )
    generate.add_argument("--model", default="gpt-5.4-mini")
    generate.add_argument("--effort", default="high")
    generate.add_argument("--maximum-words", type=int, default=500)
    generate.add_argument("--output", type=_path, required=True)

    judge = commands.add_parser("judge")
    judge.add_argument("--case", type=_path, required=True)
    judge.add_argument("--generation", type=_path, required=True)
    judge.add_argument(
        "--prompt", type=_path, default=DEFAULTS / "prompts" / "judge.md"
    )
    judge.add_argument(
        "--schema", type=_path, default=DEFAULTS / "schemas" / "judgment.schema.json"
    )
    judge.add_argument("--model", default="gpt-5.6-sol")
    judge.add_argument("--effort", default="xhigh")
    judge.add_argument("--seed", required=True)
    judge.add_argument("--output", type=_path, required=True)

    summarize = commands.add_parser("summarize")
    summarize.add_argument("results", nargs="+", type=_path)
    summarize.add_argument("--minimum-cases", type=int, default=8)
    summarize.add_argument("--output", type=_path)

    propose = commands.add_parser("propose")
    propose.add_argument("--generator", type=_path, required=True)
    propose.add_argument("--skill", type=_path, required=True)
    propose.add_argument(
        "--training-result", action="append", type=_path, required=True
    )
    propose.add_argument(
        "--prompt", type=_path, default=DEFAULTS / "prompts" / "optimizer.md"
    )
    propose.add_argument(
        "--schema", type=_path, default=DEFAULTS / "schemas" / "candidate.schema.json"
    )
    propose.add_argument("--model", default="gpt-5.6-sol")
    propose.add_argument("--effort", default="xhigh")
    propose.add_argument("--output", type=_path, required=True)

    loop = commands.add_parser(
        "loop", help="run the identity-checked replay/generate/judge/optimize flywheel"
    )
    loop.add_argument("--config", type=_path, required=True)
    loop.add_argument("--output", type=_path, required=True)
    loop.add_argument("--iterations", type=int)
    return result


def _doctor(pr_replay: Path) -> dict[str, object]:
    tools = {}
    for name in ("git", "codex", "bun", "docker"):
        executable = shutil.which(name)
        tools[name] = {"available": executable is not None, "path": executable}
    local_bun = pr_replay / "node_modules" / ".bin" / "bun"
    if not tools["bun"]["available"] and local_bun.is_file():
        tools["bun"] = {
            "available": True,
            "path": str(local_bun),
            "source": "pr-replay-local",
        }
    client = CodexClient()
    try:
        inference_runtime: object = client.runtime_identity()
    except EvaluationError as error:
        inference_runtime = {"error": str(error)}
    return {
        "schemaVersion": 1,
        "tools": tools,
        "codexHomeHasAuth": (
            Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "auth.json"
        ).is_file(),
        "prReplay": str(pr_replay),
        "prReplayCliPresent": (pr_replay / "src" / "cli.ts").is_file(),
        "inferenceRuntime": inference_runtime,
    }


def main(argv: list[str] | None = None) -> None:
    args = parser().parse_args(argv)
    client = CodexClient()
    if args.command == "doctor":
        value = _doctor(args.pr_replay)
    elif args.command == "capture-corpus":
        value = capture_public_corpus(
            recipe_path=args.recipes,
            pr_replay_root=args.pr_replay,
            output=args.output,
        )
    elif args.command == "revalidate-corpus":
        value = revalidate_public_corpus(
            capture_manifest=args.capture,
            pr_replay_root=args.pr_replay,
            prepared_root=args.prepared_root,
            output=args.output,
            container_image=args.container_image,
            concurrency=args.concurrency,
        )
    elif args.command == "validate-ledger":
        events = read_ledger(args.repository, args.ref)
        value = {"valid": True, "events": len(events), "head": events[-1].oid}
    elif args.command == "export":
        case = export_replay_case(
            bundle_directory=args.bundle,
            run_directory=args.run,
            workspace=args.workspace,
            dispatch_ref=args.ref,
            output=args.output,
            skill_path=args.skill,
        )
        value = case.manifest
    elif args.command == "replay":
        case = run_replay_and_export(
            pr_replay_root=args.pr_replay,
            bundle=args.bundle,
            output=args.output,
            prepared_root=args.prepared_root,
            skill_path=args.skill,
            references=args.references,
            worker_instruction_suffix=args.worker_instruction_suffix,
            dispatch_ref=args.ref,
            profile=ReplayProfile(
                worker_model=args.worker_model,
                supervisor_model=args.supervisor_model,
                worker_effort=args.worker_effort,
                supervisor_effort=args.supervisor_effort,
                max_turns=args.max_turns,
                trial=args.trial,
            ),
        )
        value = case.manifest
    elif args.command == "generate":
        value = generate_pair(
            case=load_case(args.case),
            prompt_path=args.prompt,
            description_schema=args.schema,
            client=client,
            model=args.model,
            effort=args.effort,
            output=args.output,
            maximum_words=args.maximum_words,
        )
    elif args.command == "judge":
        value = evaluate_case(
            case=load_case(args.case),
            generation_directory=args.generation,
            judge_prompt=args.prompt,
            judgment_schema=args.schema,
            client=client,
            model=args.model,
            effort=args.effort,
            seed=args.seed,
            output=args.output,
        )
    elif args.command == "summarize":
        value = summarize_files(args.results, minimum_cases=args.minimum_cases)
        if args.output:
            write_json(args.output, value)
    elif args.command == "propose":
        value = propose_candidate(
            current_generator=args.generator,
            current_skill=args.skill,
            training_results=args.training_result,
            optimizer_prompt=args.prompt,
            candidate_schema=args.schema,
            client=client,
            model=args.model,
            effort=args.effort,
            output=args.output,
        )
    elif args.command == "loop":
        value = run_optimization_loop(
            config_path=args.config,
            output=args.output,
            client=client,
            iterations_override=args.iterations,
        )
    else:
        raise AssertionError(args.command)
    print(json.dumps(value, indent=2, ensure_ascii=False))


def entrypoint() -> None:
    try:
        main()
    except EvaluationError as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(2) from error


if __name__ == "__main__":
    entrypoint()
