import logging
import os
import subprocess

import pytest
from arango import ArangoClient

from entity_resolution.etl.arangoimport import ARANGOIMPORT_PASSWORD_ENV
from entity_resolution.services.address_er_service import AddressERService


class _DummyCollection:
    def truncate(self) -> None:
        return None


class _DummyDB:
    """Collection calls are stubbed; ``conn`` is a real python-arango connection.

    The service hands ``self.db`` to arangoimport's connection helper, which
    reads the server and credentials from the connection, so the connection is
    real rather than invented attributes a mock would accept.
    """

    name = "entity_resolution_test"

    def __init__(self, hosts: str = "http://localhost:18530", password: str = "") -> None:
        self.conn = ArangoClient(hosts=hosts).db(
            self.name, username="root", password=password, verify=False
        ).conn

    def has_collection(self, name: str) -> bool:
        return True

    def create_collection(self, name: str, edge: bool = False):
        return _DummyCollection()

    def collection(self, name: str):
        return _DummyCollection()


def test_arangoimport_failure_does_not_log_password(monkeypatch: pytest.MonkeyPatch, caplog, tmp_path) -> None:
    secret = "supersecret-password"  # scan-secrets: allow (fixture proving redaction)
    service = AddressERService(db=_DummyDB(password=secret), config={"edge_loading_method": "csv"})

    # Avoid fallback path doing real work.
    monkeypatch.setattr(service, "_create_edges", lambda _blocks: 0)

    def _fake_run(_cmd, capture_output, text, check, timeout, env):
        raise subprocess.CalledProcessError(
            returncode=1,
            cmd=_cmd,
            output=f"created: 0 (password={secret})",
            stderr=f"ERROR: auth failed for password {secret}",
        )

    monkeypatch.setattr(subprocess, "run", _fake_run)

    caplog.set_level(logging.DEBUG)
    blocks = {"block1": ["addresses/a", "addresses/b"]}
    csv_path = tmp_path / "edges.csv"

    service._create_edges_via_csv(blocks, csv_path=str(csv_path))

    assert secret not in caplog.text



def test_arangoimport_targets_the_services_own_database(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    # Regression: the endpoint was built as http://{host}:{port} from attributes
    # python-arango does not have, so it fell back to environment variables and
    # then localhost:8529, whatever self.db was connected to.
    monkeypatch.setenv("ARANGO_HOST", "envhost")
    monkeypatch.setenv("ARANGO_PASSWORD", "env-password")
    record = _install_recording_arangoimport(monkeypatch, tmp_path)
    service = AddressERService(
        db=_DummyDB(hosts="https://db.example.invalid:8530", password="db-password"),  # scan-secrets: allow (test fixture)
        config={"edge_loading_method": "csv"},
    )

    created = service._create_edges_via_csv({"b": ["addresses/a", "addresses/b"]}, csv_path=str(tmp_path / "e.csv"))

    argv, received = _read_record(record)
    opt = {argv[i]: argv[i + 1] for i in range(len(argv) - 1) if argv[i].startswith("--")}
    assert created == 1
    assert opt["--server.endpoint"] == "https://db.example.invalid:8530"
    assert opt["--server.database"] == "entity_resolution_test"
    assert received == "PASSWORD=db-password"


def test_arangoimport_password_is_not_on_the_command_line(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    # Any local user can read a process's command line with ps; only its owner
    # and root can read its environment.
    secret = "p@ss w0rd$x"  # scan-secrets: allow (test fixture)
    record = _install_recording_arangoimport(monkeypatch, tmp_path)
    service = AddressERService(db=_DummyDB(password=secret), config={"edge_loading_method": "csv"})

    service._create_edges_via_csv({"b": ["addresses/a", "addresses/b"]}, csv_path=str(tmp_path / "e.csv"))

    argv, received = _read_record(record)
    assert secret not in " ".join(argv)
    assert argv[argv.index("--server.password") + 1] == f"@{ARANGOIMPORT_PASSWORD_ENV}@"
    assert received == f"PASSWORD={secret}"


def _install_recording_arangoimport(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """Put a stand-in arangoimport first on PATH; it records argv and password."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    record = tmp_path / "record.txt"
    script = bindir / "arangoimport"
    script.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$@" > "{record}"\n'
        f'printf "PASSWORD=%s\\n" "${ARANGOIMPORT_PASSWORD_ENV}" >> "{record}"\n'
        'echo "created: 1"\n'
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    return record


def _read_record(record):
    lines = record.read_text().splitlines()
    return lines[:-1], lines[-1]
