from __future__ import annotations

import json
import os
import signal
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .util import EvaluationError, sha256_text, sha256_tree


@dataclass(frozen=True)
class Completion:
    value: dict[str, Any]
    model: str
    effort: str
    prompt_sha256: str
    codex_version: str
    runtime_identity: str = ""
    source_identity: str = ""


class CodexClient:
    """Structured inference in a container that can see only authorized inputs."""

    def __init__(
        self,
        executable: str = "codex",
        timeout_seconds: int = 1800,
        container_image: str | None = None,
    ):
        self.executable = executable
        self.timeout_seconds = timeout_seconds
        self.container_image = container_image or os.environ.get(
            "HANDOVER_EVAL_IMAGE", "pr-replay-runtime:latest"
        )
        self._source_identity: str | None = None

    def _vendor_path(self) -> Path:
        executable = shutil.which(self.executable) or self.executable
        launcher = Path(executable).resolve()
        package_root = launcher.parent.parent
        vendor = (
            package_root
            / "node_modules"
            / "@openai"
            / "codex-linux-x64"
            / "vendor"
            / "x86_64-unknown-linux-musl"
        )
        if not (vendor / "bin" / "codex").is_file():
            raise EvaluationError(
                f"Cannot locate the Codex native vendor directory from {launcher}"
            )
        return vendor

    def _auth_path(self) -> Path:
        codex_home = Path(
            os.environ.get("CODEX_HOME", Path.home() / ".codex")
        ).expanduser()
        auth = (codex_home / "auth.json").resolve()
        if not auth.is_file():
            raise EvaluationError(f"Codex authentication is unavailable at {auth}")
        return auth

    def runtime_identity(self) -> str:
        result = subprocess.run(
            ["docker", "image", "inspect", self.container_image, "--format", "{{.Id}}"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=15,
        )
        if result.returncode != 0:
            raise EvaluationError(
                result.stderr.strip() or f"Cannot inspect {self.container_image}"
            )
        return f"{self.container_image}@{result.stdout.strip()}"

    def version(self) -> str:
        result = subprocess.run(
            [self.executable, "--version"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=15,
        )
        if result.returncode != 0:
            raise EvaluationError(
                result.stderr.strip() or f"Cannot execute {self.executable}"
            )
        return result.stdout.strip()

    def source_identity(self) -> str:
        """Bind the host-mounted native Codex distribution and its version."""
        if self._source_identity is None:
            self._source_identity = (
                f"{self.version()}@sha256:{sha256_tree(self._vendor_path())}"
            )
        return self._source_identity

    def complete(
        self, prompt: str, schema: Path, *, model: str, effort: str
    ) -> Completion:
        if effort not in {"low", "medium", "high", "xhigh"}:
            raise EvaluationError(f"Unsupported reasoning effort: {effort}")
        with tempfile.TemporaryDirectory(
            prefix="dispatches-eval-inference-"
        ) as directory:
            root = Path(directory)
            workspace = root / "workspace"
            codex_home = root / "codex-home"
            workspace.mkdir(mode=0o700)
            codex_home.mkdir(mode=0o700)
            isolated_auth = codex_home / "auth.json"
            auth_bytes = self._auth_path().read_bytes()
            try:
                auth_value = json.loads(auth_bytes)
                secret_values = [
                    value.encode()
                    for key, value in {
                        "api": auth_value.get("OPENAI_API_KEY"),
                        **(auth_value.get("tokens") or {}),
                    }.items()
                    if key in {"api", "access_token", "refresh_token", "id_token"}
                    and isinstance(value, str)
                    and len(value) >= 16
                ]
            except (json.JSONDecodeError, AttributeError) as error:
                raise EvaluationError(
                    "Codex auth.json is not a supported JSON object"
                ) from error
            isolated_auth.write_bytes(auth_bytes)
            isolated_auth.chmod(0o600)
            isolated_schema = workspace / "schema.json"
            shutil.copyfile(schema.resolve(), isolated_schema)
            container_output = "/inference/result.json"
            command = [
                "docker",
                "run",
                "--rm",
                "--interactive",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "--mount",
                f"type=bind,src={workspace},dst=/inference",
                "--mount",
                f"type=bind,src={codex_home},dst=/codex-home",
                "--mount",
                f"type=bind,src={self._vendor_path()},dst=/opt/codex,readonly",
                "--env",
                "CODEX_HOME=/codex-home",
                "--env",
                "HOME=/codex-home",
                "--workdir",
                "/inference",
                self.container_image,
                "/opt/codex/bin/codex",
                "exec",
                "--ephemeral",
                "--ignore-user-config",
                "--ignore-rules",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "--cd",
                "/inference",
                "--model",
                model,
                "--config",
                f'model_reasoning_effort="{effort}"',
                "--config",
                'web_search="disabled"',
                "--output-schema",
                "/inference/schema.json",
                "--output-last-message",
                container_output,
                "-",
            ]
            process = subprocess.Popen(
                command,
                text=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            stdout_lines: list[str] = []
            stderr_lines: list[str] = []
            auth_removed_before_model = threading.Event()

            def drain(
                stream: Any, destination: list[str], *, remove_auth: bool = False
            ) -> None:
                for line in stream:
                    destination.append(line)
                    # Codex prints this marker after session/auth initialization
                    # and before it sends the first model request.
                    if remove_auth and line.strip() == "user":
                        isolated_auth.unlink(missing_ok=True)
                        codex_home.chmod(0o500)
                        auth_removed_before_model.set()

            stdout_reader = threading.Thread(
                target=drain,
                args=(process.stdout, stdout_lines),
                name="handover-codex-stdout",
                daemon=True,
            )
            stderr_reader = threading.Thread(
                target=drain,
                args=(process.stderr, stderr_lines),
                kwargs={"remove_auth": True},
                name="handover-codex-stderr",
                daemon=True,
            )
            stdout_reader.start()
            stderr_reader.start()
            assert process.stdin is not None
            process.stdin.write(prompt)
            process.stdin.close()
            try:
                return_code = process.wait(timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired as error:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                raise EvaluationError(
                    f"Codex inference timed out after {self.timeout_seconds} seconds"
                ) from error
            finally:
                isolated_auth.unlink(missing_ok=True)
                codex_home.chmod(0o700)
            stdout_reader.join(timeout=5)
            stderr_reader.join(timeout=5)
            if stdout_reader.is_alive() or stderr_reader.is_alive():
                raise EvaluationError("Codex inference output readers did not stop")
            if not auth_removed_before_model.is_set():
                raise EvaluationError(
                    "Codex auth-removal marker was not observed; refusing inference output"
                )
            stdout_text = "".join(stdout_lines)
            stderr_text = "".join(stderr_lines)
            for candidate in codex_home.rglob("*"):
                if candidate.is_file() and candidate.stat().st_size <= 32 * 1024 * 1024:
                    content = candidate.read_bytes()
                    if auth_bytes in content or any(
                        secret in content for secret in secret_values
                    ):
                        raise EvaluationError(
                            f"Codex copied authentication into temporary state: {candidate.name}"
                        )
            output = workspace / "result.json"
            if return_code != 0 or not output.is_file():
                detail = stderr_text.strip() or stdout_text[-2000:].strip()
                raise EvaluationError(
                    f"Codex inference failed ({return_code}): {detail}"
                )
            try:
                value = json.loads(output.read_text(encoding="utf-8"))
            except json.JSONDecodeError as error:
                raise EvaluationError(
                    f"Codex returned invalid structured output: {error}"
                ) from error
            if not isinstance(value, dict):
                raise EvaluationError("Codex structured output is not an object")
            return Completion(
                value,
                model,
                effort,
                sha256_text(prompt),
                self.version(),
                self.runtime_identity(),
                self.source_identity(),
            )
