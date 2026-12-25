"""Things that live in two files and must agree. None of the tools would notice."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ALERTS = yaml.safe_load((ROOT / "monitoring/alerts.yaml").read_text(encoding="utf-8"))
QUERIES = {path.stem: path.read_text(encoding="utf-8") for path in (ROOT / "monitoring/queries").glob("*.kql")}
PIPELINES = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (ROOT / "adf/pipeline").glob("*.json")}


def test_every_alert_has_a_query():
    assert ALERTS.keys() == QUERIES.keys()


def test_queries_name_things_that_exist():
    activities = {a["name"] for p in PIPELINES.values() for a in p["properties"]["activities"]}
    procedures = (ROOT / "control/02_procedures.sql").read_text(encoding="utf-8")
    raised = procedures + json.dumps(PIPELINES)
    for query in QUERIES.values():
        assert set(re.findall(r'PipelineName == "(\w+)"', query)) <= PIPELINES.keys()
        assert set(re.findall(r'ActivityName == "(\w+)"', query)) <= activities
        for code in re.findall(r'ErrorMessage has "(\w+)"', query):
            assert f"{code}: " in raised


def test_the_job_is_triggered_where_data_factory_writes_the_manifest():
    dataset = json.loads((ROOT / "adf/dataset/ds_manifest_json.json").read_text(encoding="utf-8"))
    folder = dataset["properties"]["typeProperties"]["location"]["folderPath"]
    job = yaml.safe_load((ROOT / "databricks/resources/lakehouse_job.yml").read_text(encoding="utf-8"))
    trigger = job["resources"]["jobs"]["lakehouse"]["trigger"]["file_arrival"]["url"]

    assert trigger == "${var.landing_url}" + folder + "/"
    assert not folder.startswith("_")  # Spark treats such names as hidden.


def test_the_terraform_version_is_the_same_everywhere():
    pipeline = (ROOT / "pipelines/templates/tools.yml").read_text(encoding="utf-8")
    version = re.search(r"terraformVersion: (\d+\.\d+)\.\d+", pipeline)[1]
    for path in (ROOT / "infra").glob("*/versions.tf"):
        assert f'required_version = "~> {version}"' in path.read_text(encoding="utf-8")


def test_github_checks_with_the_same_tools_as_azure_devops():
    azure = "".join(path.read_text(encoding="utf-8") for path in (ROOT / "pipelines/templates").glob("*.yml"))
    github = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    for azure_name, github_name in [
        (r"terraformVersion: ", r"terraform_version: "),
        (r"tflint/releases/download/v", r"tflint_version: v"),
        (r"checkov==", r"checkov@"),
        (r"uv==", r"{ version: "),
    ]:
        assert set(re.findall(azure_name + r"([\d.]+\d)", azure)) == set(
            re.findall(github_name + r"([\d.]+\d)", github)
        )


def test_every_linked_file_exists():
    for page in [ROOT / "README.md", *(ROOT / "docs").rglob("*.md")]:
        for link in re.findall(r"\]\((?!https?://|#)([^)#]+)", page.read_text(encoding="utf-8")):
            assert (page.parent / link).exists(), f"{page.name} links to {link}"


@pytest.mark.skipif(not (shutil.which("bash") and shutil.which("jq")), reason="needs bash and jq")
@pytest.mark.parametrize(("schedules", "state"), [("true", "Started"), ("false", "Stopped")])
def test_the_data_factory_template_gets_real_values(tmp_path, schedules, state):
    names = ["factoryName", "ls_lake_properties_typeProperties_url", "ls_key_vault_properties_typeProperties_baseUrl"]
    for database in ("control", "source"):
        names += [f"ls_{database}_sql_properties_typeProperties_{field}" for field in ("server", "database")]
    names += ["cr_adf_identity_properties_typeProperties_resourceId"]
    parameters = {"parameters": {name: {"value": "placeholder"} for name in names}}
    template = {"resources": [{"type": "Microsoft.DataFactory/factories/triggers", "properties": {}}]}
    template["resources"][0]["properties"]["runtimeState"] = "Started"
    outputs = {
        "data_factory": {"name": "adf-x", "identity_id": "/id"},
        "sql_server": "sql-x",
        "sql_database": "db-x",
        "key_vault_uri": "https://kv-x/",
        "storage_account": "stx",
    }
    (tmp_path / "ARMTemplateParametersForFactory.json").write_text(json.dumps(parameters))
    (tmp_path / "ARMTemplateForFactory.json").write_text(json.dumps(template))
    (tmp_path / "outputs.json").write_text(json.dumps(outputs))

    script = ROOT / "pipelines/scripts/adf-parameters.sh"
    # The full path, because Windows would otherwise find the bash of WSL first.
    subprocess.run([shutil.which("bash"), script.as_posix(), "outputs.json", ".", schedules], cwd=tmp_path, check=True)

    values = json.loads((tmp_path / "parameters.json").read_text())["parameters"]
    assert "placeholder" not in {v["value"] for v in values.values()}
    assert values["ls_lake_properties_typeProperties_url"]["value"] == "https://stx.dfs.core.windows.net"
    assert values["ls_source_sql_properties_typeProperties_database"]["value"] == "db-x"
    deployed = json.loads((tmp_path / "ARMTemplateForFactory.json").read_text())
    assert deployed["resources"][0]["properties"]["runtimeState"] == state
