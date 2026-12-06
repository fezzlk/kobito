import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from plane_credentials import env_credential

HELPER = Path(__file__).resolve().parents[1] / "scripts" / "plane_credentials.py"
KEY = "plane_api_" + "x" * 30


def test_env_credential_accepts_single_line_key():
    assert env_credential({"PLANE_API_KEY": KEY}) == KEY


def test_env_credential_rejects_missing_or_malformed_values():
    assert env_credential({}) is None
    assert env_credential({"PLANE_API_KEY": ""}) is None
    assert env_credential({"PLANE_API_KEY": "short"}) is None
    assert env_credential({"PLANE_API_KEY": KEY + "\nextra"}) is None
    assert env_credential({"PLANE_API_KEY": "x" * 4097}) is None


def test_get_prints_injected_key_without_keychain():
    # A minimal environment like a non-interactive SSH session.
    result = subprocess.run([sys.executable, str(HELPER), "get", "--account", "any"],
                            env={"PATH": "/usr/bin:/bin", "PLANE_API_KEY": KEY},
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0
    assert result.stdout == KEY
