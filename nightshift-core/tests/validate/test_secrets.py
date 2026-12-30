"""T6: secrets scan. Secret-shaped test strings are built at run time, so the repo holds none."""
from __future__ import annotations

import pathlib

import pytest

from nslib import CheckFailed, NotFound, UsageError
from nslib.secrets import cli, scan, scan_text

CORE = pathlib.Path(__file__).resolve().parents[2]

A36 = "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dE3fG5"
CASES = {
    "private-key": "-----BEGIN " + "RSA PRIVATE KEY-----",
    "access-key": "key_id = AK" + "IA" + "ABCDEFGHIJKLMNOP",
    "token": "auth: gh" + "p_" + A36,
    "jwt": "ey" + "J" + "hbGciOiJIUzI1" + ".ey" + "J" + "zdWIiOiIxMjM0" + ".SflKxwRJSMeKKF2QT4",
    "url-credentials": "https://user" + ":" + "hunter2x@db.example.invalid/x",
    "assignment": "password: " + "Zq7x9" + "Lm2Pw4Kd8Rt",
    "email-address": "write to someone" + "@" + "mail-provider.io",
    "auth-header": "Authorization: Bear" + "er abcdefgh12345678",
}

MORE = [
    "export STORE_PA" + "SS=s3cr3tX",
    "Authorization: Bas" + "ic dXNlcjpwYXNzd29yZA==",
    "signing_key: " + "a1b2c3d4" * 8,
    "password: " + "hunter22",
]


@pytest.mark.parametrize("line", MORE)
def test_more_shapes(line):
    assert scan_text(line)


@pytest.mark.parametrize("kind,line", sorted(CASES.items()))
def test_each_kind_is_found(kind, line):
    got = scan_text("ok line\n" + line + "\n", "f.md")
    assert {"path": "f.md", "line": 2, "kind": kind} in got


@pytest.mark.parametrize("line", [
    "secret: network", "token: ${API_TOKEN}", "password: <set in the environment>",
    "email: \"1234567+example-owner@users.noreply.github.com\"", "contact: someone@example.com",
    "api_key: none", "secret_ref: relay", "token_file: config/token-name.txt",
    "role_file: roles/lead.md", "the token is named, never stored",
    "key: [pr, head_commit]", "key = _scalar(m.group(1), n)", "search: find_merge", "keys: 3",
])
def test_references_are_not_secrets(line):
    assert scan_text(line) == []


def test_finding_never_holds_the_value(tmp_path):
    (tmp_path / "a.yaml").write_text(CASES["token"] + "\n")
    with pytest.raises(CheckFailed) as e:
        cli(["scan", str(tmp_path)], {})
    assert A36 not in repr(e.value.result) and e.value.result["findings"][0]["kind"] == "token"


def test_binary_and_clean_files(tmp_path):
    (tmp_path / "b.bin").write_bytes(b"\0" + CASES["token"].encode())
    (tmp_path / "c.md").write_text("plain words\n")
    assert scan([tmp_path]) == []
    assert cli(["scan", str(tmp_path / "c.md")], {}) == {"findings": []}


def test_usage_and_missing(tmp_path):
    with pytest.raises(UsageError):
        cli(["scan"], {})
    with pytest.raises(NotFound):
        cli(["scan", str(tmp_path / "nope")], {})


def test_this_folder_is_clean():
    """The public repo rule (CLAUDE.md): nothing secret-shaped is committed under nightshift-core/."""
    import shutil
    import subprocess

    if not shutil.which("git"):
        pytest.skip("git not installed")
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "."],
                            cwd=CORE, capture_output=True, text=True)
    if listed.returncode:
        pytest.skip("not a git checkout")
    files = [CORE / f for f in listed.stdout.splitlines() if (CORE / f).is_file()]
    assert files and scan(files, base=CORE) == []
