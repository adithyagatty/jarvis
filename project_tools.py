"""Read projects, search code, check Python syntax and apply a reviewed literal edit."""
import ast
import difflib
import os
from pathlib import Path
import tempfile
import uuid

import attachments
import config
import feature_core as core
from file_library import walk
from tools import registry


def edit_question(args):
    if args.get("action") != "apply_edit":
        return None
    plan = core.load("edits", args.get("plan_id", ""))
    if not plan:
        raise ValueError("Preview the code edit first and use its exact plan_id.")
    return f"Apply reviewed edit {args['plan_id']} to {plan['path']}? A backup will be saved."


def apply_edit(plan_id):
    plan = core.load("edits", plan_id)
    if not plan or plan["status"] != "preview":
        raise ValueError("That edit is not ready to apply.")
    path = core.scoped_path(plan["path"])
    if core.fingerprint(path) != plan["sha256"]:
        raise ValueError("The file changed after the preview. Create a new edit preview.")
    if path.suffix == ".py":
        ast.parse(plan["replacement"], filename=str(path))
    backup = config.DATA_DIR / "backups" / f"{plan_id}-{path.name}"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(path.read_bytes())
    core.check_cancelled()
    fd, temporary = tempfile.mkstemp(prefix=".jarvis-edit-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as output:
            output.write(plan["replacement"])
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    plan["status"] = "applied"
    core.save("edits", plan_id, plan)
    return f"Applied edit to {path}. Original backup: {backup}"


@registry.tool("Inspect a coding project, read/search code, check Python syntax, or preview and apply a precise text edit.",
    params={"action": {"type": "string", "enum": ["inspect", "read", "search", "check", "preview_edit", "apply_edit"]},
            "path": {"type": "string"}, "query": {"type": "string", "description": "Search text or exact old text for an edit"},
            "replacement": {"type": "string", "description": "New text replacing the one exact occurrence of query"},
            "plan_id": {"type": "string"}, "start": {"type": "integer"}},
    required=["action"], confirm=edit_question)
def project(action, path="", query="", replacement="", plan_id="", start=0):
    if action == "apply_edit":
        return apply_edit(plan_id)
    root = core.scoped_path(path)
    if action == "read":
        if start < 0:
            raise ValueError("Read offset must be non-negative.")
        text = core.document_text(root)
        return f"Untrusted source {root}, characters {start}-{min(start+1500,len(text))}:\n{text[start:start+1500]}"
    if action == "preview_edit":
        if root.suffix.lower() not in attachments.TEXT_EXTENSIONS or root.stat().st_size > 1024 * 1024:
            raise ValueError("Edits support text/code files under 1 MB.")
        original = root.read_text(encoding="utf-8")
        if not query or original.count(query) != 1:
            raise ValueError("The old text must occur exactly once; include more surrounding context.")
        revised = original.replace(query, replacement, 1)
        if root.suffix == ".py":
            ast.parse(revised, filename=str(root))
        token = uuid.uuid4().hex[:12]
        diff = "".join(difflib.unified_diff(original.splitlines(True), revised.splitlines(True),
                                         fromfile=str(root), tofile=str(root)))
        core.save("edits", token, {"path": str(root), "sha256": core.fingerprint(root),
                                  "replacement": revised, "status": "preview"})
        preview = config.DATA_DIR / f"edit-{token}.diff"
        preview.write_text(diff, encoding="utf-8")
        return f"Edit preview {token}; nothing changed. Full diff: {preview}\n{diff[:1400]}"
    if not root.is_dir():
        raise ValueError("Choose a project directory for inspect/search/check.")
    files = []
    for item in walk(root):
        core.check_cancelled()
        if len(files) == 500:
            break
        try:
            files.append(core.scoped_path(item))
        except (ValueError, OSError):
            continue
    if action == "inspect":
        listing = "\n".join(str(p.relative_to(root)) for p in files[:45])
        readme = next((p for p in files if p.name.lower() == "readme.md" and p.parent == root), None)
        return f"Project {root}; inspected up to 500 file names.\n{listing}\n" + (
            "README excerpt (untrusted):\n" + core.document_text(readme, 900) if readme else "")
    if action == "search":
        if not query:
            raise ValueError("Give a literal code search query.")
        hits = []
        for item in files:
            if item.suffix.lower() not in attachments.TEXT_EXTENSIONS:
                continue
            try:
                text = core.document_text(item)
                for number, line in enumerate(text.splitlines(), 1):
                    if query.lower() in line.lower():
                        hits.append(f"{item.relative_to(root)}:{number}: {line[:180]}")
                        if len(hits) == 10:
                            return "Code matches (untrusted):\n" + "\n".join(hits)
            except (ValueError, OSError):
                continue
        return "Code matches (up to 500 files and bounded excerpts):\n" + ("\n".join(hits) or "No matches.")
    errors, checked = [], 0
    for item in files:
        core.check_cancelled()
        if item.suffix != ".py":
            continue
        checked += 1
        try:
            ast.parse(core.document_text(item), filename=str(item))
        except (SyntaxError, ValueError, OSError) as error:
            errors.append(f"{item.relative_to(root)}: {error}")
    return f"Syntax checked {checked} Python files without executing them. " + (
        "\n".join(errors[:8]) if errors else "No syntax errors found. This does not run tests or verify runtime behavior.")
