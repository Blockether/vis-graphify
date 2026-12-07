"""Check vis-extension.json against the package, the code and real results."""

import inspect
import json
import tomllib
from pathlib import Path

import pytest
from blockether.vis import _contracts
from blockether.vis._records import encode_plain
from jsonschema import Draft202012Validator

from vis_graphify.kb import KBChange, KBFinding, KBIngestResult, KBPublishResult, KBReport, KBServer, KBSnapshot
from vis_graphify.tools import (
    BuildResult,
    CrapEntry,
    CrapResult,
    DomainFinding,
    DomainReport,
    GraphifyTools,
    MoveResult,
)

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "vis-extension.json").read_text())
(GROUP,) = CONTRACT["groups"]
METHODS = {method["id"]: method for method in GROUP["methods"]}


def test_contract_is_valid_and_matches_the_package():
    assert _contracts.problems("extension", None, CONTRACT) == []
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert (CONTRACT["name"], CONTRACT["version"], CONTRACT["description"]) == (
        project["name"],
        project["version"],
        project["description"],
    )


@pytest.mark.parametrize("name", sorted(METHODS))
def test_tool_declaration_matches_the_method(name):
    method = getattr(GraphifyTools, name)
    declared = METHODS[name]
    assert declared["doc"].splitlines()[0] == inspect.getdoc(method).splitlines()[0]
    parameters = list(inspect.signature(method).parameters.values())[1:]
    assert [p.name for p in parameters] == [row["name"] for row in declared["parameters"]]
    for row, actual in zip(declared["parameters"], parameters, strict=True):
        assert row["doc"]
        assert row["required"] is (actual.default is inspect.Parameter.empty)
        if not row["required"]:
            assert row["default"] == actual.default


def _check(name, result):
    schema = {"$defs": CONTRACT["$defs"], **METHODS[name]["result"]}
    Draft202012Validator(schema).validate(encode_plain(result))


def test_query_results_match_the_declared_schemas(project):
    tools = GraphifyTools(workspace_root=lambda: str(project))
    _check("status", tools.status())
    _check("search", tools.search("db", source="local"))
    _check("explain", tools.explain("app.core/run"))
    _check("shortest_path", tools.shortest_path("app.web/run", "connect"))
    _check("hubs", tools.hubs())
    _check("affected", tools.affected("connect"))


def test_record_results_match_the_declared_schemas():
    _check("build", BuildResult("/p", "/p/g.json", 6, 4, 1.5))
    finding = DomainFinding("error", "missing-command", "No service.", "src/a.clj", None, "", "edd-core")
    domain = DomainReport("/p", "", "", (), (), {"command": 1}, 0, 0, 1, 0, 0, (finding,), (), False)
    _check("domain", domain)
    entry = CrapEntry("app.f", "src/app.py", 3, "python", 4, None, None)
    _check("crap", CrapResult(10.0, 1, 0, 0, 1, (entry,), (), (), (), False))
    _check("move", MoveResult("f", "a.py", "b.py", False, ("a.py",), (), (), (), (), (), (), 0, ""))
    _check("serve", KBServer("http://127.0.0.1:5000", "/p/graph.json", 7, 3, 1, 4, False, True, source="local"))
    _check("snapshot", KBSnapshot("local", "s", "/p/s", 1, 2, 3, 4, 5, "2025-01-01T00:00:00Z"))
    _check("write", KBChange("Added 1 node", 2, ({"id": "n"},), seqs=(1,)))
    _check("undo", KBChange("Reverted", 3, undone=1))
    _check("ingest", KBIngestResult("d1", "Notes", "text", ("run()",), (), 0, ()))
    report = KBReport(False, 1, 0, 0, {"orphan": 1}, (KBFinding("error", "orphan", "No edge.", "n", ""),))
    _check("validate", report)
    _check("publish", KBPublishResult("/p/kb.html", 120))
