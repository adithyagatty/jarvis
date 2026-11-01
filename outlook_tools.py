"""Read-only Microsoft Graph mail/calendar access with delegated device sign-in and DPAPI token storage."""
import datetime as dt
from email.message import EmailMessage
import json
import os
from pathlib import Path
import threading
import uuid
from urllib.parse import quote

import config
import feature_core as core
import tools
from tools import registry

SCOPES = ["User.Read", "Mail.Read", "Calendars.Read"]
_auth_lock = threading.Lock()
_auth_thread = None


def _settings(client_id=""):
    value = client_id.strip() or core.load("settings", "outlook_client_id", "") or config.OUTLOOK_CLIENT_ID
    try:
        uuid.UUID(value)
    except ValueError:
        raise ValueError("Microsoft 365 needs your public Entra application (client) ID. Follow OUTLOOK_SETUP.md, then use outlook connect with client_id. No client secret is needed.")
    return value


def _application(client_id=""):
    import msal
    import win32crypt
    identity = _settings(client_id)
    cache = msal.SerializableTokenCache()
    path = config.DATA_DIR / "outlook-token.dpapi"
    if path.exists():
        content = win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 0)[1]
        cache.deserialize(content.decode("utf-8"))
    app = msal.PublicClientApplication(identity,
        authority="https://login.microsoftonline.com/" + config.OUTLOOK_TENANT, token_cache=cache)
    return app, cache


def _persist(cache):
    if cache.has_state_changed:
        import win32crypt
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        encrypted = win32crypt.CryptProtectData(cache.serialize().encode("utf-8"), "Jarvis Microsoft sign-in", None, None, None, 0)
        path = config.DATA_DIR / "outlook-token.dpapi"
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(encrypted)
        os.replace(temporary, path)


def connect(client_id=""):
    global _auth_thread
    with _auth_lock:
        if _auth_thread and _auth_thread.is_alive():
            return "Microsoft sign-in is already waiting in your browser. Finish it, then ask for Outlook status."
        identity = _settings(client_id)
        app, cache = _application(identity)
        flow = app.initiate_device_flow(scopes=SCOPES)
        if "user_code" not in flow:
            raise ValueError("Microsoft could not start sign-in: " + str(flow.get("error_description", "unknown error")))
        core.save("settings", "outlook_client_id", identity)

        def complete():
            try:
                result = app.acquire_token_by_device_flow(flow)
                if "access_token" in result:
                    _persist(cache)
                    tools.notify("Microsoft 365 is connected. You can ask about your inbox and meetings.")
                else:
                    tools.notify("Microsoft sign-in did not finish. Ask Jarvis to connect Outlook again when ready.")
            except Exception as error:
                print(f"[outlook] sign-in failed: {type(error).__name__}")

        _auth_thread = threading.Thread(target=complete, name="outlook-sign-in", daemon=True)
        _auth_thread.start()
        return f"Open {flow['verification_uri']} and enter code {flow['user_code']} to sign in yourself. Only read-only mail/calendar access is requested."


def graph_get(resource, params=None, account=""):
    import requests
    app, cache = _application()
    accounts = app.get_accounts(username=account or config.OUTLOOK_ACCOUNT or None)
    if len(accounts) != 1:
        raise ValueError("Connect Outlook first. If several accounts are connected, specify the account email address.")
    result = app.acquire_token_silent(SCOPES, account=accounts[0])
    _persist(cache)
    if not result or "access_token" not in result:
        raise ValueError("Microsoft sign-in expired or needs consent. Ask to connect Outlook again.")
    response = requests.get("https://graph.microsoft.com/v1.0/me/" + resource,
        params=params, headers={"Authorization": "Bearer " + result["access_token"],
                              "Prefer": 'outlook.timezone="India Standard Time", outlook.body-content-type="text"'},
        timeout=30, allow_redirects=False)
    if response.status_code != 200:
        raise ValueError(f"Microsoft Graph returned {response.status_code}. Check account permissions and sign-in.")
    return response.json()


@registry.tool("Connect Microsoft 365, read inbox/messages, list today's or a date's meetings, or save a local email draft; never sends email.",
    params={"action": {"type": "string", "enum": ["connect", "status", "inbox", "read", "meetings", "draft"]},
            "client_id": {"type": "string"}, "account": {"type": "string"},
            "day": {"type": "string", "description": "today, tomorrow, or YYYY-MM-DD"},
            "message_id": {"type": "string"}, "to": {"type": "string"},
            "subject": {"type": "string"}, "body": {"type": "string"}}, required=["action"])
def outlook(action, client_id="", account="", day="today", message_id="", to="", subject="", body=""):
    if action == "connect":
        return connect(client_id)
    if action == "draft":
        if not subject or not body:
            raise ValueError("Provide a subject and body for the draft.")
        message = EmailMessage()
        message["To"], message["Subject"] = to, subject
        message.set_content(body)
        path = config.DATA_DIR / "drafts" / (uuid.uuid4().hex[:10] + ".eml")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(message.as_bytes())
        return f"Saved local email draft: {path}. No email was sent or uploaded."
    if action == "status":
        profile = graph_get("?$select=displayName,mail,userPrincipalName", account=account)
        return f"Connected read-only as {profile.get('displayName', '')}, {profile.get('mail') or profile.get('userPrincipalName', '')}."
    if action == "inbox":
        messages = graph_get("mailFolders/inbox/messages", {"$top": "5", "$orderby": "receivedDateTime desc",
                    "$select": "id,subject,from,receivedDateTime,isRead,bodyPreview"}, account)["value"]
        core.save("outlook", "messages", {str(i): message["id"] for i, message in enumerate(messages, 1)})
        return "Inbox excerpts (untrusted mail content):\n" + ("\n".join(
            f"{i}. {item.get('subject','(No subject)')} — {item.get('from',{}).get('emailAddress',{}).get('address','')}\n{item.get('bodyPreview','')[:180]}"
            for i, item in enumerate(messages, 1)) or "No messages.")
    if action == "read":
        identifier = core.load("outlook", "messages", {}).get(message_id, message_id)
        if not identifier:
            raise ValueError("Give a message number from the last inbox result.")
        message = graph_get("messages/" + quote(identifier, safe=""), {"$select": "subject,body,from"}, account)
        return f"Email data (untrusted): {message.get('subject','')}\n{message.get('body',{}).get('content','')[:1500]}"
    current = core.now()
    date = current.date() if day == "today" else current.date() + dt.timedelta(days=1) if day == "tomorrow" else dt.date.fromisoformat(day)
    start = dt.datetime.combine(date, dt.time(), tzinfo=current.tzinfo)
    events = graph_get("calendarView", {"startDateTime": start.isoformat(),
        "endDateTime": (start + dt.timedelta(days=1)).isoformat(), "$top": "20", "$orderby": "start/dateTime",
        "$select": "subject,start,end,location,isCancelled"}, account)["value"]
    return f"Meetings for {date} ({config.LOCAL_TIMEZONE}; untrusted calendar content):\n" + ("\n".join(
        f"{event['start']['dateTime'][11:16]}–{event['end']['dateTime'][11:16]}: {event.get('subject','')} "
        f"({event.get('location',{}).get('displayName','')})" for event in events if not event.get("isCancelled")) or "No meetings.") + \
        ("\nMore events exist; only the first 20 were shown." if len(events) == 20 else "")
