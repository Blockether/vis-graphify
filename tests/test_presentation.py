import dataclasses
import json
import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest
from blockether import vis
from blockether.vis import activity
from blockether.vis._extension_bindings import PackageBindings, current
from blockether.vis._records import encode, materialize

from vis_graphify import presentation
from vis_graphify.tools import (
    BuildResult,
    CallEdit,
    CrapEntry,
    CrapResult,
    DomainFinding,
    DomainReport,
    Edge,
    Explanation,
    GraphifyTools,
    HubsResult,
    ImpactResult,
    MoveResult,
    Node,
    PathResult,
    Reference,
    ReferencesResult,
    RenameEdit,
    RenameResult,
    SearchResult,
    SignatureResult,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def tools(project):
    return GraphifyTools(workspace_root=lambda: str(project))


def summary(presented):
    assert isinstance(presented, activity.ActivityPresentation)
    return presented.summary


def test_success_states(tools, project):
    assert summary(presentation.status(tools.status())) == "6 nodes, 4 edges, 4 files"
    assert summary(presentation.search(tools.search("db", limit=1))) == "1 of 2 matches for 'db'"
    assert summary(presentation.explain(tools.explain("app.core/run"))) == "run(): 1 outgoing, 2 incoming"
    assert summary(presentation.shortest_path(tools.shortest_path("app.web/run", "connect"))) == (
        "3 hops: run() → connect()"
    )
    assert summary(presentation.hubs(tools.hubs(limit=2))) == "top 2, led by run()"
    impact = presentation.affected(tools.affected("connect", depth=3))
    assert summary(impact) == "connect(): 3 functions in 3 files"
    assert impact.content[0].text == "Functions: query, run"
    assert impact.content[1].columns == ("Node", "Location", "Steps", "Through")
    assert impact.content[1].rows[-1][-1] == "run() → query()"
    build = BuildResult(str(project), "g.json", 6, 4, 1.5)
    assert summary(presentation.build(build)) == "6 nodes, 4 edges in 1.5 s"


def test_empty_states(tools, tmp_path_factory):
    empty = GraphifyTools(workspace_root=lambda: str(tmp_path_factory.mktemp("empty")))
    assert summary(presentation.status(empty.status())) == "no graph yet"
    assert summary(presentation.search(SearchResult("zzz", 0, ()))) == "no matches"
    assert summary(presentation.hubs(HubsResult(()))) == "no edges"
    lonely = tools.explain("lonely")
    assert summary(presentation.explain(Explanation(lonely.node, (), (), False))) == "lonely(): 0 outgoing, 0 incoming"
    assert summary(presentation.shortest_path(PathResult(lonely.node, lonely.node, False, ()))) == "not connected"
    assert summary(presentation.affected(ImpactResult(lonely.node, 2, (), (), False))) == "no dependents"


def test_renderer_failure_and_start_show_arguments():
    render = presentation.renderer("Explain node", presentation.explain, ("node", "root"))
    failed = render(phase="failure", args=(object(), "run"), kwargs={"root": "."}, error=ValueError("ambiguous"))
    assert failed.summary == "failed"
    texts = [getattr(block, "text", "") for block in failed.content]
    assert "node='run', root='.'" in texts and "ambiguous" in texts
    started = render(phase="start", args=("run",), kwargs={})
    assert started.summary == "running"
    assert render(phase="start", args=(), kwargs={}) is None
    assert render(phase="success", result=None) is None


def test_knowledge_states():
    from vis_graphify.kb import KBHit, KBServer, KBSnapshot

    place = ".graphify/snapshots/kb.example.com"
    snap = KBSnapshot("https://kb.example.com", place, f"/p/{place}", 7, 9, 3, 1, 2, "2025-01-01T00:00:00Z")
    assert summary(presentation.snapshot(snap)) == (
        f"https://kb.example.com to {place}: 9 nodes, 3 edges, 1 document, 2 document files"
    )
    render = presentation.renderer("Snapshot knowledge base", presentation.snapshot, ("source", "name", "assets"))
    failed = render(phase="failure", args=(object(), place), kwargs={}, error=ValueError("is a snapshot"))
    texts = [getattr(block, "text", "") for block in failed.content]
    assert failed.summary == "failed" and f"source={place!r}" in texts and "is a snapshot" in texts
    # search: code and knowledge, knowledge alone, and the note of a source that did not answer.
    node = Node("a", "run()", "src/a.py", 3, "function", None)
    hit = KBHit("document", "d1", "Billing notes", "", ".graphify/kb/documents/d1/body.md", 2.5)
    both = presentation.search(SearchResult("bill", 1, (node,), knowledge=(hit,), source="local"))
    assert summary(both) == "1 code and 1 knowledge matches for 'bill'"
    assert [block.text for block in both.content[::2]] == ["Code", "Knowledge in local"]
    assert both.content[3].rows == (("Billing notes", "document", "", ".graphify/kb/documents/d1/body.md"),)
    assert summary(presentation.search(SearchResult("bill", 0, (), knowledge=(hit,), source="local"))) == (
        "1 knowledge match for 'bill'"
    )
    note = "No knowledge from https://kb.example.com: no answer"
    missing = presentation.search(SearchResult("zzz", 0, (), source="https://kb.example.com", note=note))
    assert summary(missing) == "no matches" and missing.content[-1].text == note
    # explain: a document shows its attributes and text. A knowledge neighbour has no file.
    other = Node("kb:x", "X", "", None, "knowledge", None)
    document = Explanation(
        Node("d1", "Billing notes", "", None, "document", None),
        (Edge("links", node, "EXTRACTED", "", knowledge=True), Edge("links", other, "EXTRACTED", "", knowledge=True)),
        (),
        False,
        attributes={"title": "Billing notes", "body": "Text", "tags": ["a"]},
        source="local",
    )
    shown = presentation.explain(document)
    assert summary(shown) == "Billing notes: 2 outgoing, 0 incoming"
    assert shown.content[0].text == "Billing notes (document) [d1] in local"
    assert shown.content[1].rows == (("title", "Billing notes"), ("tags", "['a']"))
    assert [block.text for block in shown.content[2:4]] == ["Text", "Text"]
    assert shown.content[-1].rows == (("links", "run()", "src/a.py:3"), ("links", "X", "knowledge"))
    # serve: a started server, a running one and a stopped one.
    server = KBServer("http://127.0.0.1:5000", "/p/graph.json", 7, 3, 1, 4, False, True, source="local")
    assert (presentation.serve(server).headline, summary(presentation.serve(server))) == (
        "Start knowledge base",
        "local at http://127.0.0.1:5000: 7 nodes, 3 edges, 1 document",
    )
    used = presentation.serve(dataclasses.replace(server, started=False, read_only=True))
    assert used.headline == "Use knowledge base" and used.summary.startswith(
        "local at http://127.0.0.1:5000, read-only:"
    )
    stopped = presentation.serve(dataclasses.replace(server, stopped=True))
    assert (stopped.headline, stopped.summary) == ("Stop knowledge base", "stopped local at http://127.0.0.1:5000")


@pytest.fixture
def entry():
    """Load extension.py with vis-extension.json, as the Vis worker does."""
    contract = json.loads((ROOT / "vis-extension.json").read_text())
    token = current.set(PackageBindings(contract))
    try:
        module = runpy.run_path(str(ROOT / "extension.py"), run_name="vis_graphify_entry")
    finally:
        current.reset(token)
    extension = module["EXTENSION"]
    extension._declaration()
    return SimpleNamespace(**module), extension


def test_prompt_names_the_configured_knowledge_base_server(entry, monkeypatch):
    module, extension = entry
    assert "prompt" in extension._bind_reply()["bound"]
    monkeypatch.delenv("GRAPHIFY_KB_URL", raising=False)
    assert module._prompt({}) == module.PROMPT
    monkeypatch.setenv("GRAPHIFY_KB_URL", "KB.example.com/")
    assert module._prompt({}).endswith(
        "\nKnowledge comes from the configured server https://kb.example.com; the code stays local."
    )
    assert "kb_" not in module.PROMPT
    # An invalid address adds nothing: the knowledge calls report it.
    monkeypatch.setenv("GRAPHIFY_KB_URL", "ftp://kb.example.com")
    assert module._prompt({}) == module.PROMPT


def test_settings_name_the_server_and_keep_the_token_secret(entry, monkeypatch):
    module, extension = entry
    url, token = extension.to_declaration()["settings"]
    # Both settings keep the default scope, global only: a project file cannot change them.
    assert (url["id"], url["type"], url["scopes"]) == ("graphify_kb_url", "string", ["global"])
    assert (token["id"], token["default"], token["is_secret"]) == ("graphify_kb_token", "", True)
    # The server in Settings wins over the environment.
    monkeypatch.setenv("GRAPHIFY_KB_URL", "other.example.com")

    class SettingsBackend(vis.testing.LocalBackend):
        def call(self, op, args, binding):
            if op == "Setting.get":
                return {"graphify_kb_url": " KB.example.com/ ", "graphify_kb_token": "t" * 20}[args["self"]["id"]]
            return super().call(op, args, binding)

    with SettingsBackend() as backend, backend.bind():
        assert "the configured server https://kb.example.com;" in module._prompt({})
        assert module._kb_settings() == (" KB.example.com/ ", "t" * 20)


def test_extension_binds_every_declared_tool_with_an_activity(entry):
    _, extension = entry
    (group,) = extension.to_declaration()["groups"]
    assert group["namespace"] == "graphify"
    methods = {method["id"]: method for method in group["methods"]}
    assert set(methods) == {name for name in vars(GraphifyTools) if not name.startswith("_")}
    assert set(extension._bind_reply()["bound"]) == {"prompt", *(f"graphify.{name}" for name in methods)}
    for method in methods.values():
        assert method["doc"] and method["activity"]["label"]
    assert methods["rename"]["tag"] == "mutation"
    (spec,) = extension._tool_specs()
    contracts = {method["name"]: method["contract"] for method in spec["methods"]}
    for name, field in {
        "search": "nodes",
        "references": "references",
        "affected": "impacts",
        "hubs": "hubs",
        "crap": "entries",
    }.items():
        assert contracts[name]["returns"]["sequence_field"] == field


def test_extension_resolves_the_workspace_and_session_at_call_time(entry, project):
    module, extension = entry
    assert module._session_key() == ""
    with vis.testing.LocalBackend() as backend:
        backend.root = project
        with backend.bind():
            assert module._session_key() == ""
            found = extension._package.invoke_tool("graphify.search", {"pattern": "connect", "source": "local"})
            result = materialize(encode(found))
            assert len(result) == 1
            assert [node.label for node in result] == ["connect()"]
            assert result[0] == result.nodes[0]
        with backend.bind(session_id="first"):
            assert module._session_key() == "first"
        with backend.bind(session_id="second"):
            assert module._session_key() == "second"


def test_extension_reads_the_kb_token_in_a_masked_form(entry):
    module, _ = entry
    asked = []

    class RecordingBackend(vis.testing.LocalBackend):
        def call(self, op, args, binding):
            if op == "hitl.ask":
                asked.extend(args["nodes"])
            return super().call(op, args, binding)

    def check(text):
        return None

    with RecordingBackend() as backend, backend.bind(session_id="session"):
        handle = backend.add_secret("test token")
        backend.answer_with({"token": handle})
        assert module._ask_kb_token("https://kb.example.com", check) == "test token"
        (field,) = asked
        assert (field["type"], field["is_required"], field["validate"]) == ("password", True, check)
        assert vis.secrets.reveal(handle) is None
        backend.answer_with(None)
        assert module._ask_kb_token("https://kb.example.com", check) is None


def _report(plugins=("edd-core",), findings=(), plugin_errors=()):
    return DomainReport(
        "/p",
        "/p/.graphify/domain/DOMAIN.md",
        "/p/d.json",
        plugins,
        ("orders-svc",),
        {"command": 2, "event": 1},
        3,
        1,
        1,
        0,
        1,
        findings,
        plugin_errors,
        False,
    )


def test_domain_states():
    missing = DomainFinding("error", "missing-command", "No `release-stok`.", "a.clj", 17, "command:x:y", "edd-core")
    note = DomainFinding("info", "query-unused", "unused", "", None, "", "edd-core")
    presented = presentation.domain(_report(findings=(missing, note)))
    assert summary(presented) == "edd-core: 1 service, 2 commands, 1 event, 1 error, 0 warnings"
    (table,) = [block for block in presented.content if isinstance(block, activity.ActivityTable)]
    assert table.rows == (("error", "missing-command", "No `release-stok`.", "a.clj:17"),)
    empty = presentation.domain(_report(plugins=(), plugin_errors=("bad.py: boom",)))
    assert summary(empty) == "no plugin applies"
    assert "bad.py: boom" in [getattr(block, "text", "") for block in empty.content]
    clean = presentation.domain(_report())
    assert not [block for block in clean.content if isinstance(block, activity.ActivityTable)]


def test_reference_and_rename_states(tools):
    node = tools.explain("connect").node
    ref = Reference("src/app/db.clj", 9, 7, "definition", "connect", False)
    found = ReferencesResult(node, 1, ("src/app/db.clj",), (ref,), False)
    assert summary(presentation.references(found)) == "1 reference in 1 file"
    assert summary(presentation.references(ReferencesResult(node, 0, (), (), False))) == "no references"
    edit = RenameEdit("src/app/db.clj", 9, 7, "connect", "open")
    preview = RenameResult(
        node, "connect", "open", False, ("src/app/db.clj",), (edit,), (), ("src/app/db.clj:2 connect",), 1, "-a\n+b\n"
    )
    assert summary(presentation.rename(preview)) == "connect → open: preview, 1 edit in 1 file"
    done = RenameResult(node, "connect", "open", True, ("src/app/db.clj",), (edit,), (), (), 0, "-a\n+b\n")
    assert summary(presentation.rename(done)) == "connect → open: renamed, 1 edit in 1 file"
    checked = dataclasses.replace(done, check="tsc --noEmit -p .: passed")
    assert summary(presentation.rename(checked)) == "connect → open: renamed, 1 edit in 1 file, tsc passed"
    blocked = RenameResult(node, "connect", "run", False, (), (), ("x already uses `run`.",), (), 0, "")
    assert summary(presentation.rename(blocked)) == "connect → run: not written, 1 conflict"


def test_move_states():
    files = ("app/main.py", "app/text.py", "app/util.py")
    preview = MoveResult(
        "slugify", "app/util.py", "app/text.py", False, files, ("app/text.py",), (), (), (), (), (), 0, "-a\n+b\n"
    )
    assert summary(presentation.move(preview)) == "slugify: app/util.py → app/text.py: preview, 3 files"
    done = dataclasses.replace(preview, applied=True, check="tsc --noEmit -p .: passed")
    assert summary(presentation.move(done)) == "slugify: app/util.py → app/text.py: moved, 3 files, tsc passed"
    renamed = dataclasses.replace(done, subject="app.util", renames=("app.util-test -> app.text-test",), check="")
    moved = presentation.move_file(renamed)
    assert moved.headline == "Move file" and summary(moved) == "app.util: app/util.py → app/text.py: moved, 3 files"
    assert "Renamed: app.util-test -> app.text-test" in [getattr(block, "text", "") for block in moved.content]
    blocked = dataclasses.replace(preview, files=(), conflicts=("app/text.py already defines `slugify`.",), diff="")
    assert summary(presentation.move(blocked)) == "slugify: app/util.py → app/text.py: not written, 1 conflict"
    assert "Blocked move" in str(blocked) and "Nothing was written" in str(blocked)
    assert str(preview).startswith("Preview move of slugify: app/util.py -> app/text.py, 3 files.")


def test_rename_refuses_a_node_without_name_sites(tools):
    # The fixture graph has no `name` metadata, like a graph from before v0.9.93-blockether.4.
    with pytest.raises(ValueError, match="grammar|not a code symbol"):
        tools.rename("connect", "open")
    with pytest.raises(ValueError, match="grammar|not a code symbol"):
        tools.references("app.core")


def test_add_parameter_states(tools):
    node = tools.explain("connect").node
    edit = CallEdit("src/app/db.clj", 9, "call", " opts")
    preview = SignatureResult(node, "opts", "{}", False, ("src/app/db.clj",), (edit,), (), "-a\n+b\n")
    assert summary(presentation.add_parameter(preview)) == "connect() + opts: preview, 1 call in 1 file"
    done = dataclasses.replace(preview, applied=True, check="go vet ./...: passed")
    assert summary(presentation.add_parameter(done)) == "connect() + opts: written, 1 call in 1 file, go vet passed"
    failed = dataclasses.replace(done, check="go vet ./...: failed\n./a.go:3:2: undefined: x")
    shown = presentation.add_parameter(failed)
    assert summary(shown) == "connect() + opts: written, 1 call in 1 file, go vet failed"
    assert "undefined: x" in shown.content[0].text
    blocked = SignatureResult(node, "opts", "{}", False, (), (), ("x: used as a value.",), "")
    assert summary(presentation.add_parameter(blocked)) == "connect() + opts: not written, 1 conflict"


def test_moves_show_the_knowledge_base():
    told = (".graphify/kb: 1 moved, 0 pending, 0 with no records at the old id",)
    node = Node("app_util_slugify", "slugify()", "app/util.py", 4, "function", None)
    renamed = RenameResult(node, "slugify", "slug", True, ("app/util.py",), (), (), (), 0, "", kb=told)
    files = ("app/main.py", "app/text.py", "app/util.py")
    moved = MoveResult(
        "slugify", "app/util.py", "app/text.py", True, files, ("app/text.py",), (), (), (), (), (), 0, "", kb=told
    )
    for shown in (presentation.rename(renamed), presentation.move(moved), presentation.move_file(moved)):
        assert "Knowledge base:\n" + told[0] in [getattr(block, "text", "") for block in shown.content]
    assert str(moved).endswith("\nKnowledge base " + told[0]) and str(renamed).endswith("\nKnowledge base " + told[0])
    quiet = presentation.move(dataclasses.replace(moved, kb=()))
    assert not any(getattr(block, "text", "").startswith("Knowledge base") for block in quiet.content)


def test_crap_states():
    entry = CrapEntry("app.core/f", "src/app/core.clj", 3, "clojure", 4, 25.0, 10.75)
    bare = CrapEntry("app.y", "app/y.py", 9, "python", 2, None, None)
    result = CrapResult(10.0, 2, 1, 1, 2, (entry, bare), ("target/coverage/clofidence.json",), (), (), False)
    presented = presentation.crap(result)
    assert summary(presented) == "1 of 2 functions over 10, 1 with coverage"
    (table,) = [block for block in presented.content if isinstance(block, activity.ActivityTable)]
    assert table.rows == (
        ("app.core/f", "src/app/core.clj:3", "4", "25%", "10.8"),
        ("app.y", "app/y.py:9", "2", "–", "–"),
    )
    bare_only = CrapResult(10.0, 1, 0, 0, 1, (bare,), (), ("app/y.py",), ("bad.py: boom",), False)
    texts = [getattr(block, "text", "") for block in presentation.crap(bare_only).content]
    assert summary(presentation.crap(bare_only)) == "0 of 1 function over 10, no coverage"
    assert "No coverage report: the scores are complexity only." in texts and "Not parsed:\nbad.py: boom" in texts
    empty = CrapResult(10.0, 0, 0, 0, 0, (), (), (), (), False)
    assert summary(presentation.crap(empty)) == "no functions"
    render = presentation.renderer("Score code risk", presentation.crap, ("paths", "root"))
    failed = render(phase="failure", args=(["src"],), error=FileNotFoundError("coverage report not found: x"))
    assert summary(failed) == "failed"
