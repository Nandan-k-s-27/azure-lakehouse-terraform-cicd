"""Talks to a deployed platform. Every login is a short-lived token from the pipeline or from `az login`."""

import json
import os
import sys
import time
from pathlib import Path

import pytest
import requests
from azure.identity import AzureCliCredential
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementState

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "control"))
import deploy  # noqa: E402

ARM = "https://management.azure.com"


class QueryFailed(Exception):
    pass


class Warehouse:
    def __init__(self, client: WorkspaceClient, warehouse_id: str, catalog: str):
        self.client, self.warehouse_id, self.catalog = client, warehouse_id, catalog

    def query(self, statement: str) -> list[list[str]]:
        """Run one statement and return its rows. The API returns every value as text."""
        response = self.client.statement_execution.execute_statement(
            statement, self.warehouse_id, catalog=self.catalog, wait_timeout="50s"
        )
        while response.status.state in (StatementState.PENDING, StatementState.RUNNING):
            time.sleep(5)
            response = self.client.statement_execution.get_statement(response.statement_id)
        if response.status.state is not StatementState.SUCCEEDED:
            raise QueryFailed(response.status.error.message if response.status.error else response.status.state)
        return response.result.data_array or []


class DataFactory:
    def __init__(self, factory_id: str):
        self.url = f"{ARM}{factory_id}"
        self.credential = AzureCliCredential()

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        token = self.credential.get_token(f"{ARM}/.default").token
        response = requests.request(
            method,
            f"{self.url}/{path}?api-version=2018-06-01",
            json=body,
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        )
        response.raise_for_status()
        return response.json()

    def run(self, pipeline: str, **parameters) -> dict:
        run_id = self._call("POST", f"pipelines/{pipeline}/createRun", parameters)["runId"]
        while True:
            run = self._call("GET", f"pipelineruns/{run_id}")
            if run["status"] not in ("Queued", "InProgress", "Canceling"):
                return run
            time.sleep(15)


@pytest.fixture(scope="session")
def outputs() -> dict:
    """What Terraform and the bundle reported about this environment."""
    files = [os.environ["SMOKE_OUTPUTS"], os.environ["SMOKE_BUNDLE"]]
    return {k: v for file in files for k, v in json.loads(Path(file).read_text(encoding="utf-8")).items()}


@pytest.fixture(scope="session")
def source(outputs):
    connection = deploy.connect(outputs["sql_server"], outputs["sql_database"])
    yield connection
    connection.close()


@pytest.fixture(scope="session")
def factory(outputs):
    return DataFactory(outputs["data_factory"]["id"])


@pytest.fixture(scope="session")
def databricks(outputs):
    """The deploy identity, which is a member of lakehouse-engineers."""
    return WorkspaceClient(host=outputs["databricks_host"], auth_type="azure-cli")


@pytest.fixture(scope="session")
def engineer(databricks, outputs):
    return Warehouse(databricks, outputs["warehouse_id"], outputs["catalog"])


@pytest.fixture(scope="session")
def reader(outputs):
    """A member of lakehouse-readers and nothing else. It logs in with the pipeline's own token."""
    client = WorkspaceClient(
        host=outputs["databricks_host"], client_id=os.environ["SMOKE_PRINCIPAL"], auth_type="azure-devops-oidc"
    )
    return Warehouse(client, outputs["warehouse_id"], outputs["catalog"])
