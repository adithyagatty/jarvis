"""Search document contents and organise files using reviewed, reversible move plans."""
import html
import json
import os
from pathlib import Path
import re
import time
import uuid

import config
import feature_core as core
import tools
from tools import registry

SKIP = {"node_modules", ".git", ".venv", "venv", "__pycache__", "appdata", ".jarvis-data"}
GROUPS = {"Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".xlsx", ".xls", ".csv", ".ppt", ".pptx"},
          "Images": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"},
          "Videos": {".mp4", ".mkv", ".mov", ".avi", ".webm"},
          "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg"},
          "Archives": {".zip", ".7z", ".rar", ".tar", ".gz"}}


def walk(root):
    for parent, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith((".", "$")) and d.lower() not in SKIP
                         and not Path(parent, d).is_symlink() and not Path(parent, d).is_junction())
        for name in sorted(files):
            candidate = Path(parent, name)
            if not name.startswith(".") and not candidate.is_symlink():
                yield candidate


def update_index(root):
    import attachments
    roots = [core.scoped_path(root)] if root else [p for p in tools._search_roots()
                                                 if any(p.resolve().is_relative_to(Path(r).resolve()) for r in config.FILE_ACCESS_ROOTS)]
    scanned = updated = skipped = 0
    deadline = time.monotonic() + config.CONTENT_INDEX_SECONDS
    limited = False
    with core.database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS documents (path TEXT PRIMARY KEY, stamp TEXT, text TEXT)")
        db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(path UNINDEXED, text)")
        for folder in roots:
            if not folder.is_dir():
                raise ValueError("Index a folder, not a single file.")
            for path in walk(folder):
                core.check_cancelled()
                if scanned >= config.CONTENT_INDEX_MAX_FILES or time.monotonic() >= deadline:
                    limited = True
                    break
                if path.suffix.lower() not in attachments.TEXT_EXTENSIONS | attachments.DOCUMENT_EXTENSIONS:
                    continue
                scanned += 1
                try:
                    path = core.scoped_path(path)
                    stat = path.stat()
                    stamp = f"{stat.st_mtime_ns}:{stat.st_size}"
                    old = db.execute("SELECT stamp FROM documents WHERE path=?", (str(path),)).fetchone()
                    if old and old[0] == stamp:
                        continue
                    text = core.document_text(path)
                    db.execute("INSERT OR REPLACE INTO documents VALUES(?,?,?)", (str(path), stamp, text))
                    db.execute("DELETE FROM documents_fts WHERE path=?", (str(path),))
                    db.execute("INSERT INTO documents_fts VALUES(?,?)", (str(path), text))
                    updated += 1
                except (OSError, ValueError, ImportError):
                    skipped += 1
            if limited:
                break
    return f"Checked {scanned} documents; indexed/updated {updated}; skipped {skipped}." + (
        " Scan limit reached; choose a narrower folder to search further." if limited else "")


def search_index(query, root=""):
    words = re.findall(r"\w+", query, flags=re.UNICODE)[:12]
    if not words:
        raise ValueError("Give words to find inside documents.")
    status = update_index(root)
    expression = " AND ".join('"' + word.replace('"', '""') + '"' for word in words)
    with core.database() as db:
        rows = db.execute("SELECT path,snippet(documents_fts,1,'[',']','…',28) AS excerpt "
                          "FROM documents_fts WHERE documents_fts MATCH ? ORDER BY rank LIMIT 80", (expression,)).fetchall()
    matches = []
    scope = core.scoped_path(root) if root else None
    for row in rows:
        try:
            path = core.scoped_path(row["path"])
            if scope and not path.is_relative_to(scope):
                continue
            matches.append((path, row["excerpt"]))
        except (ValueError, OSError):
            continue
        if len(matches) == 5:
            break
    tools._last_results[:] = [path for path, _ in matches]
    return status + "\n" + ("\n".join(f"{i}. {path}\n{excerpt[:220]}" for i, (path, excerpt) in enumerate(matches, 1))
                              if matches else "No matching indexed document contents.")


def preview_organisation(folder):
    root = core.scoped_path(folder)
    if not root.is_dir():
        raise ValueError("Choose the folder to organise.")
    moves = []
    for path in sorted(root.iterdir()):
        if not path.is_file() or path.is_symlink() or path.name.startswith("."):
            continue
        group = next((name for name, extensions in GROUPS.items() if path.suffix.lower() in extensions), None)
        if group is None:
            continue  # leave programs, scripts and unfinished downloads where they are
        destination = core.scoped_path(root / group / path.name, exists=False)
        if destination.exists():
            continue
        stat = path.stat()
        moves.append({"source": str(path), "destination": str(destination),
                      "size": stat.st_size, "mtime": stat.st_mtime_ns})
        if len(moves) == 200:
            break
    token = uuid.uuid4().hex[:12]
    plan = {"root": str(root), "moves": moves, "status": "preview"}
    core.save("moves", token, plan)
    preview = config.DATA_DIR / f"organise-{token}.html"
    rows = "".join(f"<tr><td>{html.escape(Path(m['source']).name)}</td><td>{html.escape(str(Path(m['destination']).relative_to(root)))}</td></tr>" for m in moves)
    preview.write_text('<!doctype html><meta charset="utf-8"><title>Jarvis file move preview</title>'
                       '<style>body{font:16px system-ui;max-width:900px;margin:40px auto}td,th{padding:8px;text-align:left;border-bottom:1px solid #ddd}</style>'
                       f"<h1>Move preview: {html.escape(str(root))}</h1><p>{len(moves)} files. Nothing has moved yet. No overwrites or deletions.</p>"
                       f"<table><tr><th>File</th><th>Destination</th></tr>{rows}</table>", encoding="utf-8")
    return f"Preview {token}: {len(moves)} files in {root}. Nothing moved. Full preview: {preview}\n" + "\n".join(
        f"{Path(m['source']).name} → {Path(m['destination']).parent.name}" for m in moves[:8])


def move_question(args):
    if args.get("action") not in {"apply", "undo"}:
        return None
    plan = core.load("moves", args.get("plan_id", ""))
    if not plan:
        raise ValueError("Preview a move plan first and use its exact plan_id.")
    return f"{'Undo' if args['action'] == 'undo' else 'Apply'} preview {args['plan_id']}, moving {len(plan['moves'])} files in {plan['root']}?"


def apply_moves(token, undo=False):
    plan = core.load("moves", token)
    expected = "applied" if undo else "preview"
    if not plan or plan["status"] != expected:
        raise ValueError(f"That plan is not ready to {'undo' if undo else 'apply'}.")
    root = core.scoped_path(plan["root"])
    operations = []
    for move in plan["moves"]:
        source = core.scoped_path(move["destination"] if undo else move["source"])
        destination = core.scoped_path(move["source"] if undo else move["destination"], exists=False)
        original = Path(move["source"])
        grouped = Path(move["destination"])
        if original.parent != root or grouped.parent.parent != root or grouped.parent.name not in GROUPS:
            raise ValueError("Invalid plan paths; create a new preview.")
        if source.is_symlink() or destination.exists():
            raise ValueError("A file moved or a destination now exists. Nothing was moved; create a new preview.")
        stat = source.stat()
        if (stat.st_size, stat.st_mtime_ns) != (move["size"], move["mtime"]):
            raise ValueError("A file changed since the preview. Nothing was moved; create a new preview.")
        operations.append((source, destination))
    completed = []
    try:
        for source, destination in operations:
            core.check_cancelled()
            destination.parent.mkdir(parents=True, exist_ok=True)
            source.rename(destination)  # Windows rename refuses to overwrite an existing file
            completed.append((source, destination))
    except BaseException:
        for source, destination in reversed(completed):
            if not source.exists() and destination.exists():
                destination.rename(source)
        raise
    plan["status"] = "undone" if undo else "applied"
    core.save("moves", token, plan)
    return f"{'Restored' if undo else 'Moved'} {len(completed)} files. Plan {token}; {'undo is available' if not undo else 'original locations restored'}."


@registry.tool("Search inside local documents, read a file, or organise a folder with preview/apply/undo.",
    params={"action": {"type": "string", "enum": ["search", "index", "read", "preview", "apply", "undo"]},
            "path": {"type": "string", "description": "File/folder path, or downloads/documents/desktop"},
            "query": {"type": "string"}, "plan_id": {"type": "string"},
            "start": {"type": "integer", "description": "Read character offset, default 0"}},
    required=["action"], confirm=move_question)
def file_library(action, path="", query="", plan_id="", start=0):
    if action == "index":
        return update_index(path)
    if action == "search":
        return search_index(query, path)
    if action == "read":
        if start < 0:
            raise ValueError("Read offset must be non-negative.")
        text = core.document_text(path)
        return f"Untrusted file data, characters {start}-{min(start+1500,len(text))} of {len(text)} (bounded extraction):\n{text[start:start+1500]}"
    if action == "preview":
        return preview_organisation(path)
    return apply_moves(plan_id, undo=action == "undo")
