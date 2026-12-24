"""Run the GitHub Actions checks on fresh Compose volumes, locally or on a runner."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import UUID, uuid4

from database_backup import ROOT


def main():
    project = "snaptriage-ci-" + uuid4().hex
    image = "snaptriage-ci:" + project.removeprefix("snaptriage-ci-")
    with tempfile.TemporaryDirectory() as tmp:
        empty_env = Path(tmp) / "empty.env"
        empty_env.touch()
        env = dict(
            os.environ,
            COMPOSE_PROJECT_NAME=project,
            COMPOSE_FILE=str(ROOT / "compose.yaml"),
            COMPOSE_ENV_FILES=str(empty_env),
            SNAPTRIAGE_PORT="0",
            SNAPTRIAGE_IMAGE=image,
            SNAPTRIAGE_VISION="offline",
            SNAPTRIAGE_TRIAGE="offline",
            GEMINI_API_KEY="",
            SNAPTRIAGE_GITHUB_TOKEN="",
            SNAPTRIAGE_GITHUB_MODE="connector",
            SNAPTRIAGE_GITHUB_REPO="snaptriage-ci/fixture",
            SNAPTRIAGE_PRICES_JSON="",
        )

        def run(*args, **kwargs):
            return subprocess.run(args, cwd=ROOT, env=env, check=True, **kwargs)

        compose = ["docker", "compose"]
        maintenance = [sys.executable, "scripts/database_backup.py"]
        archive = str(Path(tmp) / "ci.dump")
        try:
            print("Starting fresh PostgreSQL, Redis, API and worker", flush=True)
            run(*compose, "up", "--build", "-d", "--wait", "--wait-timeout", "180")
            run(*compose, "exec", "-T", "api", "python", "-c",
                "from snaptriage import db\n"
                "with db.connection() as cur:\n"
                " cur.execute(\"SELECT rolsuper,has_table_privilege('operators','INSERT'),"
                " has_table_privilege('ticket_actions','DELETE'),has_schema_privilege('public','CREATE')"
                " FROM pg_roles WHERE rolname=current_user\")\n"
                " assert not any(cur.fetchone().values())")
            run("pwsh", "-NoProfile", "-File", "scripts/test-compose.ps1")
            print("Testing HTTP submission, Issue approval and recovery", flush=True)
            sample = run(
                *compose,
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "-v",
                f"{ROOT}/fixtures:/check/fixtures:ro",
                "-v",
                f"{ROOT}/scripts:/check/scripts:ro",
                "init",
                "python",
                "/check/scripts/ci_ticket.py",
                stdout=subprocess.PIPE,
                text=True,
            )
            ticket = str(UUID(sample.stdout.strip()))
            run(*maintenance, "backup", archive)
            run(*maintenance, "restore", archive, "restored_ci")
            verified = run(
                *maintenance,
                "verify",
                "restored_ci",
                ticket,
                "--require-issue",
                stdout=subprocess.PIPE,
                text=True,
            )
            if json.loads(verified.stdout)["image_bytes"] <= 0:
                raise RuntimeError(
                    "The recovered fixture is missing its uploaded image."
                )
            print(verified.stdout.strip(), flush=True)
        finally:
            # Only resources named for this invocation are removed.
            run(*compose, "down", "--volumes", "--remove-orphans")
            exists = subprocess.run(
                ["docker", "image", "inspect", image],
                check=False,
                cwd=ROOT,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if exists.returncode == 0:
                run("docker", "image", "rm", image)
    print("CI passed", flush=True)


if __name__ == "__main__":
    main()
