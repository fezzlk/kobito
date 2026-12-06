"""macOS Keychain helper and one-use loopback setup. Never pass a key in argv."""
import argparse
import ctypes as C
import http.server
import json
import os
import secrets
import ssl
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from tracker import NoRedirect, validate_config

SERVICE = b"fezzlk.kobito.plane"


class Keychain:
    def __init__(self):
        if sys.platform != "darwin":
            raise ValueError("macOS Keychain is required")
        self.api = C.CDLL("/System/Library/Frameworks/Security.framework/Security")
        u, ptr, string = C.c_uint32, C.c_void_p, C.c_char_p
        self.api.SecKeychainSetUserInteractionAllowed.argtypes = [C.c_ubyte]
        self.api.SecKeychainSetUserInteractionAllowed.restype = C.c_int32
        # No surprise authentication UI in the background. A locked or denied
        # keychain fails; this does not change the item's access controls.
        self.api.SecKeychainSetUserInteractionAllowed(0)
        self.api.SecKeychainAddGenericPassword.argtypes = [ptr, u, string, u, string, u, ptr, C.POINTER(ptr)]
        self.api.SecKeychainAddGenericPassword.restype = C.c_int32
        self.api.SecKeychainFindGenericPassword.argtypes = [ptr, u, string, u, string, C.POINTER(u), C.POINTER(ptr), C.POINTER(ptr)]
        self.api.SecKeychainFindGenericPassword.restype = C.c_int32
        self.api.SecKeychainItemFreeContent.argtypes = [ptr, ptr]
        self.api.SecKeychainItemFreeContent.restype = C.c_int32

    def get(self, account):
        account = account.encode()
        size, data = C.c_uint32(), C.c_void_p()
        status = self.api.SecKeychainFindGenericPassword(None, len(SERVICE), SERVICE, len(account), account,
                                                        C.byref(size), C.byref(data), None)
        if status:
            raise ValueError("Plane Keychain credential unavailable; unlock or authorize it locally")
        try:
            return C.string_at(data, size.value).decode()
        finally:
            self.api.SecKeychainItemFreeContent(None, data)

    def add(self, account, value):
        account, value = account.encode(), value.encode()
        status = self.api.SecKeychainAddGenericPassword(None, len(SERVICE), SERVICE, len(account), account,
                                                       len(value), value, None)
        if status == -25299:
            raise ValueError("credential already exists; do not overwrite it during setup")
        if status:
            raise ValueError("Plane credential could not be saved to Keychain")


def env_credential(environ=None):
    """Return a well-formed PLANE_API_KEY from the environment, else None."""
    value = (os.environ if environ is None else environ).get("PLANE_API_KEY", "")
    if 20 <= len(value) <= 4096 and "\n" not in value and "\r" not in value:
        return value
    return None


def verify_token(route, value):
    if not 20 <= len(value) <= 4096 or "\n" in value or "\r" in value:
        raise ValueError("invalid credential")
    endpoint = f"https://api.plane.so/api/v2/workspaces/{route['workspace']}/projects/{route['project_id']}/"
    request = urllib.request.Request(endpoint, headers={"X-Api-Key": value})
    ca = "/etc/ssl/cert.pem"
    context = ssl.create_default_context(cafile=ca if Path(ca).exists() else None)
    try:
        with urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=context)).open(request, timeout=30) as response:
            data = json.load(response)
        if data.get("data", data).get("id") != route["project_id"]:
            raise ValueError()
    except Exception:
        raise ValueError("credential did not verify the configured Plane Project") from None


def setup_server(route, save, verify=verify_token):
    """The caller starts this only for an authorized, named account setup."""
    path, result = "/setup/" + secrets.token_urlsafe(32), {}
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def headers_for(self, status, content_type="text/html; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()

        def do_GET(self):
            if self.path != path or self.headers.get("Host") != self.server.origin.split("://")[1]:
                self.headers_for(404)
                return
            self.headers_for(200)
            self.wfile.write(b'<!doctype html><meta charset="utf-8"><title>Plane credential setup</title>'
                b'<h1>Save the Plane token to macOS Keychain</h1><p>Account: ' + route["workspace"].encode() +
                b'</p><form method="post"><label>Plane API token <input type="password" name="token" '
                b'autocomplete="off" required></label><button>Save to Keychain</button></form>')

        def do_POST(self):
            if (self.path != path or self.headers.get("Origin") != self.server.origin or
                    self.headers.get("Host") != self.server.origin.split("://")[1] or result.get("saved")):
                self.headers_for(403)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size < 16384 or not self.headers.get("Content-Type", "").startswith("application/x-www-form-urlencoded"):
                    raise ValueError()
                values = urllib.parse.parse_qs(self.rfile.read(size).decode())
                value = values["token"][0].strip()
                verify(route, value)
                save(route["workspace"], value)
                result["saved"] = True
            except Exception:
                self.headers_for(400, "text/plain")
                self.wfile.write(b'Credential was not saved. Check the account or local Keychain access.')
                return
            self.headers_for(200, "text/plain")
            self.wfile.write(b'Credential saved to macOS Keychain. You can close this window.')

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    server.origin = "http://127.0.0.1:" + str(server.server_port)
    return server, path, result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    get = sub.add_parser("get")
    get.add_argument("--account", required=True)
    setup = sub.add_parser("setup")
    setup.add_argument("--config", required=True, type=Path)
    a = p.parse_args()
    try:
        if a.command == "get":
            injected = env_credential()
            if injected:
                # Non-interactive SSH runs cannot read the login Keychain, so
                # the gateway injects the key for that process only.
                sys.stdout.write(injected)
                return 0
        keychain = Keychain()
        if a.command == "get":
            # This command is for a subprocess pipe only, never a user-facing log.
            sys.stdout.write(keychain.get(a.account))
            return 0
        config = json.loads(a.config.read_text())
        validate_config(config)
        server, path, result = setup_server(config["tracker"], keychain.add)
        server.timeout = 1
        print(json.dumps({"setup_url": server.origin + path, "account": config["tracker"]["workspace"]}), flush=True)
        try:
            deadline = time.monotonic() + 600
            while not result.get("saved") and time.monotonic() < deadline:
                server.handle_request()
        finally:
            server.server_close()
        if not result.get("saved"):
            raise ValueError("credential setup timed out")
        print(json.dumps({"saved": True, "service": SERVICE.decode()}), flush=True)
        return 0
    except Exception as error:
        # No remote bodies, keys, subprocess output or request headers.
        print("Plane credential helper failed: " + type(error).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
