import logging
import subprocess

import pytest
from arango import ArangoClient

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

    def _fake_run(_cmd, capture_output, text, check, timeout):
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
    service = AddressERService(
        db=_DummyDB(hosts="https://db.example.invalid:8530", password="db-password"),  # scan-secrets: allow (test fixture)
        config={"edge_loading_method": "csv"},
    )
    seen = {}

    def _fake_run(cmd, capture_output, text, check, timeout):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout="created: 1\n", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)

    created = service._create_edges_via_csv({"b": ["addresses/a", "addresses/b"]}, csv_path=str(tmp_path / "e.csv"))

    cmd = seen["cmd"]
    opt = {cmd[i]: cmd[i + 1] for i in range(1, len(cmd) - 1) if cmd[i].startswith("--")}
    assert created == 1
    assert opt["--server.endpoint"] == "https://db.example.invalid:8530"
    assert opt["--server.password"] == "db-password"
    assert opt["--server.database"] == "entity_resolution_test"
