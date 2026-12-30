"""Row locks must leave foreign-key checks free, or they deadlock with the audit lock.

`audit.record` holds one advisory lock until commit. Django also checks foreign keys at commit, with
`SELECT ... FOR KEY SHARE` on the referenced row. `FOR UPDATE` blocks that check: a transaction that holds the row and
waits for the audit lock then waits for the one that holds the audit lock, and the other way round.
`select_for_update(no_key=True)` still makes writers take turns, but does not block the check.
"""

import ast
from pathlib import Path

from django.apps import apps

CORE = Path(__file__).resolve().parents[2]


def referenced_models() -> set[str]:
    """Names of the models that a database foreign key points to."""
    return {
        field.related_model.__name__
        for model in apps.get_models(include_auto_created=True)
        for field in model._meta.concrete_fields
        if field.is_relation and getattr(field, "db_constraint", False) and isinstance(field.related_model, type)
    }


def blocking_locks(source: str, referenced: set[str]) -> list[int]:
    """Lines whose `select_for_update()` takes `FOR UPDATE` on a referenced row, directly or through a join."""
    tree = ast.parse(source)
    names = {
        alias.asname: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.asname
    }
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    lines = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Attribute) and node.attr == "select_for_update"):
            continue
        call = parents[node]
        keywords = {k.arg: k.value for k in call.keywords} if isinstance(call, ast.Call) else {}
        no_key = keywords.get("no_key")
        if isinstance(no_key, ast.Constant) and no_key.value is True:
            continue
        # The whole query chain: down to the model, and up over the calls that follow the lock.
        methods, below = set(), node.value
        while isinstance(below, ast.Call | ast.Attribute):
            if isinstance(below, ast.Attribute):
                methods.add(below.attr)
                below = below.value
            else:
                below = below.func
        above = parents[node]
        while isinstance(above, ast.Call | ast.Attribute):
            if isinstance(above, ast.Attribute):
                methods.add(above.attr)
            above = parents[above]
        model = below.id if isinstance(below, ast.Name) else ""
        joined = "select_related" in methods and "of" not in keywords
        if names.get(model, model) in referenced or joined:
            lines.append(node.end_lineno or node.lineno)
    return lines


def test_row_locks_do_not_block_foreign_key_checks() -> None:
    referenced = referenced_models()
    assert {"User", "PocSite", "Deal", "Contract"} <= referenced
    found = [
        f"{path.relative_to(CORE).as_posix()}:{line}"
        for path in sorted(CORE.rglob("*.py"))
        if "tests" not in path.parts
        for line in blocking_locks(path.read_text(encoding="utf-8"), referenced)
    ]
    assert not found, "use select_for_update(no_key=True) here:\n" + "\n".join(found)
