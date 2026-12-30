"""Rules about the code itself, from the technical design."""
import ast
import pathlib

ROOT = pathlib.Path(__file__).parents[1]
LLM_PACKAGES = {"anthropic", "openai", "mistralai", "ollama", "litellm", "langchain", "transformers", "vllm"}
GATEWAY = pathlib.Path("workers/llm_gateway")


def imports(path: pathlib.Path) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.add(node.module.split(".")[0])
    return out


def python_files():
    for folder in ("core", "api", "storage", "workers", "db", "evaluation"):
        yield from (ROOT / folder).rglob("*.py")


def test_only_the_gateway_may_use_an_llm():
    bad = [str(f.relative_to(ROOT)) for f in python_files()
           if not f.relative_to(ROOT).is_relative_to(GATEWAY) and imports(f) & LLM_PACKAGES]
    assert bad == []


def test_core_stands_alone():
    files = list((ROOT / "core").rglob("*.py"))
    bad = [f.name for f in files if imports(f) & {"api", "workers", "db", "fastapi", "sqlalchemy", "psycopg", "httpx", "requests"}]
    assert files and bad == []


def test_no_floating_point_in_money_rules():
    tree = ast.parse((ROOT / "core/money_rules.py").read_text(encoding="utf-8"))
    money = [n for n in tree.body if getattr(n, "name", "") != "clean_samples_needed"]   # statistics, not money
    found = [n.lineno for top in money for n in ast.walk(top)
             if isinstance(n, ast.Constant) and isinstance(n.value, float) or isinstance(n, ast.Div)
             or isinstance(n, ast.Name) and n.id == "float"]
    assert found == []


def test_no_floating_point_in_the_proposal():
    tree = ast.parse((ROOT / "core/proposal.py").read_text(encoding="utf-8"))
    assert not [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, float) or isinstance(n, ast.Div)]


def test_no_api_key_in_the_code():
    files = [f for f in ROOT.rglob("*") if f.is_file() and f.suffix in {".py", ".ts", ".tsx", ".yaml", ".yml", ".md", ".toml", ".example", ".Dockerfile"}
             and not {"node_modules", ".venv", ".next"} & set(f.parts)]
    assert files and [str(f) for f in files if ("sk-" + "ant-") in f.read_text(encoding="utf-8")] == []
