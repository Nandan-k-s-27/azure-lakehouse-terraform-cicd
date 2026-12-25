"""pipelines/scripts/terraform.sh with a stand-in for Terraform. It decides what may be applied without a review."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "pipelines/scripts/terraform.sh"

pytestmark = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("jq")), reason="needs bash and jq")

# Logs each call. A plan writes its file, and the platform outputs come from a file the test controls.
FAKE = """#!/usr/bin/env bash
stack=$(basename "${1#-chdir=}"); shift
[[ $1 == output || $1 == init ]] || echo "$stack $1" >>"$WORK/calls"
for arg in "$@"; do [[ $arg != -out=* ]] || echo plan >"${arg#-out=}"; done
if [[ $1 == output && -f $WORK/broken ]]; then echo 'no access' >&2; exit 1; fi
if [[ $1 == output && $stack == platform ]]; then cat "$WORK/platform.json"; fi
if [[ $1 == output && $stack == workspace ]]; then echo '{"catalog": {"value": "lakehouse_dev"}}'; fi
if [[ $1 == apply && $stack == platform && -f $WORK/next.json ]]; then cp "$WORK/next.json" "$WORK/platform.json"; fi
"""
READY = {"databricks_host": {"value": "https://adb-1"}, "storage_account": {"value": "st1"}}


@pytest.fixture
def run(tmp_path):
    (tmp_path / "terraform").write_text(FAKE, newline="\n")
    (tmp_path / "terraform").chmod(0o755)

    def call(action, environment="dev"):
        (tmp_path / "calls").write_text("")
        env = os.environ | {
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "WORK": tmp_path.as_posix(),
            "STATE_ACCOUNT": "ststate",
        }
        command = [shutil.which("bash"), SCRIPT.as_posix(), action, environment, (tmp_path / "plans").as_posix()]
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        return result, (tmp_path / "calls").read_text().split("\n")[:-1]

    return call


def outputs(tmp_path, name, value):
    (tmp_path / name).write_text(json.dumps(value))


def test_first_run_plans_the_workspace_after_it_exists(run, tmp_path):
    outputs(tmp_path, "platform.json", {})
    outputs(tmp_path, "next.json", READY)

    assert run("plan")[1] == ["platform plan"]
    result, calls = run("apply")

    assert result.returncode == 0, result.stderr
    assert calls == ["platform apply", "workspace plan", "workspace apply"]
    written = json.loads((tmp_path / "plans/outputs.json").read_text())
    assert written == {"databricks_host": "https://adb-1", "storage_account": "st1", "catalog": "lakehouse_dev"}


def test_later_runs_apply_only_what_was_reviewed(run, tmp_path):
    outputs(tmp_path, "platform.json", READY)

    assert run("plan")[1] == ["platform plan", "workspace plan"]
    result, calls = run("apply")

    assert result.returncode == 0, result.stderr
    assert calls == ["platform apply", "workspace apply"]


def test_a_workspace_plan_made_from_old_outputs_is_refused(run, tmp_path):
    outputs(tmp_path, "platform.json", READY)
    run("plan")
    outputs(tmp_path, "next.json", READY | {"storage_account": {"value": "st2"}})

    result, calls = run("apply")

    assert result.returncode == 1
    assert "Run the pipeline again" in result.stderr
    assert calls == ["platform apply"]


def test_destroy_takes_the_workspace_first(run, tmp_path):
    outputs(tmp_path, "platform.json", READY)

    assert run("destroy")[1] == ["workspace destroy", "platform destroy"]


def test_destroy_stops_when_the_outputs_cannot_be_read(run, tmp_path):
    """Otherwise it would remove the platform and leave the workspace state pointing at nothing."""
    (tmp_path / "broken").touch()

    result, calls = run("destroy")

    assert result.returncode != 0
    assert calls == []


def test_a_plan_left_by_an_earlier_run_is_not_applied(run, tmp_path):
    outputs(tmp_path, "platform.json", {})
    outputs(tmp_path, "next.json", READY)
    (tmp_path / "plans").mkdir()
    (tmp_path / "plans/workspace.tfplan").write_text("old")

    run("plan")

    assert run("apply")[1] == ["platform apply", "workspace plan", "workspace apply"]


@pytest.mark.parametrize(("action", "environment"), [("plan", "staging"), ("remove", "dev"), ("destroy", "")])
def test_a_typing_error_does_nothing(run, action, environment):
    result, calls = run(action, environment)

    assert result.returncode == 2
    assert calls == []
