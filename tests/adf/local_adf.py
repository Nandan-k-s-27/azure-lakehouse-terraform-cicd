"""Runs the JSON in adf/ without Azure: real pipelines, real SQL Server, a folder in place of the lake.

It covers only the activities and functions this project uses, and refuses anything else. It is a test
tool. It shows that the control flow is right, not that Azure accepts the files; Microsoft's validator
checks that.
"""

import json
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ADF = Path(__file__).resolve().parents[2] / "adf"
TOKEN = re.compile(r"\s*(?:(?P<str>'(?:[^']|'')*')|(?P<num>-?\d+)|(?P<name>\w+)|(?P<op>\?\.|[().,]))")


class ActivityError(Exception):
    pass


@dataclass
class Run:
    run_id: str
    parameters: dict
    status: str = "Succeeded"
    error: str | None = None
    activities: dict = field(default_factory=dict)


def evaluate(value, run: Run, item=None, dataset=None):
    """Resolve a property: a plain value, an @expression, or text with @{...} inside."""
    if isinstance(value, dict) and value.get("type") == "Expression":
        value = value["value"]
    if not isinstance(value, str):
        return value
    if value.startswith("@") and not value.startswith("@{"):
        return _Expression(value[1:], run, item, dataset).result()
    return re.sub(r"@\{(.+?)\}", lambda m: str(_Expression(m[1], run, item, dataset).result()), value)


class _Expression:
    def __init__(self, text, run, item, dataset):
        self.run, self.item, self.dataset = run, item, dataset
        self.tokens, position = [], 0
        while position < len(text.rstrip()):
            match = TOKEN.match(text, position)
            if not match:
                raise ValueError(f"Cannot read expression at: {text[position:]}")
            self.tokens.append((match.lastgroup, match[match.lastgroup]))
            position = match.end()

    def result(self):
        value = self._value()
        if self.tokens:
            raise ValueError(f"Unexpected text in expression: {self.tokens}")
        return value

    def _value(self):
        kind, text = self.tokens.pop(0)
        if kind == "str":
            return text[1:-1].replace("''", "'")
        if kind == "num":
            return int(text)
        self._expect("(")
        arguments = []
        while self.tokens[0][1] != ")":
            arguments.append(self._value())
            if self.tokens[0][1] == ",":
                self.tokens.pop(0)
        self._expect(")")
        value = self._call(text, arguments)
        while self.tokens and self.tokens[0][1] in (".", "?."):
            optional = self.tokens.pop(0)[1] == "?."
            name = self.tokens.pop(0)[1]
            if optional and (value is None or name not in value):
                value = None
            else:
                value = value[name]  # Like Data Factory, a plain dot fails when the property is missing.
        return value

    def _expect(self, text):
        if self.tokens.pop(0)[1] != text:
            raise ValueError(f"Expected {text}")

    def _call(self, name, arguments):
        match name:
            case "pipeline":
                return {"RunId": self.run.run_id, "parameters": self.run.parameters}
            case "activity":
                return self.run.activities[arguments[0]]
            case "item":
                return self.item
            case "dataset":
                return self.dataset
            case "concat":
                return "".join("" if a is None else str(a) for a in arguments)
            case "coalesce":
                return next((a for a in arguments if a is not None), None)
            case "greater":
                return arguments[0] > arguments[1]
        raise ValueError(f"Function not supported here: {name}")


class LocalDataFactory:
    """faults maps an activity name to a function that gets the Copy output, or raises ActivityError."""

    def __init__(self, connection, landing: Path):
        self.connection = connection
        self.landing = Path(landing)
        self.faults = {}

    def run(self, pipeline: str, **parameters) -> Run:
        definition = json.loads((ADF / "pipeline" / f"{pipeline}.json").read_text(encoding="utf-8"))["properties"]
        declared = definition.get("parameters", {})
        if unknown := parameters.keys() - declared.keys():
            raise ValueError(f"Unknown parameters: {unknown}")
        values = {name: parameters.get(name, spec.get("defaultValue")) for name, spec in declared.items()}
        if missing := [name for name, value in values.items() if value is None]:
            raise ValueError(f"Missing parameters: {missing}")

        run = Run(str(uuid.uuid4()), values)
        self._run_activities(definition["activities"], run)
        return run

    def _run_activities(self, activities, run: Run, item=None):
        for activity in _in_order(activities):
            name = activity["name"]
            ready = all(
                _matches(run.activities[d["activity"]]["status"], d["dependencyConditions"])
                for d in activity["dependsOn"]
            )
            if not ready:
                run.activities[name] = {"status": "Skipped"}
                continue
            for _ in range(activity.get("policy", {}).get("retry", 0) + 1):
                try:
                    output = self._execute(activity, run, item)
                    run.activities[name] = {"status": "Succeeded", "output": output}
                    break
                except Exception as error:  # Any failure is an activity failure, as in Data Factory.
                    run.activities[name] = {"status": "Failed", "error": {"message": str(error)}}

        # Data Factory's rule: a pipeline fails when a leaf fails. A skipped leaf counts as its parents do.
        parents = {a["name"]: [d["activity"] for d in a["dependsOn"]] for a in activities}
        leaves = parents.keys() - {p for names in parents.values() for p in names}
        failed = [name for leaf in leaves for name in _failed(leaf, parents, run)]
        if failed:
            run.status, run.error = "Failed", run.activities[failed[0]]["error"]["message"]

    def _execute(self, activity, run: Run, item):
        properties = activity["typeProperties"]

        def resolve(value):
            return evaluate(value, run, item)

        match activity["type"]:
            case "Lookup":
                rows, _ = self._read(properties["source"], resolve)
                if properties["firstRowOnly"]:
                    return {"firstRow": rows[0]}
                return {"count": len(rows), "value": rows}
            case "SqlServerStoredProcedure":
                self._procedure(properties["storedProcedureName"], properties["storedProcedureParameters"], resolve)
                return {}
            case "Copy":
                return self._copy(activity, resolve)
            case "ForEach":
                failures = []
                for element in resolve(properties["items"]):
                    inner = Run(run.run_id, run.parameters, activities=dict(run.activities))
                    self._run_activities(properties["activities"], inner, element)
                    if inner.status == "Failed":
                        failures.append(inner.error)
                if failures:
                    raise ActivityError("; ".join(failures))
                return {}
            case "ExecutePipeline":
                parameters = {k: resolve(v) for k, v in properties["parameters"].items()}
                child = self.run(properties["pipeline"]["referenceName"], **parameters)
                if child.status == "Failed":
                    raise ActivityError(child.error)
                return {}
            case "IfCondition":
                branch = "ifTrueActivities" if resolve(properties["expression"]) else "ifFalseActivities"
                inner = Run(run.run_id, run.parameters, activities=dict(run.activities))
                self._run_activities(properties.get(branch, []), inner, item)
                if inner.status == "Failed":
                    raise ActivityError(inner.error)
                return {}
            case "Fail":
                raise ActivityError(resolve(properties["message"]))
        raise ValueError(f"Activity type not supported here: {activity['type']}")

    def _copy(self, activity, resolve):
        rows, schema = self._read(activity["typeProperties"]["source"], resolve)
        target = self._target(activity["outputs"][0], resolve)
        target.parent.mkdir(parents=True, exist_ok=True)
        output = {"rowsRead": len(rows), "rowsCopied": len(rows)}
        error = None
        if fault := self.faults.get(activity["name"]):
            try:
                output = fault(output, target)
            except ActivityError as failure:
                error, rows = failure, rows[: len(rows) // 2]  # Leave half a copy behind.
        if target.suffix == ".parquet":
            pq.write_table(pa.Table.from_pylist(rows, schema=schema), target, compression="snappy")
        else:
            lines = [json.dumps({k: v for k, v in row.items() if v is not None}) for row in rows]
            target.write_text("\n".join(lines), encoding="utf-8")
        if error:
            raise error
        return output

    def _target(self, reference, resolve) -> Path:
        dataset = json.loads((ADF / "dataset" / f"{reference['referenceName']}.json").read_text())["properties"]
        parameters = {k: resolve(v) for k, v in reference["parameters"].items()}
        location = dataset["typeProperties"]["location"]
        folder, name = (evaluate(location[k], None, dataset=parameters) for k in ("folderPath", "fileName"))
        return self.landing / folder / name

    def _read(self, source, resolve):
        if "sqlReaderQuery" in source:
            query = resolve(source["sqlReaderQuery"])
            cursor = self.connection.cursor()
            schema = self._schema(query) if query.startswith("SELECT * ") else None
            cursor.execute(query)
        else:
            schema = None
            cursor = self._procedure(source["sqlReaderStoredProcedureName"], source["storedProcedureParameters"], resolve)
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()], schema

    def _procedure(self, name, parameters, resolve):
        assignments = ", ".join(f"@{p} = ?" for p in parameters)
        cursor = self.connection.cursor()
        cursor.execute(f"EXEC {name} {assignments}", [resolve(p["value"]) for p in parameters.values()])
        return cursor

    def _schema(self, query):
        cursor = self.connection.cursor()
        cursor.execute(
            "SELECT name, system_type_name FROM sys.dm_exec_describe_first_result_set(CAST(? AS NVARCHAR(MAX)), NULL, 0) "
            "ORDER BY column_ordinal",
            [query],
        )
        return pa.schema([(name, _arrow_type(sql_type)) for name, sql_type in cursor.fetchall()])


def _arrow_type(sql_type: str):
    if match := re.fullmatch(r"decimal\((\d+),(\d+)\)", sql_type):
        return pa.decimal128(int(match[1]), int(match[2]))
    base = sql_type.split("(")[0]
    return {
        "int": pa.int32(),
        "bigint": pa.int64(),
        "bit": pa.bool_(),
        "datetime2": pa.timestamp("us"),
        "varchar": pa.string(),
        "nvarchar": pa.string(),
    }[base]


def _matches(status, conditions):
    return status in conditions or ("Completed" in conditions and status in ("Succeeded", "Failed"))


def _failed(name, parents, run):
    status = run.activities[name]["status"]
    if status == "Skipped":
        return [f for parent in parents[name] for f in _failed(parent, parents, run)]
    return [name] if status == "Failed" else []


def _in_order(activities):
    done, waiting = set(), list(activities)
    while waiting:
        ready = [a for a in waiting if all(d["activity"] in done for d in a["dependsOn"])]
        if not ready:
            raise ValueError("The activities depend on each other in a circle.")
        yield from ready
        done.update(a["name"] for a in ready)
        waiting = [a for a in waiting if a["name"] not in done]
