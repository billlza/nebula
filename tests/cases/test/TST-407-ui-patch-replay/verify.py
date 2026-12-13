"""Apply each preview patch independently and compare the complete semantic tree."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path

PROGRAM = """module main
import ui::headless
import std::json
import std::result

fn decoded_patch(before: String, after: String) -> Result<Json, String> {
  let a = parse(before)?
  let b = parse(after)?
  return patch(a, b)
}

fn show_patch(before: String, after: String) -> Void {
  match decoded_patch(before, after) {
    Ok(result) => { print(stringify(result)) }
    Err(message) => { print(message) }
  }
}

fn check_model(before: FastPreviewTree, after: FastPreviewTree, kind: String, number: Int, code: Int) -> String {
  let fast = fast_patch(before, after)
  let plan = fast_patch_plan(before, after)
  let a = typed_view_model_from_fast(before)
  let b = typed_view_model_from_fast(after)
  let typed = typed_patch_plan(a, b)
  if fast.kind != kind || plan.kind_code != number || typed.kind_code != number ||
     typed_patch_kind_code(a, b) != number || typed_patch_code(a, b) != code ||
     fast_patch_code(before, after) != code {
    return "wrong kind"
  }
  if number == 1 {
    if fast.value != after.input_value || fast.prop != "value" || fast.node_id != "0.0.1" ||
       plan.value != after.input_value || typed.value != after.input_value {
      return "wrong prop"
    }
  } else {
    if plan.value != "" || typed.value != "" || fast.value != "" {
      return "unexpected value"
    }
  }
  return "model-ok"
}

fn check_trees() -> Void {
"""


def node(component: str, **props: object) -> dict:
    return {
        "schema": "nebula-ui.tree.v1",
        "component": component,
        "props": props,
        "children": [],
    }


def encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def tree_cases():
    tree = node("Window", title="A")
    field = node("Input", value="old", action="edit", accessibility_label="Search")
    tree["children"] = [field, node("Button", text="Apply", action="send")]
    yield tree, tree, "noop"
    changed = copy.deepcopy(tree)
    changed["children"][0]["props"]["value"] = 'new "🪐"\\old'
    yield tree, changed, "props"
    yield field, changed["children"][0], "props"
    deep = node("Window", title="old")
    column = node("Column", spacing=12)
    column["children"] = [node("Text", text="old"), field]
    deep["children"] = [column]
    edited = copy.deepcopy(deep)
    edited["children"][0]["children"][1]["props"]["value"] = ""
    yield deep, edited, "props"
    mixed_layout = copy.deepcopy(edited)
    mixed_layout["children"][0]["props"]["spacing"] = 24
    yield deep, mixed_layout, "replace-root"
    for target, patch_key in [
        (None, "title"),
        (0, "action"),
        (0, "accessibility_label"),
        (1, "text"),
        (1, "action"),
        (1, "extra"),
    ]:
        mixed = copy.deepcopy(changed)
        part = mixed if target is None else mixed["children"][target]
        part["props"][patch_key] = "updated"
        yield tree, mixed, "replace-root"
    two = copy.deepcopy(tree)
    two["children"].append(copy.deepcopy(field))
    both = copy.deepcopy(changed)
    both["children"].append(copy.deepcopy(changed["children"][0]))
    yield two, both, "replace-root"
    other = copy.deepcopy(two)
    other["children"][2]["props"]["value"] = "second"
    yield two, other, "replace-root"
    before = copy.deepcopy(tree)
    del before["children"][0]["props"]["value"]
    yield before, changed, "replace-root"
    yield changed, before, "replace-root"
    many = copy.deepcopy(tree)
    many["children"][0]["props"] = {
        **{str(i): "old" for i in range(12)},
        **field["props"],
    }
    many_next = copy.deepcopy(many)
    many_next["children"][0]["props"]["value"] = "change"
    yield many, many_next, "props"
    yield tree, both, "replace-root"
    invalid = copy.deepcopy(changed)
    invalid["children"][1]["props"]["action"] = ""
    for a, b in [(tree, invalid), (invalid, tree), (invalid, invalid)]:
        yield a, b, "Button node requires non-empty action string"


def applied(tree: dict, patch: dict) -> dict:
    result = copy.deepcopy(tree)
    for op in patch["ops"]:
        if op["op"] == "replace-root" and op["node_id"] == "0":
            result = op["value"]
        elif op["op"] == "replace-prop" and op["prop"] == "value":
            item = result
            path = op["node_id"].split(".")
            if path[0] != "0":
                raise AssertionError("patch targets unknown root")
            for child in path[1:]:
                item = item["children"][int(child)]
            item["props"][op["prop"]] = op["value"]
        else:
            raise AssertionError(f"unknown patch operation {op!r}")
    return result


def main() -> None:
    repo = Path(os.environ["NEBULA_REPO_ROOT"])
    binary = os.environ["NEBULA_BINARY"]
    root = Path("work/patches")
    app = root / "app"
    (app / "src").mkdir(parents=True)
    shutil.copytree(repo / "official/nebula-ui", root / "ui")
    (app / "nebula.toml").write_text(
        """schema_version = 1
[package]
name = "patch-test"
version = "0.1.0"
entry = "src/main.nb"
src_dir = "src"
[dependencies]
ui = { path = "../ui" }
""",
        encoding="utf-8",
    )
    text = PROGRAM
    trees = list(tree_cases())
    for index, (before, after, _) in enumerate(trees):
        if index == 10:
            text += "  check_more_trees()\n}\nfn check_more_trees() -> Void {\n"
        text += f"  show_patch({encode(encode(before))}, {encode(encode(after))})\n"
    text += "}\nfn check_models() -> Void {\n"
    args = ["Title", "Text", "old", "edit", "Name", "Go", "submit", 12]
    text += f"  let original = FastPreviewTree({', '.join(map(encode, args))})\n"
    models = []
    for change in [None, 2, 0, 1, 3, 4, 5, 6, 7]:
        for mix in [False] if change in (None, 2) else [False, True]:
            values = args.copy()
            if mix:
                values[2] = "edited"
            if change is not None:
                values[change] = 24 if change == 7 else "updated"
            kind, number, code = (
                ("noop", 0, 0)
                if change is None
                else (("props", 1, 111) if change == 2 else ("replace-root", 2, 200))
            )
            if len(models) == 8:
                text += "  check_other_models(original)\n}\nfn check_other_models(original: FastPreviewTree) -> Void {\n"
            text += f'  print(check_model(original, FastPreviewTree({", ".join(map(encode, values))}), "{kind}", {number}, {code}))\n'
            models.append((change, mix))
    text += "}\nfn main() -> Int {\n  check_trees()\n  check_models()\n  return 0\n}\n"
    (app / "src/main.nb").write_text(text, encoding="utf-8")
    for cmd in ("update", "check", "build"):
        extra = ["--out-dir", str(root / "out")] if cmd == "build" else []
        phase = subprocess.run(
            [binary, cmd, app, *extra],
            check=False,
            capture_output=True,
            text=True,
            timeout=300,
        )
        if phase.returncode or "warning:" in phase.stdout + phase.stderr:
            raise AssertionError(
                f"{cmd} returned {phase.returncode}: {phase.stdout}{phase.stderr}"
            )
    out = root / "out/main.out"
    result = subprocess.run(
        [str(out.resolve())],
        check=True,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
    )
    lines = result.stdout.splitlines()
    if len(lines) != len(trees) + len(models) or result.stderr:
        raise AssertionError(f"unexpected program output {result!r}")
    failures = []
    for index, (before, after, expected) in enumerate(trees):
        line = lines[index]
        if expected not in {"noop", "props", "replace-root"}:
            if line != expected:
                failures.append((index, expected, line[:65]))
            continue
        patch = json.loads(line)
        if (
            patch["schema"] != "nebula-ui.patch.v1"
            or patch["kind"] != expected
            or len(patch["ops"]) != (0 if expected == "noop" else 1)
            or applied(before, patch) != after
        ):
            failures.append((index, expected, patch["kind"]))
    for case, reply in zip(models, lines[len(trees) :], strict=True):
        if reply != "model-ok":
            failures.append((case, reply))
    if failures:
        raise AssertionError(f"incorrect UI patches: {failures!r}")
    print("ui-patch-replay-ok")


if __name__ == "__main__":
    main()
