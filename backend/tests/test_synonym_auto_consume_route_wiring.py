"""Regression contract: both approved Kassa/Uitpakken flows use the same group rule."""
import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"


def _calls(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        (node.func.id if isinstance(node.func, ast.Name)
         else node.func.attr if isinstance(node.func, ast.Attribute) else None, node)
        for node in ast.walk(tree) if isinstance(node, ast.Call)
    ]


def _verify(path):
    names = [name for name, node in _calls(path)]
    assert "plan_confirmed_synonym_deduction" in names, path
    assert "apply_confirmed_synonym_deduction" in names, path
    assert "determine_auto_consume_decision" in names, path
    for name, call in _calls(path):
        if name == "determine_auto_consume_decision":
            assert any(k.arg == "purchase_date" for k in call.keywords), path
        if name == "apply_confirmed_synonym_deduction":
            assert any(k.arg == "create_auto_event" for k in call.keywords), path


def test_canonical_store_import_writes_group_events():
    _verify(APP / "main.py")


def test_locationless_store_import_writes_group_events():
    _verify(APP / "services" / "purchase_import_location_policy_patch.py")

def test_weighted_purchase_group_gate_allows_full_replacement_only():
    for path in (APP / "main.py", APP / "services" / "purchase_import_location_policy_patch.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        guards = [
            node.test for node in ast.walk(tree) if isinstance(node, ast.If)
            and any(isinstance(child, ast.Call) and
                    (getattr(child.func, "id", None) == "plan_confirmed_synonym_deduction"
                     or getattr(child.func, "attr", None) == "plan_confirmed_synonym_deduction")
                    for stmt in node.body for child in ast.walk(stmt))
            and "household_mode" in ast.unparse(node.test)
            and "ARTICLE_AUTO_CONSUME_ALL_EXISTING" in ast.unparse(node.test)
        ]
        assert len(guards) == 1, path
        guard = guards[0]
        assert isinstance(guard, ast.BoolOp) and isinstance(guard.op, ast.And)
        choice = guard.values[-1]
        assert isinstance(choice, ast.BoolOp) and isinstance(choice.op, ast.Or)
        assert "effective_mode" in ast.unparse(choice.values[0])
        assert "ARTICLE_AUTO_CONSUME_ALL_EXISTING" in ast.unparse(choice.values[0])
        assert " is None" in ast.unparse(choice.values[1])
