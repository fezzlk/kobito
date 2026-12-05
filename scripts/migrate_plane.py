"""Render a reversible configuration migration from verified, non-secret exports. Never activate it."""
import argparse
import copy
import json
import os
from pathlib import Path

from tracker import UUID, KEY, module_url, validate_config


def migrate(config, workspace, project_id, modules, issues, aliases_path, credential_command):
    config = copy.deepcopy(config)
    if config.get("tracker", {}).get("provider") == "plane":
        raise ValueError("config is already migrated; review it instead of overwriting it")
    by_old, by_module = {}, {}
    for module in modules:
        old = module.get("external_id")
        if module.get("external_source", "").upper() != "LINEAR" or not UUID.fullmatch(old or ""):
            raise ValueError("Module must retain its verified Linear Project UUID")
        if old in by_old or module["id"] in by_module:
            raise ValueError("Module mapping is not one-to-one")
        by_old[old] = module
        by_module[module["id"]] = module
    route = {"provider": "plane", "workspace": workspace, "project_id": project_id,
             "aliases_file": str(aliases_path), "credential_command": credential_command}
    config["tracker"] = route
    unmapped = []
    for project in config["projects"]:
        module = by_old.get(project["id"])
        if not module:
            if project.get("work_enabled"):
                raise ValueError("active assigned project has no Plane Module")
            # Keep the conversation, ID, channel and paused state for the archived project.
            project["tracker_unavailable"] = True
            unmapped.append(project["id"])
            continue
        project["plane_module_id"] = module["id"]
        project["plane_url"] = module_url(route, module["id"])
    rows = []
    for issue in issues:
        if (not UUID.fullmatch(issue.get("linear_uuid", "")) or not UUID.fullmatch(issue.get("issue_id", "")) or
                not KEY.fullmatch(issue.get("linear_id", "")) or not KEY.fullmatch(issue.get("identifier", ""))):
            raise ValueError("invalid work item identity")
        module_id = issue.get("module_id")
        if module_id and module_id not in by_module:
            raise ValueError("work item belongs to an unknown Module")
        rows.append({**issue, "scope_id": by_module[module_id]["external_id"] if module_id else None})
    for field in ("linear_uuid", "linear_id", "issue_id", "identifier"):
        if len({row[field] for row in rows}) != len(rows):
            raise ValueError("work item aliases are not one-to-one")
    validate_config(config)
    aliases = {"version": 1, "workspace": workspace, "project_id": project_id, "issues": rows}
    config.pop("config_path", None)
    return config, aliases, unmapped


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("config", "modules", "issues", "output-config", "output-aliases"):
        p.add_argument("--" + flag, required=True, type=Path)
    p.add_argument("--workspace", required=True)
    p.add_argument("--project-id", required=True)
    p.add_argument("--credential-command", required=True, help="JSON argument array, no secrets")
    p.add_argument("--installed-aliases", required=True, type=Path)
    a = p.parse_args()
    config, aliases, unmapped = migrate(json.loads(a.config.read_text()), a.workspace, a.project_id,
        json.loads(a.modules.read_text()), json.loads(a.issues.read_text()), a.installed_aliases,
        json.loads(a.credential_command))
    for dest, data in ((a.output_config, config), (a.output_aliases, aliases)):
        with dest.open("x") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.chmod(dest, 0o600)
    print(json.dumps({"rendered": True, "activated": False, "projects": len(config["projects"]),
                      "mapped": len(config["projects"]) - len(unmapped), "unmapped": unmapped,
                      "work_enabled": [x["id"] for x in config["projects"] if x.get("work_enabled")]}))


if __name__ == "__main__":
    main()
