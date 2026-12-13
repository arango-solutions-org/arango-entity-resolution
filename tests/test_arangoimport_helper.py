"""Unit tests for entity_resolution.etl.arangoimport."""

import json
import time
from unittest.mock import MagicMock, patch

import jwt
import pytest
from arango import ArangoClient
from arango.http import HTTPClient
from arango.response import Response

from entity_resolution.etl.arangoimport import (
    ARANGOIMPORT_PASSWORD_ENV,
    arangoimport_jsonl,
    get_arangoimport_connection_args,
)


_CONNECTION_ENV_VARS = (
    "ARANGO_HOST",
    "ARANGO_DB_HOST",
    "ARANGO_PORT",
    "ARANGO_DB_PORT",
    "ARANGO_USERNAME",
    "ARANGO_ROOT_USERNAME",
    "ARANGO_PASSWORD",
    "ARANGO_ROOT_PASSWORD",
    "ARANGO_DATABASE",
    "ARANGO_DB_NAME",
)


@pytest.fixture
def clean_env(monkeypatch):
    """Keep the test runner's own ARANGO_* settings out of these tests."""
    for key in _CONNECTION_ENV_VARS:
        monkeypatch.delenv(key, raising=False)
    return monkeypatch


class _FakeAuthHTTPClient(HTTPClient):
    """Fakes the network only: answers python-arango's JWT login request."""

    def create_session(self, host):
        return None

    def send_request(self, session, method, url, headers=None, params=None, data=None, auth=None):
        token = jwt.encode({"exp": int(time.time()) + 3600, "iss": "arangodb"}, "k", algorithm="HS256")
        return Response(method, url, {}, 200, "OK", json.dumps({"jwt": token}))


def _basic_db(hosts="https://db.example.invalid:8530", password="db-password"):  # scan-secrets: allow (test fixture)
    # A real python-arango database; basic auth makes no request when built.
    return ArangoClient(hosts=hosts).db("mydb", username="alice", password=password, verify=False)


class TestGetArangoimportConnectionArgs:
    def test_defaults(self, clean_env):
        args = get_arangoimport_connection_args()
        assert args["endpoint"] == "http://localhost:8529"
        assert args["username"] == "root"
        assert args["database"] == "_system"

    def test_from_env(self, clean_env):
        clean_env.setenv("ARANGO_HOST", "db.example.com")
        clean_env.setenv("ARANGO_PORT", "9529")
        clean_env.setenv("ARANGO_USERNAME", "admin")
        clean_env.setenv("ARANGO_PASSWORD", "secret")
        clean_env.setenv("ARANGO_DATABASE", "mydb")

        args = get_arangoimport_connection_args()
        assert args["endpoint"] == "http://db.example.com:9529"
        assert args["username"] == "admin"
        assert args["password"] == "secret"
        assert args["database"] == "mydb"

    def test_basic_auth_database_is_the_target(self, clean_env):
        # Regression: this once returned http://localhost:8529 with an empty
        # password, because it read attributes python-arango does not have.
        args = get_arangoimport_connection_args(_basic_db())
        assert args == {
            "endpoint": "https://db.example.invalid:8530",
            "username": "alice",
            "password": "db-password",
            "database": "mydb",
        }

    def test_jwt_auth_database_is_the_target(self, clean_env):
        client = ArangoClient(hosts="https://jwt.example.invalid:8531", http_client=_FakeAuthHTTPClient())
        db = client.db("jwtdb", username="bob", password="jwt-password", verify=False, auth_method="jwt")  # scan-secrets: allow (test fixture)
        assert type(db.conn).__name__ == "JwtConnection"

        args = get_arangoimport_connection_args(db)
        assert args == {
            "endpoint": "https://jwt.example.invalid:8531",
            "username": "bob",
            "password": "jwt-password",
            "database": "jwtdb",
        }

    def test_database_wins_over_environment(self, clean_env):
        # An ARANGO_HOST meant for another server must not redirect an import
        # away from the server the caller's database is connected to.
        clean_env.setenv("ARANGO_HOST", "envhost")
        clean_env.setenv("ARANGO_PORT", "9999")
        clean_env.setenv("ARANGO_USERNAME", "envuser")
        clean_env.setenv("ARANGO_PASSWORD", "env-password")
        clean_env.setenv("ARANGO_DATABASE", "envdb")

        args = get_arangoimport_connection_args(_basic_db())
        assert args["endpoint"] == "https://db.example.invalid:8530"
        assert (args["username"], args["password"], args["database"]) == ("alice", "db-password", "mydb")

    def test_superuser_token_is_refused(self, clean_env):
        db = ArangoClient(hosts="http://127.0.0.1:1").db("mydb", superuser_token="t", verify=False)
        with pytest.raises(ValueError, match="token"):
            get_arangoimport_connection_args(db)

    @pytest.mark.parametrize("db", [MagicMock(), object()], ids=["magicmock", "plain-object"])
    def test_unreadable_database_is_refused_not_guessed(self, clean_env, db):
        # Falling back to localhost:8529 would import into whatever runs there.
        with pytest.raises(ValueError, match="server address"):
            get_arangoimport_connection_args(db)


class TestArangoimportJsonl:
    def test_binary_not_found(self, tmp_path):
        f = tmp_path / "test.jsonl"
        f.write_text('{"_key":"1"}\n')
        with pytest.raises(FileNotFoundError, match="not found on PATH"):
            arangoimport_jsonl(
                str(f),
                "test_coll",
                arangoimport_bin="nonexistent_binary_xyz",
            )

    @patch("entity_resolution.etl.arangoimport.subprocess.run")
    @patch("entity_resolution.etl.arangoimport.shutil.which", return_value="/usr/bin/arangoimport")
    def test_command_construction(self, mock_which, mock_run, tmp_path):
        mock_run.return_value = MagicMock(
            stdout="created: 100\nerrors: 0\nignored: 0\nupdated: 0\n",
            stderr="",
            returncode=0,
        )
        f = tmp_path / "test.jsonl"
        f.write_text('{"_key":"1"}\n')

        result = arangoimport_jsonl(
            str(f),
            "my_collection",
            connection_args={
                "endpoint": "http://localhost:8529",
                "username": "root",
                "password": "pass",
                "database": "mydb",
            },
            collection_type="document",
            on_duplicate="replace",
            threads=2,
        )

        assert result["created"] == 100
        assert result["errors"] == 0

        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "arangoimport"
        assert "--collection" in cmd
        idx = cmd.index("--collection")
        assert cmd[idx + 1] == "my_collection"
        assert "--type" in cmd
        assert "jsonl" in cmd
        assert "--threads" in cmd
        assert "2" in cmd

    @patch("entity_resolution.etl.arangoimport.subprocess.run")
    @patch("entity_resolution.etl.arangoimport.shutil.which", return_value="/usr/bin/arangoimport")
    def test_edge_collection_type(self, mock_which, mock_run, tmp_path):
        mock_run.return_value = MagicMock(
            stdout="created: 50\nerrors: 0\nignored: 0\nupdated: 0\n",
            stderr="",
            returncode=0,
        )
        f = tmp_path / "edges.jsonl"
        f.write_text('{"_from":"a/1","_to":"b/2"}\n')

        arangoimport_jsonl(
            str(f),
            "my_edges",
            connection_args={
                "endpoint": "http://localhost:8529",
                "username": "root",
                "password": "",
                "database": "mydb",
            },
            collection_type="edge",
        )

        cmd = mock_run.call_args[0][0]
        assert "--create-collection-type" in cmd
        idx = cmd.index("--create-collection-type")
        assert cmd[idx + 1] == "edge"

    @patch("entity_resolution.etl.arangoimport.subprocess.run")
    @patch("entity_resolution.etl.arangoimport.shutil.which", return_value="/usr/bin/arangoimport")
    def test_output_parsing(self, mock_which, mock_run, tmp_path):
        mock_run.return_value = MagicMock(
            stdout="created: 1234\nupdated: 56\nerrors: 3\nignored: 7\n",
            stderr="",
            returncode=0,
        )
        f = tmp_path / "test.jsonl"
        f.write_text("{}\n")

        result = arangoimport_jsonl(
            str(f),
            "coll",
            connection_args={
                "endpoint": "http://localhost:8529",
                "username": "root",
                "password": "",
                "database": "db",
            },
        )

        assert result == {"created": 1234, "errors": 3, "ignored": 7, "updated": 56}


def _recording_arangoimport(directory):
    """A stand-in arangoimport that records the argv and password it received.

    It runs as a real child process, so the test sees exactly what another
    user's ``ps`` would see (the argv) and what reaches the child's environment.
    """
    record = directory / "record.txt"
    script = directory / "arangoimport"
    script.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$@" > "{record}"\n'
        f'printf "PASSWORD=%s\\n" "${ARANGOIMPORT_PASSWORD_ENV}" >> "{record}"\n'
        'echo "created: 1"\n'
    )
    script.chmod(0o755)
    return script, record


class TestPasswordStaysOffTheCommandLine:
    SECRET = "p@ss w0rd$x"  # scan-secrets: allow (test fixture)

    def test_arangoimport_jsonl(self, tmp_path):
        script, record = _recording_arangoimport(tmp_path)
        f = tmp_path / "docs.jsonl"
        f.write_text('{"_key":"1"}\n')

        result = arangoimport_jsonl(
            str(f),
            "coll",
            connection_args={
                "endpoint": "https://db.example.invalid:8530",
                "username": "alice",
                "password": self.SECRET,
                "database": "mydb",
            },
            arangoimport_bin=str(script),
        )

        lines = record.read_text().splitlines()
        argv, received = lines[:-1], lines[-1]
        assert result["created"] == 1
        assert self.SECRET not in " ".join(argv)
        assert argv[argv.index("--server.password") + 1] == f"@{ARANGOIMPORT_PASSWORD_ENV}@"
        assert received == f"PASSWORD={self.SECRET}"

    def test_empty_password_is_passed_as_empty(self, tmp_path):
        script, record = _recording_arangoimport(tmp_path)
        f = tmp_path / "docs.jsonl"
        f.write_text('{"_key":"1"}\n')

        arangoimport_jsonl(
            str(f),
            "coll",
            connection_args={"endpoint": "http://h:1", "username": "root", "password": "", "database": "d"},
            arangoimport_bin=str(script),
        )

        lines = record.read_text().splitlines()
        argv, received = lines[:-1], lines[-1]
        assert argv[argv.index("--server.password") + 1] == f"@{ARANGOIMPORT_PASSWORD_ENV}@"
        assert received == "PASSWORD="
