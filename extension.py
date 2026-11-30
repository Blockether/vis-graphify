"""Vis entrypoint. The tools themselves live in vis_graphify."""

import os
from typing import Annotated, Literal, get_args, get_type_hints

from blockether import vis
from blockether.vis.activity import Activity
from blockether.vis.types import Items

from vis_graphify import presentation
from vis_graphify.kb import normalize_url
from vis_graphify.tools import CrapResult, GraphifyTools, HubsResult, ImpactResult, ReferencesResult, SearchResult

VERSION = "0.19.0"

_Tag = Literal["observation", "mutation"]

# The sandbox reads these fields for iteration, indexing and len().
for result, field in (
    (SearchResult, "nodes"),
    (ReferencesResult, "references"),
    (ImpactResult, "impacts"),
    (HubsResult, "hubs"),
    (CrapResult, "entries"),
):
    annotation = get_type_hints(result, include_extras=True)[field]
    if Items not in get_args(annotation):
        result.__annotations__[field] = Annotated[annotation, Items]


def _bind(name, label, build, arguments=(), *, tag: _Tag = "observation", show_start=False):
    """Attach one Activity presentation to a method of GraphifyTools."""
    EXTENSION.method(
        getattr(GraphifyTools, name),
        tag=tag,
        activity=Activity(
            label=label,
            render=presentation.renderer(label, build, arguments),
            show_start=show_start,
        ),
    )


PROMPT = """graphify: an exact code graph of the workspace (tree-sitter) for Python, JS, TS, Go, Rust, Java, Clojure and more. It builds and updates itself.
Make one graphify call the first step, before any ls, cat, grep or shell:
  print(graphify.affected(node, within="src/api/"))  what a change can break, across all steps
  print(graphify.references(node))                   every exact site of a symbol
  print(graphify.rename(node, new_name, apply=True)) rename a function, method, class, type or var everywhere
  print(graphify.add_parameter(node, "currency string", '"EUR"', apply=True))  add a parameter and an argument at every call
  print(graphify.move(node, "src/text/core.clj", apply=True))  move a definition to another file, also a new one; every use follows
  print(graphify.move_file("src/app/util.py", "src/app/text.py", apply=True))  move a file and rename its module or ns everywhere, Clojure tests too
Results are exact and complete: strings, comments and other symbols with the same name stay out. Do not open files to confirm them.
affected lists the dependent functions in `r.functions` and the private ones in `r.private`. Write an answer from these fields in the same block.
rename, add_parameter, move and move_file write nothing on a conflict. After a write, they run the project check. When the result says `passed`, reply at once.
Name a node by `pkg.Name`, `Class.method`, `ns/name`, `crate::mod::name` or bare name. When the task names the file, use `src/money/format.ts::name`.
Also: graphify.explain(node) · shortest_path(a, b) · search(pattern) · hubs() · domain() (edd-core flows -> DOMAIN.md).
print(graphify.crap(changed=True)) scores Clojure and Python functions: CRAP above 10 needs tests or a split. For fresh coverage, run clj.run_tests(coverage=True) or py.run_tests(coverage=True) first; `stale_reports` lists old reports.
Knowledge (ontology, notes, documents) is part of the same graph: search and explain return it next to the code. The code itself always comes from the local graph.
A knowledge source is "local" (the store in .graphify/), a store or snapshot folder, or a server URL. A call without source=... uses the configured server, else the local store. A server asks the person for its token in a masked form; never ask for it in chat.
  graphify.write([{"op": "add_node", "label": "Billing", "class": "concept"}, {"op": "add_edge", ...}])  one undoable change; doc("graphify.write") lists the ops · undo() reverts it
  graphify.ingest("docs/spec.pdf", mode="text"|"llm") · validate() · snapshot(url) · publish() (static HTML) · print(graphify.serve()) gives the person the admin UI URL"""


def _kb_settings() -> tuple[str, str]:
    """Read the configured server and token, or empty text outside Vis."""
    try:
        return KB_URL.get(), KB_TOKEN.get()
    except vis.errors.NotBound:
        return "", ""


def _prompt(env) -> str:
    """The prompt, with the configured knowledge base server when Settings or `$GRAPHIFY_KB_URL` name a valid one."""
    try:
        url = normalize_url(_kb_settings()[0].strip() or os.environ.get("GRAPHIFY_KB_URL", ""))
    except ValueError:
        return PROMPT
    return f"{PROMPT}\nKnowledge comes from the configured server {url}; the code stays local."


def _session_key() -> str:
    """The id of the bound Vis session, or empty text outside a session. Each session keeps its own tokens and changes."""
    try:
        return vis.Session.current().id
    except (vis.errors.NotBound, vis.errors.NoSession):
        return ""


def _ask_kb_token(url: str, check) -> str | None:
    """Ask the person for the token of a knowledge base server in a masked form."""
    answer = vis.hitl.ask(
        "Knowledge base token",
        vis.ui.password("token", label="Token", description=f"The token of {url}.", is_required=True, validate=check),
        description="The token stays out of the conversation, the logs and the model.",
        submit_label="Connect",
    )
    if not answer:
        return None
    try:
        return answer.reveal("token")
    finally:
        vis.secrets.forget(answer["token"])


EXTENSION = vis.Extension(
    name="vis-graphify",
    description="Code knowledge graphs for Vis with graphify: search, change impact, exact references, safe renames and moves, domain flows, and a knowledge base server with ontology, documents and undoable edits.",
    version=VERSION,
    alias="graphify",
    prompt=_prompt,
    env=["GRAPHIFY_KB_URL", "GRAPHIFY_KB_TOKEN"],
)
KB_URL = EXTENSION.setting(
    "graphify_kb_url",
    label="Knowledge base server",
    description="The knowledge server for graphify calls without a source, such as https://kb.example.com. Empty uses the local store.",
    type="string",
    default="",
)
KB_TOKEN = EXTENSION.setting(
    "graphify_kb_token",
    label="Knowledge base token",
    description="The token of the knowledge base server. It goes only to that server.",
    type="string",
    default="",
    is_secret=True,
)


_bind(
    "build",
    "Build code graph",
    presentation.build,
    ("root", "force", "cluster", "timeout_s", "plugins"),
    tag="mutation",
    show_start=True,
)
_bind("status", "Check code graph", presentation.status, ("root",))
_bind("search", "Search graph", presentation.search, ("pattern", "root", "source", "cls"))
_bind("explain", "Explain node", presentation.explain, ("node", "root", "source"))
_bind("shortest_path", "Find code path", presentation.shortest_path, ("source", "target", "root"))
_bind("hubs", "List code hubs", presentation.hubs, ("root", "limit", "relation"))
_bind("affected", "Find affected code", presentation.affected, ("node", "root", "depth", "within"))
_bind("references", "Find code references", presentation.references, ("node", "root"))
_bind(
    "rename",
    "Rename symbol",
    presentation.rename,
    ("node", "new_name", "root", "apply"),
    tag="mutation",
    show_start=True,
)
_bind(
    "add_parameter",
    "Add parameter",
    presentation.add_parameter,
    ("node", "parameter", "argument", "root", "apply"),
    tag="mutation",
    show_start=True,
)
_bind(
    "move",
    "Move definition",
    presentation.move,
    ("node", "to", "root", "apply"),
    tag="mutation",
    show_start=True,
)
_bind(
    "move_file",
    "Move file",
    presentation.move_file,
    ("path", "new_path", "root", "tests", "apply"),
    tag="mutation",
    show_start=True,
)
_bind("domain", "Map domain flows", presentation.domain, ("root", "plugins"), tag="mutation", show_start=True)
_bind("crap", "Score code risk", presentation.crap, ("paths", "root", "changed", "threshold"), show_start=True)

_bind(
    "serve",
    "Serve knowledge base",
    presentation.serve,
    ("source", "port", "host", "read_only", "stop"),
    tag="mutation",
    show_start=True,
)
_bind(
    "snapshot",
    "Snapshot knowledge base",
    presentation.snapshot,
    ("source", "name", "assets"),
    tag="mutation",
    show_start=True,
)
_bind("write", "Write knowledge base", presentation.change("Write knowledge base"), ("source",), tag="mutation")
_bind(
    "ingest",
    "Ingest document",
    presentation.ingest,
    ("path", "source", "mode", "title"),
    tag="mutation",
    show_start=True,
)
_bind("validate", "Validate knowledge base", presentation.validate, ("source", "limit"), show_start=True)
_bind(
    "undo",
    "Undo knowledge change",
    presentation.change("Undo knowledge change"),
    ("source", "seq"),
    tag="mutation",
)
_bind(
    "publish",
    "Publish knowledge base",
    presentation.publish,
    ("source", "path"),
    tag="mutation",
    show_start=True,
)

EXTENSION.expose(
    GraphifyTools(
        workspace_root=vis.context.workspace_root,
        kb_ask_token=_ask_kb_token,
        kb_settings=_kb_settings,
        kb_session=_session_key,
    ),
    name="graphify",
)
