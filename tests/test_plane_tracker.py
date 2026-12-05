import copy
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import tracker
from migrate_plane import migrate
from project_runtime import State
from test_project_slack import setup, with_default, priority_action, decision_item, capture_exec

PROJECT = "11111111-1111-4111-8111-111111111111"
MODULE = "22222222-2222-4222-8222-222222222222"
ITEM = "33333333-3333-4333-8333-333333333333"
OLD = "44444444-4444-4444-8444-444444444444"


def enable(runtime, tmp_path):
    path = tmp_path / "aliases.json"
    path.write_text(json.dumps({"version": 1, "workspace": "owner", "project_id": PROJECT, "issues": [
        {"linear_id": "FEZ-1", "linear_uuid": OLD, "issue_id": ITEM, "identifier": "LINTEST-1",
         "module_id": MODULE, "scope_id": "project-a"}]}))
    runtime.config["tracker"] = {"provider": "plane", "workspace": "owner", "project_id": PROJECT,
        "aliases_file": str(path), "credential_command": ["/usr/bin/false"]}
    runtime.config["projects"][0]["plane_module_id"] = MODULE
    runtime.config["projects"][1]["plane_module_id"] = "55555555-5555-4555-8555-555555555555"
    with_default(runtime)
    return runtime.config


def test_plane_route_and_keys_do_not_accept_lookalike_hosts_or_userinfo():
    good = f"https://app.plane.so/owner/projects/{PROJECT}/modules/{MODULE}/"
    assert tracker.parse_url(good)["module_id"] == MODULE
    for url in [good.replace("app.plane.so", "app.plane.so.evil.example"),
                good.replace("https://", "https://secret@"), good.replace("https://", "http://"),
                good.replace(PROJECT, "../x")]:
        assert tracker.parse_url(url) is None


def test_aliases_keep_existing_scope_and_reject_ambiguous_or_other_module(setup):
    runtime, _, tmp = setup
    cfg = enable(runtime, tmp)
    assert tracker.legacy_ref(cfg, "https://linear.app/owner/issue/FEZ-1/title", "project-a")["issue_id"] == ITEM
    with pytest.raises(ValueError, match="another assigned"):
        tracker.legacy_ref(cfg, "FEZ-1", "project-b")
    data = json.loads(Path(cfg["tracker"]["aliases_file"]).read_text())
    data["issues"].append(data["issues"][0])
    Path(cfg["tracker"]["aliases_file"]).write_text(json.dumps(data))
    with pytest.raises(ValueError, match="one-to-one"):
        tracker.legacy_ref(cfg, "FEZ-1")


def test_native_digest_is_pinned_to_the_configured_plane_project(setup):
    runtime, _, tmp = setup
    enable(runtime, tmp)
    issue = {"id": ITEM, "identifier": "LINTEST-1", "project_id": PROJECT, "title": "task"}
    with pytest.raises(ValueError):
        runtime.post_priority_digest([{**issue, "project_id": MODULE}])
    assert runtime.post_priority_digest([issue]) == 1
    updates = []
    runtime.plane = lambda cfg, ref, value: updates.append((ref["issue_id"], value)) or ref["identifier"]
    runtime.linear = lambda *args: pytest.fail("Plane click must never update Linear")
    assert runtime.accept_action(priority_action(runtime))
    assert not runtime.accept_action(priority_action(runtime))
    runtime.process_one()
    assert updates == [(ITEM, 2)]


def test_deployed_gateway_tool_list_adds_only_plane_for_assigned_work(setup, monkeypatch):
    runtime, _, tmp = setup
    enable(runtime, tmp)
    argv = ["claude", "-p", "work", "--allowedTools", "Bash,Read,mcp__linear__*", "--permission-mode", "default"]
    captured = capture_exec(runtime, tmp, monkeypatch, argv)
    assert captured["argv"][4] == "Bash,Read,mcp__linear__*,mcp__plane__*"
    assert captured["argv"][6] == "default"
    assert captured["env"]["KOBITO_PLANE_MODULE_ID"] == MODULE
    captured = capture_exec(runtime, tmp, monkeypatch, ["claude", "-p", "read"], mode="conversation")
    assert "mcp__plane__*" not in captured["argv"]
    assert "--strict-mcp-config" in captured["argv"]


def test_legacy_button_after_cutover_resolves_uuid_instead_of_writing_linear(setup):
    runtime, _, tmp = setup
    runtime.config["default_project_id"] = "project-a"
    runtime.post_priority_digest([{"id": OLD, "identifier": "FEZ-1", "title": "old", "url": "https://linear.app/owner/issue/FEZ-1"}])
    enable(runtime, tmp)
    updates = []
    runtime.linear = lambda *args: pytest.fail("cutover must not fall back to Linear")
    runtime.plane = lambda cfg, ref, value: updates.append(ref) or ref["identifier"]
    runtime.accept_action(priority_action(runtime))
    runtime.process_one()
    assert updates[0]["issue_id"] == ITEM and updates[0]["linear_uuid"] == OLD
    assert "LINTEST-1" in runtime.slack.posts[-1]["text"]


def test_native_button_cannot_cross_to_a_new_workspace_after_render(setup):
    runtime, _, tmp = setup
    enable(runtime, tmp)
    runtime.post_priority_digest([{"id": ITEM, "identifier": "LINTEST-1", "project_id": PROJECT}])
    saved = runtime.state.priority(priority_action(runtime)["actions"][0]["value"])
    ref = json.loads(saved["tracker_payload"])
    changed = copy.deepcopy(runtime.config)
    changed["tracker"]["workspace"] = "different"
    with pytest.raises(ValueError, match="configured Plane scope"):
        tracker.set_priority(changed, ref, 1)


def test_notification_reuses_old_issue_thread_without_changing_the_plan_digest(setup):
    runtime, _, tmp = setup
    old = {**decision_item(), "related_links": ["https://linear.app/owner/issue/FEZ-1"]}
    runtime.notify(old, "plan.yaml")
    enable(runtime, tmp)
    runtime.notify({**old, "type": "status_update", "body": "[verifying] testing",
                    "related_links": ["https://app.plane.so/owner/browse/LINTEST-1/"]}, "status.yaml")
    assert runtime.slack.posts[-1]["thread_ts"] == "100.000001"
    with runtime.state.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0] == 1


def test_other_module_legacy_notification_is_rejected_before_posting(setup):
    runtime, _, tmp = setup
    enable(runtime, tmp)
    with pytest.raises(ValueError):
        runtime.notify({**decision_item("project-b"), "related_links": ["https://linear.app/owner/issue/FEZ-1"]}, "wrong.yaml")
    assert not runtime.slack.posts


def test_bare_plane_identifier_reuses_alias_and_enforces_module_scope(setup):
    runtime, _, tmp = setup
    cfg = enable(runtime, tmp)
    item = {"project_id": "project-a", "work_id": "LINTEST-1"}
    assert tracker.notification_keys(cfg, cfg["projects"][0], item) == ["LINTEST-1", "FEZ-1"]
    with pytest.raises(ValueError, match="another assigned"):
        tracker.notification_keys(cfg, cfg["projects"][1], {**item, "project_id": "project-b"})


def test_legacy_priority_digest_rejects_conflicting_uuid_and_url(setup):
    runtime, _, tmp = setup
    cfg = enable(runtime, tmp)
    with pytest.raises(ValueError, match="identity does not match"):
        tracker.priority_ref(cfg, {"id": OLD, "identifier": "FEZ-1",
                                  "url": "https://linear.app/owner/issue/FEZ-2"})


def test_additive_priority_schema_keeps_old_tokens(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE priorities(token TEXT PRIMARY KEY,issue_id TEXT,identifier TEXT,channel TEXT,message TEXT)")
        db.execute("INSERT INTO priorities VALUES('token',?,'FEZ-1','CONE','1.1')", (OLD,))
    row = State(path).priority("token")
    assert row["issue_id"] == OLD and json.loads(row["tracker_payload"]) == {}


def test_migration_preserves_channels_and_work_enable_switches():
    cfg = {"projects": [{"id": OLD, "repo": "repo", "channel_id": "CONE", "enabled": True, "work_enabled": True},
                        {"id": "legacy", "repo": "old", "enabled": True, "work_enabled": False}]}
    mod = {"id": MODULE, "external_id": OLD, "external_source": "LINEAR"}
    changed, _, unmapped = migrate(cfg, "owner", PROJECT, [mod], [], "/aliases.json", ["/bin/false"])
    assert cfg["projects"][0].get("plane_module_id") is None
    assert changed["projects"][0]["id"] == OLD and changed["projects"][0]["channel_id"] == "CONE"
    assert changed["projects"][0]["work_enabled"] is True and unmapped == ["legacy"]
    cfg["projects"][1]["work_enabled"] = True
    with pytest.raises(ValueError, match="no Plane Module"):
        migrate(cfg, "owner", PROJECT, [mod], [], "/aliases.json", ["/bin/false"])


def test_plane_client_verifies_identity_and_writes_only_priority(setup, monkeypatch):
    runtime, _, tmp = setup
    cfg = enable(runtime, tmp)
    ref = tracker.priority_ref(cfg, {"id": ITEM, "identifier": "LINTEST-1", "project_id": PROJECT})
    monkeypatch.setattr(tracker, "credential", lambda r: "secret-test")
    calls = []
    current = {"id": ITEM, "identifier": "LINTEST-1", "project_id": PROJECT, "priority": "none"}
    class Opener:
        def open(self, req, timeout):
            assert req.full_url == f"https://api.plane.so/api/v2/workspaces/owner/projects/{PROJECT}/work-items/{ITEM}/"
            calls.append(req.get_method())
            if req.get_method() == "PATCH":
                assert json.loads(req.data) == {"priority": "high"}
                current["priority"] = "high"
            return io.BytesIO(json.dumps(current).encode())
    def opener(*handlers):
        assert isinstance(handlers[0], tracker.NoRedirect)
        assert handlers[0].redirect_request(None, None, 302, "", {}, "https://evil.example") is None
        return Opener()
    monkeypatch.setattr(tracker.urllib.request, "build_opener", opener)
    assert tracker.set_priority(cfg, ref, 2) == "LINTEST-1"
    assert calls == ["GET", "PATCH", "GET"]
    tracker.set_priority(cfg, ref, 2)
    assert calls == ["GET", "PATCH", "GET", "GET"]


def test_plane_client_will_not_write_when_api_returns_another_item(setup, monkeypatch):
    runtime, _, tmp = setup
    cfg = enable(runtime, tmp)
    ref = tracker.priority_ref(cfg, {"id": ITEM, "identifier": "LINTEST-1", "project_id": PROJECT})
    monkeypatch.setattr(tracker, "credential", lambda r: "secret-test")
    class Opener:
        def open(self, req, timeout):
            assert req.get_method() == "GET"
            return io.BytesIO(json.dumps({"id": OLD, "project_id": PROJECT, "identifier": "LINTEST-1"}).encode())
    monkeypatch.setattr(tracker.urllib.request, "build_opener", lambda *args: Opener())
    with pytest.raises(ValueError, match="unexpected work item"):
        tracker.set_priority(cfg, ref, 2)


def test_credential_setup_is_loopback_one_use_and_rejects_cross_origin():
    import threading
    import urllib.error
    import urllib.parse
    import urllib.request
    from plane_credentials import setup_server
    saved = []
    server, path, result = setup_server({"workspace": "owner", "project_id": PROJECT},
        lambda account, value: saved.append((account, value)), verify=lambda *args: None)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        assert server.server_address[0] == "127.0.0.1"
        url = server.origin + path
        body = urllib.parse.urlencode({"token": "not-real-credential-12345"}).encode()
        def post(origin):
            return urllib.request.urlopen(urllib.request.Request(url, data=body, headers={"Origin": origin}), timeout=3)
        with pytest.raises(urllib.error.HTTPError) as err:
            post("https://other.example")
        assert err.value.code == 403 and not saved
        with post(server.origin) as response:
            assert b"not-real-credential" not in response.read()
        assert saved == [("owner", "not-real-credential-12345")] and result["saved"]
        with pytest.raises(urllib.error.HTTPError) as err:
            post(server.origin)
        assert err.value.code == 403 and len(saved) == 1
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
