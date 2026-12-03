"""Vercel project and deployment inspection plugin for JARVIS Mark LV.

Read-only project, deployment and build-event inspection. Credentials are
stored in config/api_keys.json using JARVIS's existing plugin settings system.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from memory.config_manager import get_plugin_config

_NAMESPACE = "vercel_integration"
_API = "https://api.vercel.com"
_TIMEOUT = 18

PLUGIN = {
    "name": "vercel_integration",
    "description": (
        "Inspect Vercel projects, recent deployments, deployment details and build "
        "events/logs. Use this plugin for Vercel hosting and deployment diagnostics, "
        "not Supabase database operations. This plugin is read-only and does not "
        "create, cancel, promote, or redeploy deployments."
    ),
    "tier": "extra",
    "brief": "Inspect Vercel projects, deployments and build logs.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "One of: list_projects, list_deployments, deployment_details, deployment_logs."},
            "project_id": {"type": "STRING", "description": "Optional Vercel project ID or slug."},
            "deployment_id": {"type": "STRING", "description": "Vercel deployment ID (uid) or deployment URL."},
            "limit": {"type": "INTEGER", "description": "Maximum results, from 1 to 50. Defaults to 15."},
        },
        "required": ["action"],
    },
}

PLUGIN_SETTINGS = {
    "namespace": _NAMESPACE,
    "title": "VERCEL CONNECTION",
    "fields": [
        {"key": "token", "label": "Vercel Access Token", "type": "password",
         "placeholder": "Paste a Vercel access token"},
    ],
    "action": {"label": "TEST VERCEL CONNECTION", "run": lambda values: test_connection(values)},
}


def _token() -> str:
    return str(get_plugin_config(_NAMESPACE).get("token") or "").strip()


def _request(path: str):
    token = _token()
    if not token:
        raise RuntimeError("Add your Vercel Access Token in Settings → Plugin Settings.")
    req = urllib.request.Request(
        _API + path,
        headers={"Authorization": "Bearer " + token, "Accept": "application/json",
                 "User-Agent": "JARVIS-Vercel-Plugin"},
    )
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as response:
            raw = response.read(2_000_000)
            return json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read(1200).decode("utf-8", errors="replace")
        try:
            body = json.loads(detail)
            detail = str(body.get("error", {}).get("message") or body.get("message") or detail)
        except Exception:
            pass
        if exc.code in (401, 403):
            raise RuntimeError("Vercel rejected the token or it lacks permission. Check the token in Plugin Settings.") from None
        raise RuntimeError(f"Vercel API returned HTTP {exc.code}: {detail[:300]}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Could not reach Vercel: {exc}") from None
    except json.JSONDecodeError:
        raise RuntimeError("Vercel returned an invalid JSON response.") from None


def _limit(value) -> int:
    try:
        return max(1, min(50, int(value or 15)))
    except (TypeError, ValueError):
        return 15


def _safe_id(value, label: str) -> str:
    raw = str(value or "").strip()
    if not raw or len(raw) > 200 or any(ch in raw for ch in "\r\n"):
        raise ValueError(f"Provide a valid {label}.")
    return raw


def test_connection(values: dict):
    token = str((values or {}).get("token") or "").strip()
    if not token:
        return False, "Enter a Vercel Access Token first."
    req = urllib.request.Request(
        _API + "/v9/projects?limit=1",
        headers={"Authorization": "Bearer " + token, "Accept": "application/json",
                 "User-Agent": "JARVIS-Vercel-Plugin"},
    )
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as response:
            data = json.loads(response.read(1_000_000).decode("utf-8"))
        return True, f"Connected — Vercel returned {len(data.get('projects') or [])} project sample(s). Press SAVE to keep the token."
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return False, "Vercel rejected this token. Check that it is valid and has project access."
        return False, f"Vercel returned HTTP {exc.code}."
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
    limit = _limit(p.get("limit"))
    try:
        if action == "list_projects":
            data = _request(f"/v9/projects?limit={limit}")
            rows = [
                {"name": x.get("name"), "id": x.get("id"), "framework": x.get("framework"),
                 "latest_deployments": x.get("targets", {}).get("production", {}).get("url")}
                for x in (data.get("projects") or [])
            ]
            _show(player, "VERCEL / PROJECTS", rows)
            return f"Sir, I found {len(rows)} Vercel project(s). Their details are on the JARVIS display."

        if action == "list_deployments":
            params = {"limit": str(limit)}
            if p.get("project_id"):
                params["projectId"] = _safe_id(p.get("project_id"), "Vercel project ID")
            data = _request("/v6/deployments?" + urllib.parse.urlencode(params))
            rows = [
                {"id": x.get("uid"), "name": x.get("name"), "state": x.get("state"),
                 "target": x.get("target"), "url": x.get("url"),
                 "created_at": x.get("createdAt")}
                for x in (data.get("deployments") or [])
            ]
            _show(player, "VERCEL / RECENT DEPLOYMENTS", rows)
            return f"Sir, I found {len(rows)} recent deployment(s). Their status and URLs are on the display."

        deployment_id = _safe_id(p.get("deployment_id"), "Vercel deployment ID")
        encoded = urllib.parse.quote(deployment_id, safe="")
        if action == "deployment_details":
            data = _request(f"/v13/deployments/{encoded}")
            _show(player, "VERCEL / DEPLOYMENT DETAILS", data)
            return "Vercel deployment details are on the JARVIS display."
        if action == "deployment_logs":
            data = _request(f"/v3/deployments/{encoded}/events?limit={limit}&direction=backward")
            events = data if isinstance(data, list) else data.get("events", data)
            _show(player, "VERCEL / BUILD EVENTS", events)
            count = len(events) if isinstance(events, list) else 1
            return f"Sir, I retrieved {count} deployment event(s). The build output is on the display."
        return "Sir, choose list_projects, list_deployments, deployment_details, or deployment_logs."
    except Exception as exc:
        message = str(exc)
        if player:
            try:
                player.write_log("VERCEL: " + message)
            except Exception:
                pass
        return f"Sir, Vercel integration: {message}"
