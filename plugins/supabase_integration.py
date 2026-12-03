"""Supabase Management API plugin for JARVIS Mark LV.

Read-only project inspection and database queries. Credentials are stored in
config/api_keys.json through the existing per-plugin settings system.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from memory.config_manager import get_plugin_config

_NAMESPACE = "supabase_integration"
_API = "https://api.supabase.com"
_TIMEOUT = 18

PLUGIN = {
    "name": "supabase_integration",
    "description": (
        "Inspect Supabase projects, project status and public database tables, "
        "and run explicitly requested read-only SELECT queries. Use this plugin "
        "for Supabase infrastructure and database inspection, not Vercel deployments. "
        "It cannot modify schemas, rows, settings, or project configuration."
    ),
    "tier": "extra",
    "brief": "Inspect Supabase projects, public tables, and run read-only SQL queries.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "One of: list_projects, project_details, list_tables, query."},
            "project_ref": {"type": "STRING", "description": "Supabase project reference, usually a 20-character ID."},
            "sql": {"type": "STRING", "description": "A single read-only SELECT statement. No semicolons or write operations."},
            "limit": {"type": "INTEGER", "description": "Maximum rows to show, from 1 to 100. Defaults to 25."},
        },
        "required": ["action"],
    },
}

PLUGIN_SETTINGS = {
    "namespace": _NAMESPACE,
    "title": "SUPABASE CONNECTION",
    "fields": [
        {"key": "access_token", "label": "Supabase Personal Access Token", "type": "password",
         "placeholder": "sbp_..."},
    ],
    "action": {"label": "TEST SUPABASE CONNECTION", "run": lambda values: test_connection(values)},
}


def _token() -> str:
    return str(get_plugin_config(_NAMESPACE).get("access_token") or "").strip()


def _request(method: str, path: str, payload: dict | None = None):
    token = _token()
    if not token:
        raise RuntimeError("Add your Supabase Personal Access Token in Settings → Plugin Settings.")
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        _API + path, data=data, method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "JARVIS-Supabase-Plugin",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as response:
            raw = response.read(2_000_000)
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read(1200).decode("utf-8", errors="replace")
        try:
            body = json.loads(detail)
            detail = str(body.get("message") or body.get("error_description") or body.get("error") or detail)
        except Exception:
            pass
        if exc.code in (401, 403):
            raise RuntimeError("Supabase rejected the token or it lacks permission. Check the token in Plugin Settings.") from None
        raise RuntimeError(f"Supabase API returned HTTP {exc.code}: {detail[:300]}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Could not reach Supabase: {exc}") from None
    except json.JSONDecodeError:
        raise RuntimeError("Supabase returned an invalid JSON response.") from None


def _project_ref(value) -> str:
    ref = str(value or "").strip()
    if not re.fullmatch(r"[a-z0-9]{20}", ref):
        raise ValueError("Provide a valid 20-character Supabase project reference.")
    return ref


def _limit(value) -> int:
    try:
        return max(1, min(100, int(value or 25)))
    except (TypeError, ValueError):
        return 25


def _read_only_sql(value) -> str:
    sql = str(value or "").strip()
    if not sql or len(sql) > 5000:
        raise ValueError("Provide one SQL SELECT statement (maximum 5,000 characters).")
    if not re.match(r"(?is)^select\b", sql):
        raise ValueError("Only SELECT statements are allowed.")
    if ";" in sql or "--" in sql or "/*" in sql or "*/" in sql:
        raise ValueError("Only one plain SELECT statement is allowed; comments and semicolons are blocked.")
    blocked = re.compile(
        r"(?is)\b(insert|update|delete|merge|upsert|drop|alter|create|truncate|grant|revoke|"
        r"execute|call|copy|into|vacuum|analyze|refresh|lock|set|reset|listen|notify|"
        r"for\s+update|for\s+share)\b"
    )
    if blocked.search(sql):
        raise ValueError("This query contains a blocked write or administrative operation.")
    dangerous = re.compile(
        r"(?is)\b(pg_sleep|pg_read_file|pg_read_binary_file|pg_ls_dir|lo_import|lo_export|"
        r"dblink|nextval|setval|set_config|pg_terminate_backend|pg_cancel_backend)\s*\("
    )
    if dangerous.search(sql):
        raise ValueError("This query uses a restricted database function.")
    return sql


def test_connection(values: dict):
    token = str((values or {}).get("access_token") or "").strip()
    if not token:
        return False, "Enter a Supabase Personal Access Token first."
    req = urllib.request.Request(
        _API + "/v1/projects",
        headers={"Authorization": "Bearer " + token, "Accept": "application/json",
                 "User-Agent": "JARVIS-Supabase-Plugin"},
    )
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as response:
            projects = json.loads(response.read(1_000_000).decode("utf-8"))
        return True, f"Connected — {len(projects) if isinstance(projects, list) else 0} project(s) visible. Press SAVE to keep the token."
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return False, "Supabase rejected this token. Check that it is valid and has project access."
        return False, f"Supabase returned HTTP {exc.code}."
    except Exception as exc:
        return False, f"Connection failed: {exc}"


def _show(player, title: str, value) -> None:
    if player:
        try:
            rendered = value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False)
            player.show_content(title, rendered[:24000])
        except Exception:
            pass


def run(parameters: dict, player=None, session_memory=None) -> str:
    p = parameters or {}
    action = str(p.get("action") or "").strip().lower()
    try:
        if action == "list_projects":
            projects = _request("GET", "/v1/projects")
            rows = [
                {"name": x.get("name"), "ref": x.get("id"), "region": x.get("region"),
                 "status": x.get("status"), "created_at": x.get("created_at")}
                for x in (projects if isinstance(projects, list) else [])
            ]
            _show(player, "SUPABASE / PROJECTS", rows)
            return f"Sir, I found {len(rows)} Supabase project(s). Their details are on the JARVIS display."

        ref = _project_ref(p.get("project_ref"))
        if action == "project_details":
            data = _request("GET", "/v1/projects/" + urllib.parse.quote(ref, safe=""))
            _show(player, "SUPABASE / PROJECT DETAILS", data)
            return f"Supabase project {data.get('name') or ref} details are on the display."
        if action == "list_tables":
            sql = (
                "select table_name from information_schema.tables "
                "where table_schema = 'public' and table_type = 'BASE TABLE' "
                "order by table_name"
            )
            result = _request("POST", f"/v1/projects/{ref}/database/query/read-only", {"query": sql})
            _show(player, "SUPABASE / PUBLIC TABLES", result)
            count = len(result) if isinstance(result, list) else 0
            return f"Sir, I found {count} public table row(s). The table list is on the display."
        if action == "query":
            sql = _read_only_sql(p.get("sql"))
            result = _request("POST", f"/v1/projects/{ref}/database/query/read-only", {"query": sql})
            if isinstance(result, list):
                result = result[:_limit(p.get("limit"))]
            _show(player, "SUPABASE / READ-ONLY QUERY", result)
            count = len(result) if isinstance(result, list) else 1
            return f"Supabase query completed. I returned {count} result row(s) on the display."
        return "Sir, choose list_projects, project_details, list_tables, or query."
    except Exception as exc:
        message = str(exc)
        if player:
            try:
                player.write_log("SUPABASE: " + message)
            except Exception:
                pass
        return f"Sir, Supabase integration: {message}"
