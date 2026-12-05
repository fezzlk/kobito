"""Explicit Plane routing and a deterministic, credential-helper-backed priority client."""
import json
import re
import ssl
import subprocess
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
KEY = re.compile(r"[A-Z][A-Z0-9]*-[0-9]+\Z")
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]*\Z")
PRIORITIES = {1: "urgent", 2: "high", 3: "medium", 4: "low"}


def provider(config):
    return config.get("tracker", {}).get("provider", "linear")


def parse_url(value):
    """Known UI URLs only. Never use a URL supplied by a Slack message as an API endpoint."""
    try:
        u = urlsplit(value or "")
        if u.scheme != "https" or u.username or u.password or u.port not in (None, 443):
            return None
    except ValueError:
        return None
    parts = u.path.strip("/").split("/")
    if u.hostname == "app.plane.so" and len(parts) >= 3 and SLUG.fullmatch(parts[0]):
        if parts[1] == "browse" and KEY.fullmatch(parts[2]):
            return {"provider": "plane", "workspace": parts[0], "identifier": parts[2]}
        if len(parts) >= 5 and parts[1] == "projects" and UUID.fullmatch(parts[2]):
            if parts[3] == "modules" and UUID.fullmatch(parts[4]):
                return {"provider": "plane", "workspace": parts[0], "project_id": parts[2], "module_id": parts[4]}
    if u.hostname == "linear.app" and len(parts) >= 3 and parts[1] == "issue" and KEY.fullmatch(parts[2]):
        return {"provider": "linear", "identifier": parts[2]}
    return None


def module_url(route, module_id):
    if not UUID.fullmatch(module_id or ""):
        raise ValueError("an explicit Plane Module UUID is required")
    return f"https://app.plane.so/{route['workspace']}/projects/{route['project_id']}/modules/{module_id}/"


def validate_config(config):
    if provider(config) not in ("linear", "plane"):
        raise ValueError("unknown tracker provider")
    if provider(config) != "plane":
        return
    route = config["tracker"]
    if not SLUG.fullmatch(route.get("workspace", "")) or not UUID.fullmatch(route.get("project_id", "")):
        raise ValueError("explicit Plane workspace and Project UUID are required")
    command = route.get("credential_command")
    if (not isinstance(command, list) or not command or
            any(not isinstance(x, str) or not x for x in command) or not Path(command[0]).is_absolute()):
        raise ValueError("Plane credential_command must be an argument array with an absolute executable")
    if any(k in route for k in ("api_key", "token", "authorization")):
        raise ValueError("credentials must not be stored in tracker configuration")
    modules = set()
    for project in config.get("projects", []):
        module = project.get("plane_module_id")
        if module:
            if not UUID.fullmatch(module) or module in modules:
                raise ValueError("invalid or duplicate Plane Module binding")
            modules.add(module)
        elif project.get("work_enabled"):
            raise ValueError("background work requires a verified Plane Module")


def aliases(config):
    path = config.get("tracker", {}).get("aliases_file")
    if not path:
        return []
    data = json.loads(Path(path).expanduser().read_text())
    route = config["tracker"]
    if (data.get("version") != 1 or data.get("workspace") != route["workspace"] or
            data.get("project_id") != route["project_id"]):
        raise ValueError("migration aliases belong to another Plane scope")
    entries = data.get("issues", [])
    for field in ("linear_id", "linear_uuid", "issue_id", "identifier"):
        values = [entry[field] for entry in entries]
        if len(set(values)) != len(values):
            raise ValueError("migration aliases must be one-to-one")
    return entries


def legacy_ref(config, value, scope_id=None):
    parsed = parse_url(value)
    key = parsed["identifier"] if parsed else value
    matches = [x for x in aliases(config) if key in (x["linear_id"], x["linear_uuid"], x["issue_id"], x["identifier"])]
    if len(matches) != 1:
        raise ValueError("legacy issue has no verified Plane mapping")
    ref = matches[0]
    if scope_id is not None and ref.get("scope_id") != scope_id:
        raise ValueError("issue belongs to another assigned Module")
    return ref


def priority_ref(config, issue):
    """Pin the target when rendering buttons, before any click is accepted."""
    route = config["tracker"]
    parsed = parse_url(issue.get("url"))
    if parsed and parsed["provider"] == "linear":
        ref = legacy_ref(config, issue["id"])
        if parsed["identifier"] != ref["linear_id"] or issue.get("identifier") != ref["linear_id"]:
            raise ValueError("legacy priority identity does not match")
    else:
        if issue.get("project_id") != route["project_id"]:
            raise ValueError("priority issue must include the configured Plane Project UUID")
        if not UUID.fullmatch(str(issue.get("id", ""))) or not KEY.fullmatch(str(issue.get("identifier", ""))):
            raise ValueError("Plane work item UUID and identifier are required")
        if parsed and (parsed.get("workspace") != route["workspace"] or parsed.get("identifier") != issue["identifier"]):
            raise ValueError("priority issue URL does not match its Plane identity")
        ref = {"issue_id": issue["id"], "identifier": issue["identifier"]}
    return {**ref, "provider": "plane", "workspace": route["workspace"], "project_id": route["project_id"]}


def notification_keys(config, project, item):
    if not item.get("project_id") and not item.get("work_id"):
        # A global digest may link many Modules; it is not an issue thread.
        return []
    keys = []
    for value in (item.get("related_links") or []) + [item.get("work_id")]:
        if not value:
            continue
        parsed = parse_url(value)
        if parsed and parsed["provider"] == "plane":
            if parsed.get("workspace") != config["tracker"]["workspace"]:
                raise ValueError("notification belongs to another Plane workspace")
            key = parsed.get("identifier")
            if key:
                keys.append(key)
                matched = [x for x in aliases(config) if x["identifier"] == key]
                if matched:
                    if item.get("project_id") and matched[0].get("scope_id") != project["id"]:
                        raise ValueError("issue belongs to another assigned Module")
                    keys.append(matched[0]["linear_id"])
        elif (parsed and parsed["provider"] == "linear") or str(value).startswith("FEZ-"):
            ref = legacy_ref(config, value, project["id"] if item.get("project_id") else None)
            keys.extend([ref["identifier"], ref["linear_id"]])
        elif not parsed and KEY.fullmatch(str(value)):
            keys.append(value)
            matched = [x for x in aliases(config) if x["identifier"] == value]
            if matched:
                if item.get("project_id") and matched[0].get("scope_id") != project["id"]:
                    raise ValueError("issue belongs to another assigned Module")
                keys.append(matched[0]["linear_id"])
    return list(dict.fromkeys(keys))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def credential(route):
    try:
        result = subprocess.run(route["credential_command"], stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=10, check=False)
        value = result.stdout.decode().strip()
    except Exception:
        raise ValueError("Plane credential helper is unavailable") from None
    if result.returncode or not value or len(value) > 4096 or "\n" in value or "\r" in value:
        raise ValueError("Plane credential helper did not return a credential")
    return value


def set_priority(config, ref, priority):
    validate_config(config)
    route = config["tracker"]
    if (priority not in PRIORITIES or ref.get("provider") != "plane" or
            ref.get("workspace") != route["workspace"] or ref.get("project_id") != route["project_id"] or
            not UUID.fullmatch(ref.get("issue_id", ""))):
        raise ValueError("priority target does not match the configured Plane scope")
    key = credential(route)
    endpoint = (f"https://api.plane.so/api/v2/workspaces/{route['workspace']}/projects/"
                f"{route['project_id']}/work-items/{ref['issue_id']}/")

    def request(method="GET", body=None):
        req = urllib.request.Request(endpoint, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"X-Api-Key": key, "Content-Type": "application/json"})
        try:
            ca = "/etc/ssl/cert.pem"
            context = ssl.create_default_context(cafile=ca if Path(ca).exists() else None)
            with urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=context)).open(req, timeout=30) as response:
                data = json.load(response)
        except Exception:
            raise RuntimeError("Plane priority request failed; read the item before retrying") from None
        return data.get("data", data)

    def verify(item):
        if item.get("id") != ref["issue_id"] or item.get("project_id") != route["project_id"]:
            raise ValueError("Plane returned an unexpected work item")
        if item.get("identifier") != ref["identifier"]:
            raise ValueError("Plane work item identifier changed; refresh the buttons")
        if ref.get("linear_uuid") and (item.get("external_source", "").upper() != "LINEAR" or
                                        item.get("external_id") != ref["linear_uuid"]):
            raise ValueError("legacy alias no longer matches the Plane item")

    item = request()
    verify(item)
    target = PRIORITIES[priority]
    if item.get("priority") != target:
        request("PATCH", {"priority": target})
        item = request()
        verify(item)
    if item.get("priority") != target:
        raise RuntimeError("Plane did not confirm the priority update")
    return ref["identifier"]
