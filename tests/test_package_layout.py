"""agents/ 하위 패키지 방향 (#94): core는 다른 하위 패키지를 import하지 않는다."""
import ast
from pathlib import Path

AGENTS = Path(__file__).resolve().parents[1] / "agents"
OTHERS = ("agents.conversation", "agents.pipeline", "agents.safety", "agents.llm")


def _imports(path: Path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            yield node.module
        elif isinstance(node, ast.Import):
            yield from (a.name for a in node.names)


def test_core_does_not_import_other_subpackages():
    bad = [(f.name, m) for f in (AGENTS / "core").glob("*.py") for m in _imports(f) if m.startswith(OTHERS)]
    assert bad == []


def test_no_module_left_at_agents_root():
    assert sorted(f.name for f in AGENTS.glob("*.py")) == ["__init__.py", "chat_main.py"]
