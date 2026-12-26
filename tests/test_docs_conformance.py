"""The README must agree with the code it describes.

No gate read prose in this repo, and the prose drifted: the README's main config
example used keys the loader silently ignores (``collection``,
``similarity.fields``), so a user copying it would resolve a collection named
``entities`` with no field weights, and a blocking strategy name the validator
rejects. Each check below compares a documented fact against the object that
defines it — the config loader, the MCP registry, the click CLI, the filesystem —
rather than against a second copy of the prose.

Known discrepancies are pinned ``xfail(strict=True)``: fixing the README flips
them to XPASS, which fails, so the pin has to be removed in the same commit.
"""

from __future__ import annotations

import ast
import asyncio
import importlib
import inspect
import re
import shlex
import subprocess
import warnings
from pathlib import Path

import pytest
import yaml

from entity_resolution.config.er_config import ClusteringConfig, ERPipelineConfig

REPO_ROOT = Path(__file__).resolve().parent.parent
README = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

_YAML_BLOCKS = re.findall(r"```yaml\n(.*?)```", README, re.S)


def _known(reason: str):
    return pytest.mark.xfail(strict=True, reason=f"KNOWN BUG: {reason} Remove when the README is fixed.")


def _key_paths(node, prefix=()):
    paths = set()
    if isinstance(node, dict):
        for key, value in node.items():
            paths.add(prefix + (key,))
            paths |= _key_paths(value, prefix + (key,))
    return paths


def _as_pipeline_dict(block: dict) -> dict:
    """Wrap a README snippet (``clustering:``, ``embedding:``...) as a full config."""
    er = block.get("entity_resolution", block)
    return {"blocking": {"strategy": "exact", "fields": [{"field": "x"}]}, **er}


# Pin a block here as _known(...) when the README drifts and the fix must wait;
# keyed by the block's first top-level key, so a reordered README still maps.
_YAML_KNOWN: dict = {}


def _yaml_params():
    params = []
    for block in _YAML_BLOCKS:
        top = next(iter(yaml.safe_load(block)))
        marks = [_YAML_KNOWN[top]] if top in _YAML_KNOWN else []
        params.append(pytest.param(block, id=top, marks=marks))
    return params


def test_readme_has_yaml_examples_to_check() -> None:
    assert len(_YAML_BLOCKS) >= 4


@pytest.mark.parametrize("block", _yaml_params())
def test_readme_yaml_keys_are_ones_the_loader_reads(block: str) -> None:
    # The loader drops unknown keys without a word, so a misspelt key is not an
    # error anywhere — it just silently runs the default. Compare against what
    # the parsed config reports back.
    documented = yaml.safe_load(block)
    config = ERPipelineConfig.from_dict({"entity_resolution": _as_pipeline_dict(documented)})
    echoed = config.to_dict()
    echoed = echoed.get("entity_resolution", echoed)
    ignored = _key_paths(documented.get("entity_resolution", documented)) - _key_paths(echoed)
    assert not ignored, f"README keys the loader ignores: {sorted(ignored)}"


@pytest.mark.parametrize(
    "block",
    [
        pytest.param(b, id="entity_resolution")
        for b in _YAML_BLOCKS
        if "entity_resolution" in yaml.safe_load(b)
    ],
)
def test_readme_full_config_examples_validate(block: str) -> None:
    config = ERPipelineConfig.from_dict(yaml.safe_load(block))
    assert config.validate() == []


def _readme_section(start: str, end: str) -> str:
    return README.split(start, 1)[1].split(end, 1)[0]


def _readme_python_result_paths() -> list:
    """Every ``results[...][...]`` lookup in the README's Python quick start."""
    section = _readme_section("### Python", "### MCP Server")
    code = "".join(re.findall(r"```python\n(.*?)```", section, re.S))
    return [
        tuple(re.findall(r"\[['\"]([A-Za-z_]+)['\"]\]", chain))
        for chain in re.findall(r"results((?:\[['\"][A-Za-z_]+['\"]\])+)", code)
    ]


def test_readme_python_quickstart_reads_keys_a_real_run_returns() -> None:
    """The quick start printed results['blocking']['candidates_found'] until
    a7a16b1, a key run() has never returned, so the first thing a reader ran
    raised KeyError. The docstring was no guide either: it still lists a
    'blocks_found' key that run() does not produce. So this runs the real
    pipeline, on the README's own config, against the strict database fake
    (the wire is the only thing faked) and looks each documented key up."""
    from test_wiring_conformance import FakeDatabase

    from entity_resolution import ConfigurableERPipeline

    paths = _readme_python_result_paths()
    assert paths, "the README Python quick start should read at least one result key"

    full = [b for b in _YAML_BLOCKS if "entity_type:" in b and "clustering:" in b]
    assert full, "the README should carry a full pipeline config to run"
    config = ERPipelineConfig.from_dict(yaml.safe_load(full[0]))
    results = ConfigurableERPipeline(db=FakeDatabase(), config=config).run()

    for path in paths:
        node = results
        for key in path:
            assert isinstance(node, dict) and key in node, (
                f"README reads results{''.join(f'[{k!r}]' for k in path)}, "
                f"but run() returns no {key!r} there"
            )
            node = node[key]


def _registered_mcp_tools() -> set:
    pytest.importorskip("mcp")
    from entity_resolution.mcp import server

    return {tool.name for tool in asyncio.run(server.mcp.list_tools())}


def test_readme_mcp_tool_count_matches_registry() -> None:
    counts = {int(n) for n in re.findall(r"(?:exposes|Exposes) (\d+) tools", README)}
    assert counts == {len(_registered_mcp_tools())}


def test_readme_mcp_tool_tables_match_registry() -> None:
    section = _readme_section("### MCP Tools", "#### Resources")
    tables = section.split("The `recommend_resolution_strategy` tool evaluates")[0]
    documented = set(re.findall(r"^\| `([a-z_]+)` \|", tables, re.M))
    assert documented == _registered_mcp_tools()


def test_readme_blocking_table_matches_what_config_and_library_offer() -> None:
    # The table once listed seven strategies, omitted two that config accepts
    # (graph_embedding) or the library exports (hybrid), and did not say which
    # could be selected from configuration at all.
    import entity_resolution.strategies as strategies
    from entity_resolution.config.er_config import BlockingConfig

    section = _readme_section("### Blocking Strategies", "### Clustering Backends")
    rows = re.findall(r"^\| \*\*[^|]+\*\* \| ([^|]+) \|", section, re.M)
    config_names = {m for cell in rows for m in re.findall(r"^`([a-z0-9_]+)`$", cell.strip())}
    library_only = {m for cell in rows for m in re.findall(r"library only: `(\w+)`", cell)}
    assert config_names == set(BlockingConfig.VALID_STRATEGIES)
    exported = {n for n in dir(strategies) if n.endswith("BlockingStrategy") and n != "BlockingStrategy"}
    exported.add("ShardParallelBlockingStrategy")  # exported from the package root, lazily
    assert library_only <= exported
    reachable = {
        "exact": "CollectBlockingStrategy", "bm25": "BM25BlockingStrategy",
        "vector": "VectorBlockingStrategy", "lsh": "LSHBlockingStrategy",
        "graph_embedding": "GraphEmbeddingBlockingStrategy",
    }
    assert library_only | set(reachable.values()) == exported, "a strategy class is missing from the table"


def test_readme_backend_table_matches_valid_backends() -> None:
    section = _readme_section("### Clustering Backends", "#### GAE Clustering")
    documented = set(re.findall(r"^\| `([a-z_]+)` \|", section, re.M))
    assert documented == set(ClusteringConfig.VALID_BACKENDS) - {"auto"}


_CLI_LINES = [
    line.strip()
    for block in re.findall(r"```bash\n(.*?)```", README, re.S)
    for line in block.splitlines()
    if line.strip().startswith("arango-er ")
]


def test_readme_documents_cli_commands() -> None:
    assert len(_CLI_LINES) >= 4


@pytest.mark.parametrize("line", _CLI_LINES)
def test_readme_cli_commands_parse(line: str) -> None:
    import click

    from entity_resolution.cli import main

    name, *args = shlex.split(line, comments=True)[1:]
    with click.Context(main) as ctx:
        command = main.get_command(ctx, name)
        assert command is not None, f"no such subcommand: {name}"
        command.make_context(name, list(args), parent=ctx)  # raises on a bad flag


def test_readme_ui_command_sets_the_ui_port() -> None:
    import click

    from entity_resolution.cli import main

    (line,) = [c for c in _CLI_LINES if c.startswith("arango-er ui ")]
    _, name, *args = shlex.split(line, comments=True)
    with click.Context(main) as ctx:
        params = main.get_command(ctx, name).make_context(name, args, parent=ctx).params
    documented_port = int(re.search(r"--(?:serve-)?port (\d+)", line).group(1))
    assert params["serve_port"] == documented_port and params.get("port") is None


def _tracked_markdown():
    out = subprocess.run(
        ["git", "ls-files", "*.md"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    return [f for f in out if "/archive/" not in f and not f.startswith("ui/node_modules/")]


def test_relative_links_resolve() -> None:
    link = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
    broken = []
    for rel in _tracked_markdown():
        path = REPO_ROOT / rel
        text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8", errors="ignore"), flags=re.S)
        for target in link.findall(text):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
                continue
            file_part = target.split("#", 1)[0]
            if file_part and not (path.parent / file_part).exists():
                broken.append(f"{rel} -> {target}")
    assert not broken, "broken relative links:\n" + "\n".join(broken)


# --- Every live document, not only the README -------------------------------
#
# The checks above kept the README honest while docs/ drifted for nine months:
# guides called constructors with arguments that never existed, documented a
# Foxx service that v3 removed, and set config keys the loader ignores. These
# apply the same idea to every tracked document. Text after a "Historical
# document" note is exempt, so a superseded plan is marked, not maintained.

_HISTORICAL = "> **Historical document"
_NOT_LIVE = ("docs/archive/", "docs/testing/", "research/", ".claude/", "CHANGELOG.md")


def _live_docs() -> dict:
    docs = {}
    for rel in _tracked_markdown():
        if rel.startswith(_NOT_LIVE):
            continue
        text = (REPO_ROOT / rel).read_text(encoding="utf-8").split(_HISTORICAL, 1)[0]
        docs[rel] = text
    return docs


_LIVE_DOCS = _live_docs()


def _blocks(text: str, *languages: str):
    """(line number, body) of each fenced block in one of ``languages``."""
    for match in re.finditer(r"^```(\w*)[^\n]*\n(.*?)^```", text, re.S | re.M):
        if match.group(1).lower() in languages:
            yield text[: match.start(2)].count("\n") + 1, match.group(2)


def _docs_with(*languages: str) -> list:
    return [rel for rel, text in _LIVE_DOCS.items() if any(True for _ in _blocks(text, *languages))]


def _import_name(module: str, name: str):
    try:
        return getattr(importlib.import_module(module), name)
    except AttributeError:
        return importlib.import_module(f"{module}.{name}")


def _has_attribute(cls: type, name: str) -> bool:
    """A class attribute, or one its (or a parent's) methods assign on self."""
    if hasattr(cls, name):
        return True
    return any(
        re.search(rf"self\.{name}\b", inspect.getsource(c))
        for c in cls.__mro__
        if c.__module__.startswith("entity_resolution")
    )


def _binding_error(target, call: ast.Call, bound: bool):
    """Why ``call`` does not fit ``target``'s signature, or None."""
    if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
        return None
    if any(isinstance(a, ast.Constant) and a.value is ... for a in call.args):
        return None  # Strategy(...) in prose is an ellipsis, not an argument
    args = [None] * (len(call.args) + bound)
    try:
        inspect.signature(target).bind(*args, **{k.arg: None for k in call.keywords})
    except TypeError as exc:
        return str(exc)
    return None


def _python_problems(text: str) -> list:
    """Names, attributes and calls in a document's Python that the library lacks.

    Imports and assignments carry over from one block to the next, as they do
    for someone reading down the page.
    """
    problems, names, instances = [], {}, {}
    for line, body in _blocks(text, "python", "py"):
        try:
            tree = ast.parse(body)
        except SyntaxError as exc:
            problems.append(f"line {line + (exc.lineno or 1) - 1}: {exc.msg}")
            continue
        nodes = sorted(
            (n for n in ast.walk(tree) if hasattr(n, "lineno")), key=lambda n: (n.lineno, n.col_offset)
        )
        for node in nodes:
            at = f"line {line + node.lineno - 1}"
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("entity_resolution"):
                for alias in node.names:
                    try:
                        names[alias.asname or alias.name] = _import_name(node.module, alias.name)
                    except ImportError:
                        problems.append(f"{at}: cannot import {alias.name} from {node.module}")
            elif isinstance(node, ast.Assign):
                call = node.value
                made = isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and names.get(call.func.id)
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        instances.pop(target.id, None)
                        if inspect.isclass(made):
                            instances[target.id] = made
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                owner = instances.get(node.value.id) or names.get(node.value.id)
                if inspect.isclass(owner) and not _has_attribute(owner, node.attr):
                    problems.append(f"{at}: {owner.__name__} has no {node.attr!r}")
            elif isinstance(node, ast.Call):
                func, target, bound = node.func, None, False
                if isinstance(func, ast.Name):
                    target = names.get(func.id)
                elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                    cls = instances.get(func.value.id)
                    owner = cls or names.get(func.value.id)
                    if inspect.isclass(owner):
                        target = getattr(owner, func.attr, None)
                        static = inspect.getattr_static(owner, func.attr, None)
                        bound = bool(cls) and inspect.isfunction(static)
                error = _binding_error(target, node, bound) if callable(target) else None
                if error:
                    problems.append(f"{at}: {ast.unparse(func)}(): {error}")
    return problems


def test_live_docs_are_actually_being_checked() -> None:
    # A gate that silently matches nothing would pass for ever.
    assert len(_docs_with("python", "py")) >= 10
    assert len(_docs_with("yaml")) >= 8
    assert len(_LIVE_DOCS["docs/guides/QUICK_START.md"]) > 1000


def test_docs_checker_reports_each_kind_of_drift() -> None:
    fence = "```"
    text = f"""{fence}python
from entity_resolution import VectorBlockingStrategy, NoSuchThing
strategy = VectorBlockingStrategy(db, "companies", field="name")
strategy.sweep()
{fence}
{fence}python
strategy.generate_candidates(limit=3)
{fence}
"""
    problems = "\n".join(_python_problems(text))
    assert "cannot import NoSuchThing" in problems
    assert "unexpected keyword argument 'field'" in problems
    assert "has no 'sweep'" in problems
    assert "unexpected keyword argument 'limit'" in problems


@pytest.mark.parametrize("rel", _docs_with("python", "py"))
def test_live_doc_python_matches_the_library(rel: str) -> None:
    problems = _python_problems(_LIVE_DOCS[rel])
    assert not problems, f"{rel}:\n" + "\n".join(problems)


def _cli_lines(text: str) -> list:
    lines = []
    for start, body in _blocks(text, "bash", "sh", "shell"):
        for offset, line in enumerate(body.replace("\\\n", "  ").splitlines()):
            match = re.match(r"\s*(?:\w+=\S+\s+)*arango-er\s+(.*)", line)
            if match:
                lines.append((start + offset, re.split(r"\s[|>&]", match.group(1))[0]))
    return lines


@pytest.mark.parametrize("rel", [r for r, t in _LIVE_DOCS.items() if _cli_lines(t)])
def test_live_doc_cli_commands_parse(rel: str) -> None:
    import click

    from entity_resolution.cli import main

    problems = []
    for line, command_line in _cli_lines(_LIVE_DOCS[rel]):
        name, *args = shlex.split(command_line, comments=True) or ["--help"]
        if name.startswith("-"):
            continue
        with click.Context(main) as ctx:
            command = main.get_command(ctx, name)
            if command is None:
                problems.append(f"line {line}: no such subcommand {name}")
                continue
            try:
                command.make_context(name, args, parent=ctx)
            except click.exceptions.Exit:
                pass  # --help
            except click.BadParameter as exc:
                # The reader supplies config.yaml; every other complaint is ours.
                if "does not exist" not in exc.message:
                    problems.append(f"line {line}: {name}: {exc.message}")
            except click.UsageError as exc:
                problems.append(f"line {line}: {name}: {exc.message}")
    assert not problems, f"{rel}:\n" + "\n".join(problems)


_CONFIG_SECTIONS = {
    "entity_resolution", "blocking", "similarity", "clustering", "embedding", "active_learning", "edges",
}


def _config_problems(document: str) -> list:
    """What the real loader and validator object to in one YAML example."""
    parsed = yaml.safe_load(document)
    if not isinstance(parsed, dict) or not _CONFIG_SECTIONS & set(parsed):
        return []
    body = parsed.get("entity_resolution", parsed)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        config = ERPipelineConfig.from_dict({"entity_resolution": _as_pipeline_dict(parsed)})
    problems = [str(w.message) for w in caught if "nothing reads" in str(w.message)]
    if "collection_name" in body:
        problems += config.validate()
    elif config.embedding is not None:
        problems += config.embedding.validate()
    return problems


@pytest.mark.parametrize("rel", _docs_with("yaml", "yml"))
def test_live_doc_yaml_is_config_the_loader_accepts(rel: str) -> None:
    problems = [
        f"line {line}: {problem}"
        for line, body in _blocks(_LIVE_DOCS[rel], "yaml", "yml")
        for problem in _config_problems(body)
    ]
    assert not problems, f"{rel}:\n" + "\n".join(problems)


def test_example_config_file_is_accepted() -> None:
    # It set four sections nothing reads, and a deprecated strategy, for months.
    example = REPO_ROOT / "config" / "er_config.example.yaml"
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert ERPipelineConfig.from_yaml(example).validate() == []


def test_live_docs_name_files_that_exist() -> None:
    path = re.compile(r"`((?:src|scripts|examples|tests|docs|config|ci|ui)/[\w./-]+\.\w+)(?::\d+)?`")
    missing = [
        f"{rel}: {name}"
        for rel, text in _LIVE_DOCS.items()
        for name in path.findall(text)
        # Some tables give paths inside the package.
        if not (REPO_ROOT / name).exists() and not (REPO_ROOT / "src/entity_resolution" / name).exists()
    ]
    assert not missing, "\n".join(missing)


def _api_reference_table(start: str, end: str) -> set:
    section = _LIVE_DOCS["docs/api/API_REFERENCE.md"].split(start, 1)[1].split(end, 1)[0]
    return set(re.findall(r"^\| `([a-z_-]+)` \|", section, re.M))


def test_api_reference_lists_every_cli_command() -> None:
    from entity_resolution.cli import main

    assert _api_reference_table("## CLI Reference", "\n### ") == set(main.commands)


def test_api_reference_lists_every_mcp_tool() -> None:
    assert _api_reference_table("### Tools", "\n### ") == _registered_mcp_tools()


def test_guides_do_not_carry_a_version_stamp() -> None:
    # "Version: 3.5.1" headers outlived ten releases. A guide describes the
    # version it ships with; check_version_consistency.py owns the few places
    # that state the number. BENCHMARKS.md is exempt: its version says what was
    # measured, and must not move without a new run.
    stamp = re.compile(r"^\*\*Version:\*\*\s*v?\d|for `?v\d+\.\d+\.\d+`?\.$", re.M)
    stamped = [
        rel
        for rel, text in _LIVE_DOCS.items()
        if rel.startswith(("docs/", "config/")) and rel != "docs/BENCHMARKS.md" and stamp.search(text)
    ]
    assert not stamped, f"remove the version stamp from: {stamped}"


def test_version_is_consistent_everywhere_it_is_stated() -> None:
    # The same gate `make check-version` runs, exercised in the unit suite so
    # widening the sources list cannot silently stop them being read.
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "check_version_consistency", REPO_ROOT / "scripts" / "check_version_consistency.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    versions = module.collect_versions()
    assert "ui/openapi.json info.version" in versions
    assert None not in versions.values(), versions
    assert len(set(versions.values())) == 1, versions


def test_runtime_version_reports_the_declared_version() -> None:
    # The gate above reads the __version__ *string*; what users see came from a
    # second copy (VERSION_INFO) that stayed at 3.8.0 for three releases. Ask
    # the running objects instead: the package attribute and the CLI.
    from click.testing import CliRunner

    import entity_resolution
    from entity_resolution.cli import main
    from entity_resolution.utils import constants

    assert entity_resolution.__version__ == constants.__version__
    out = CliRunner().invoke(main, ["--version"]).output
    assert constants.__version__ in out.split(), out


def test_committed_openapi_matches_the_app() -> None:
    # CI's ui-contract job enforces this too, but it failed on every run for
    # weeks over a stale version string and a check that is always red is not
    # read. In the unit run, the same drift fails the suite people do read.
    pytest.importorskip("fastapi")
    import importlib.util
    import json

    spec = importlib.util.spec_from_file_location("export_openapi", REPO_ROOT / "scripts" / "export_openapi.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    committed = json.loads((REPO_ROOT / "ui" / "openapi.json").read_text(encoding="utf-8"))
    assert module.build_openapi() == committed, "run `make ui-types` and commit the result"
