"""Shared local storage, bounded document reading, paths and local model helpers."""
from contextlib import contextmanager
from contextvars import ContextVar
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

import config

_cancelled = ContextVar("feature_cancelled", default=lambda: False)


@contextmanager
def request_context(cancelled):
    token = _cancelled.set(cancelled)
    try:
        yield
    finally:
        _cancelled.reset(token)


def check_cancelled():
    if _cancelled.get()():
        raise RuntimeError("Stopped by you; no further changes were made.")


def now():
    return dt.datetime.now(ZoneInfo(config.LOCAL_TIMEZONE))


@contextmanager
def database():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(config.DATA_DIR / "assistant.sqlite3", timeout=15)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("CREATE TABLE IF NOT EXISTS state (namespace TEXT, key TEXT, value TEXT, "
                           "updated TEXT, PRIMARY KEY(namespace,key))")
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def save(namespace, key, value):
    with database() as db:
        db.execute("INSERT INTO state VALUES(?,?,?,?) ON CONFLICT(namespace,key) DO UPDATE SET "
                   "value=excluded.value,updated=excluded.updated",
                   (namespace, str(key), json.dumps(value, ensure_ascii=False), now().isoformat()))


def load(namespace, key, default=None):
    with database() as db:
        row = db.execute("SELECT value FROM state WHERE namespace=? AND key=?", (namespace, str(key))).fetchone()
    return json.loads(row[0]) if row else default


def records(namespace):
    with database() as db:
        rows = db.execute("SELECT key,value FROM state WHERE namespace=? ORDER BY updated DESC", (namespace,)).fetchall()
    return {row[0]: json.loads(row[1]) for row in rows}


def forget(namespace, key):
    with database() as db:
        db.execute("DELETE FROM state WHERE namespace=? AND key=?", (namespace, str(key)))


def scoped_path(value, *, exists=True):
    aliases = {name: config.HOME / name.title() for name in ("desktop", "documents", "downloads")}
    raw = str(value).strip().strip('"')
    if not raw:
        raise ValueError("Give a file or folder path.")
    path = aliases.get(raw.lower(), Path(os.path.expandvars(raw)).expanduser()).resolve(strict=exists)
    roots = [Path(root).resolve() for root in config.FILE_ACCESS_ROOTS]
    if not any(path == root or path.is_relative_to(root) for root in roots):
        raise ValueError("That path is outside FILE_ACCESS_ROOTS in config.py. Add its project folder there first.")
    lowered = {part.lower() for part in path.parts}
    if lowered & {".git", ".ssh", ".aws", ".azure", ".jarvis-data", "appdata", "node_modules", ".venv", "venv"}:
        raise ValueError("This folder contains internal data or credentials and is excluded.")
    if path.name.lower().startswith(".env") or path.suffix.lower() in {".pem", ".key", ".pfx", ".p12", ".kdbx"}:
        raise ValueError("Credential files are excluded from assistant file access.")
    return path


def document_text(path, limit=None):
    import attachments
    path = scoped_path(path)
    if path.suffix.lower() not in attachments.TEXT_EXTENSIONS | attachments.DOCUMENT_EXTENSIONS:
        raise ValueError("Choose a text/code, PDF, DOCX or XLSX file.")
    if path.stat().st_size > config.MAX_ATTACHMENT_MB * 1024 * 1024:
        raise ValueError("The file exceeds the document size limit.")
    limit = limit or config.CONTENT_INDEX_MAX_CHARS
    result = ""
    for part in attachments._document_text(path):
        result += part[:max(0, limit - len(result))]
        if len(result) >= limit:
            break
    return result


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def local_json(system, content, schema):
    from ollama import Client
    from screen_tools import _is_local
    if not _is_local(config.OLLAMA_HOST):
        raise ValueError("Document and study analysis require a local Ollama endpoint.")
    check_cancelled()
    with Client(host=config.OLLAMA_HOST, timeout=config.AGENT_REQUEST_TIMEOUT,
                follow_redirects=False, trust_env=False) as client:
        kwargs = dict(model=config.MODEL, messages=[{"role": "system", "content": system},
                      {"role": "user", "content": content}], format=schema,
                      options={"num_ctx": config.CONTEXT_TOKENS, "temperature": 0.2, "num_predict": 600})
        if config.DISABLE_THINKING:
            kwargs["think"] = False
        try:
            response = client.chat(**kwargs)
        except Exception as error:
            if "think" not in kwargs or "think" not in str(error).lower():
                raise
            kwargs.pop("think")
            response = client.chat(**kwargs)
    check_cancelled()
    text = re.sub(r"<think>.*?</think>", "", response.message.content or "", flags=re.S)
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("The local model returned an invalid response.")
    return value
