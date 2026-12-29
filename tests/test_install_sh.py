# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
"""
install.sh against a fake `curl` (no network): latest-release resolution, assets taken from the release tag,
SHA-256 verification of the AppImage and its failure modes.
"""

import hashlib
import os
import shutil
import stat
import subprocess
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
INSTALL_SH = os.path.join(ROOT, "packaging", "install.sh")
DEV_DIR = os.path.join(ROOT, "developers")

pytestmark = pytest.mark.skipif(sys.platform == "win32" or shutil.which("sh") is None, reason="POSIX sh needed")

# Minimal curl: the "server" is a directory tree, MOCK_LATEST_TAG answers /releases/latest,
# MOCK_SUMS tunes the SHA256SUMS answer
FAKE_CURL = r"""#!/bin/sh
out=""; fmt=""; fail=0; url=""
while [ $# -gt 0 ]; do
    case "$1" in
        -o) out="$2"; shift ;;
        -w) fmt="$2"; shift ;;
        --proto|--tlsv1.2) [ "$1" = "--proto" ] && shift ;;
        -*f*) case "$1" in -f*|-*f*) fail=1 ;; esac ;;
        https://*) url="$1" ;;
    esac
    shift
done
echo "$url" >> "$MOCK_LOG"
case "$url" in
    */releases/latest)
        [ "$fmt" = '%{url_effective}' ] && printf '%s' "https://github.com/FreyFlyy/Redoubt/releases/tag/$MOCK_LATEST_TAG"
        exit 0 ;;
    */SHA256SUMS)
        case "${MOCK_SUMS:-ok}" in
            error) [ -n "$fmt" ] && printf '000'; exit 7 ;;
            missing) [ -n "$fmt" ] && printf '404'; exit 0 ;;
        esac ;;
esac
path="$MOCK_ROOT/$(printf '%s' "$url" | sed -e 's#^https://##' -e 's/%20/ /g')"
if [ -f "$path" ]; then
    [ -n "$out" ] && cp "$path" "$out"
    [ -n "$fmt" ] && printf '200'
    exit 0
fi
[ -n "$fmt" ] && printf '404'
[ "$fail" = 1 ] && exit 22
exit 0
"""

TAG = "v9.9.9"
APP = "Redoubt-9.9.9-x86_64.AppImage"
BINARY = b"#!/bin/sh\necho fake appimage\n"


def _put(root, url_path, data):
    full = os.path.join(root, url_path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(data)


@pytest.fixture
def env(tmp_path):
    root, home, bindir = tmp_path / "server", tmp_path / "home", tmp_path / "bin"
    for d in (root, home, bindir):
        d.mkdir()
    curl = bindir / "curl"
    curl.write_text(FAKE_CURL)
    curl.chmod(curl.stat().st_mode | stat.S_IEXEC)

    rel = f"github.com/FreyFlyy/Redoubt/releases/download/{TAG}"
    _put(root, f"{rel}/{APP}", BINARY)
    _put(
        root,
        f"{rel}/SHA256SUMS",
        f"{hashlib.sha256(BINARY).hexdigest()}  {APP}\n".encode(),
    )
    _put(
        root,
        f"raw.githubusercontent.com/FreyFlyy/Redoubt/{TAG}/packaging/redoubt.png",
        b"png",
    )
    for font in ("Regular", "Bold", "Italic", "Bold Italic"):
        _put(
            root,
            f"raw.githubusercontent.com/FreyFlyy/Redoubt/{TAG}/packaging/fonts/MesloLGS NF {font}.ttf",
            b"ttf",
        )

    e = dict(
        os.environ,
        HOME=str(home),
        PATH=f"{bindir}:{os.environ['PATH']}",
        MOCK_ROOT=str(root),
        MOCK_LOG=str(tmp_path / "curl.log"),
        MOCK_LATEST_TAG=TAG,
    )
    for k in ("REDOUBT_VERSION", "REDOUBT_REQUIRE_CHECKSUM", "MOCK_SUMS"):
        e.pop(k, None)
    return e, root, home, tmp_path / "curl.log"


def _run(e):
    return subprocess.run(
        ["sh", INSTALL_SH],
        env=e,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_installs_latest_release_and_verifies_checksum(env):
    e, _root, home, log = env
    r = _run(e)
    assert r.returncode == 0, r.stderr
    assert "SHA-256 OK" in r.stdout
    app = home / ".redoubt" / APP
    assert app.read_bytes() == BINARY and os.access(app, os.X_OK)
    assert not (home / ".redoubt" / (APP + ".part")).exists()
    assert APP in (home / ".local/share/applications/Redoubt.desktop").read_text()
    urls = log.read_text().split()
    assert not any("/main/" in u for u in urls), "auxiliary files must come from the release tag, not from main"
    assert any(f"/{TAG}/packaging/redoubt.png" in u for u in urls)


def test_checksum_mismatch_aborts_and_leaves_no_binary(env):
    e, root, home, _ = env
    _put(root, f"github.com/FreyFlyy/Redoubt/releases/download/{TAG}/{APP}", b"tampered")
    r = _run(e)
    assert r.returncode != 0 and "mismatch" in r.stderr
    assert not (home / ".redoubt" / APP).exists()
    assert not (home / ".redoubt" / (APP + ".part")).exists()


def test_failed_install_keeps_the_previous_binary(env):
    e, root, home, _ = env
    old = home / ".redoubt" / APP
    old.parent.mkdir(parents=True)
    old.write_bytes(b"previous working install")
    _put(root, f"github.com/FreyFlyy/Redoubt/releases/download/{TAG}/{APP}", b"tampered")
    assert _run(e).returncode != 0
    assert old.read_bytes() == b"previous working install"


def test_sums_without_entry_for_the_asset_is_refused(env):
    e, root, home, _ = env
    _put(
        root,
        f"github.com/FreyFlyy/Redoubt/releases/download/{TAG}/SHA256SUMS",
        f"{'0' * 64}  other-file\n".encode(),
    )
    r = _run(e)
    assert r.returncode != 0 and "no entry" in r.stderr
    assert not (home / ".redoubt" / APP).exists()


def test_missing_sums_warns_but_installs_by_default(env):
    e, _root, home, _ = env
    e["MOCK_SUMS"] = "missing"
    r = _run(e)
    assert r.returncode == 0 and "could NOT be verified" in r.stderr
    assert (home / ".redoubt" / APP).exists()


def test_missing_sums_is_fatal_when_checksum_is_required(env):
    e, _root, home, _ = env
    e.update(MOCK_SUMS="missing", REDOUBT_REQUIRE_CHECKSUM="1")
    r = _run(e)
    assert r.returncode != 0
    assert not (home / ".redoubt" / APP).exists()


def test_sums_download_error_is_never_treated_as_missing(env):
    e, _root, home, _ = env
    e["MOCK_SUMS"] = "error"  # e.g. an attacker blocking the checksum file: must NOT downgrade to "unverified"
    r = _run(e)
    assert r.returncode != 0 and "refusing" in r.stderr
    assert not (home / ".redoubt" / APP).exists()


def test_explicit_version_overrides_latest(env):
    e, _root, _home, log = env
    e.update(REDOUBT_VERSION="9.9.9", MOCK_LATEST_TAG="v1.0.0")
    assert _run(e).returncode == 0
    assert not any(u.endswith("/releases/latest") for u in log.read_text().split())


@pytest.mark.parametrize("bad", ["v1.0;rm -rf ~", "latest", "../x", "v1 0"])
def test_hostile_or_malformed_tags_are_rejected(env, bad):
    e, _root, home, _ = env
    e["MOCK_LATEST_TAG"] = bad
    r = _run(e)
    assert r.returncode != 0
    assert not list((home / ".redoubt").glob("*")) if (home / ".redoubt").exists() else True


## ---------------------------------------------------------------- developer scripts (DOC-1, VV-1, P6-1, P1-1)


def test_verify_versions_accepts_v_prefix_and_validates_usage():
    import re

    with open(os.path.join(ROOT, "redoubt", "__init__.py"), encoding="utf-8") as f:
        text = f.read()
    version = re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)
    script = os.path.join(DEV_DIR, "verify_versions.sh")
    for arg in (version, "v" + version):
        r = subprocess.run(
            ["bash", script, arg],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert r.returncode == 0, r.stderr
    r = subprocess.run(
        ["bash", script, version, version],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 2 and "Usage" in r.stderr


def test_p6_verify_tag_validates_usage_and_git_before_resolving_head(tmp_path):
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash needed")
    script = os.path.join(DEV_DIR, "p6_verify_tag.sh")
    r = subprocess.run([bash, script], capture_output=True, text=True, timeout=30, check=False)
    assert r.returncode == 2 and "Usage" in r.stderr
    env = dict(os.environ, PATH=str(tmp_path))  # no git on PATH
    r = subprocess.run(
        [bash, script, "v1.2.3"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 2 and "git not found" in r.stderr


def test_release_signing_key_is_pinned_outside_docs_copy():
    with open(os.path.join(ROOT, "docs", "release-signing-key.pub"), encoding="utf-8") as f:
        key = " ".join(f.read().split()[:2])
    for rel in (
        "SECURITY.md",
        os.path.join(".github", "workflows", "build-release.yml"),
        os.path.join("developers", "p6_verify_tag.sh"),
    ):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            assert key in f.read(), f"{rel} must pin the release signing key"


def test_p6_verify_tag_requires_valid_signature(tmp_path):
    bash = shutil.which("bash")
    git = shutil.which("git")
    ssh_keygen = shutil.which("ssh-keygen")
    if not (bash and git and ssh_keygen):
        pytest.skip("bash, git and ssh-keygen needed")

    def run(cmd, cwd=None, env=None):
        return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=30, check=False)

    key = tmp_path / "signing_key"
    assert run([ssh_keygen, "-q", "-t", "ed25519", "-N", "", "-f", str(key)]).returncode == 0

    email = "signer@example.com"
    origin = tmp_path / "origin.git"
    repo = tmp_path / "repo"
    assert run([git, "init", "--bare", str(origin)]).returncode == 0
    assert run([git, "init", str(repo)]).returncode == 0

    env = dict(
        os.environ,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_AUTHOR_NAME="Test Signer",
        GIT_AUTHOR_EMAIL=email,
        GIT_COMMITTER_NAME="Test Signer",
        GIT_COMMITTER_EMAIL=email,
    )
    for name, value in (("user.name", "Test Signer"), ("user.email", email)):
        assert run([git, "-C", str(repo), "config", name, value], env=env).returncode == 0
    assert run([git, "-C", str(repo), "remote", "add", "origin", str(origin)], env=env).returncode == 0

    (repo / "file.txt").write_text("content\n", encoding="utf-8")
    assert run([git, "-C", str(repo), "add", "file.txt"], env=env).returncode == 0
    assert run([git, "-C", str(repo), "commit", "-m", "initial"], env=env).returncode == 0
    commit = run([git, "-C", str(repo), "rev-parse", "HEAD"], env=env).stdout.strip()

    key_args = [git, "-C", str(repo), "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}"]
    assert run([*key_args, "tag", "-s", "v1.2.3", "-m", "signed"], env=env).returncode == 0
    assert run([git, "-C", str(repo), "tag", "-a", "v1.2.4", "-m", "unsigned"], env=env).returncode == 0
    assert run([git, "-C", str(repo), "push", "origin", "v1.2.3", "v1.2.4"], env=env).returncode == 0

    script = os.path.join(DEV_DIR, "p6_verify_tag.sh")
    script_env = dict(env, REDOUBT_SIGNING_KEY=f"{key}.pub", REDOUBT_SIGNING_PRINCIPAL=email)
    r = run([bash, script, "v1.2.3", commit], cwd=repo, env=script_env)
    assert r.returncode == 0, r.stderr

    r = run([bash, script, "v1.2.3", commit], cwd=repo, env=dict(script_env, REDOUBT_P6_LOCAL_ONLY="1"))
    assert r.returncode == 0, r.stderr

    r = run([bash, script, "v1.2.4", commit], cwd=repo, env=script_env)
    assert r.returncode == 1 and "signature" in r.stderr.lower()


def test_p1_checksums_self_entry_is_exact_not_substring(tmp_path):
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("POSIX sh needed")
    script = os.path.join(DEV_DIR, "p1_checksums.sh")
    asset = tmp_path / "SHA256SUMS.bak"
    asset.write_bytes(b"asset data\n")
    digest = hashlib.sha256(asset.read_bytes()).hexdigest()
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_text(f"{digest}  SHA256SUMS.bak\n")  # contains SUMS basename but is NOT the manifest itself
    r = subprocess.run(
        [sh, script, "SHA256SUMS"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 0, r.stderr

    manifest.write_text(f"{digest}  SHA256SUMS\n")  # exact self entry
    r = subprocess.run(
        [sh, script, "SHA256SUMS"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert r.returncode == 1 and "lists itself" in r.stderr
