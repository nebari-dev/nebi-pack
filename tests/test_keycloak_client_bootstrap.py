"""Unit tests for files/keycloak_client_bootstrap.py against an in-memory Keycloak."""

import copy
import importlib.util
import re
import uuid
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "files" / "keycloak_client_bootstrap.py"
spec = importlib.util.spec_from_file_location("keycloak_client_bootstrap", SCRIPT)
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)

ENV = {
    "KEYCLOAK_URL": "http://keycloak:8080/",
    "KEYCLOAK_ADMIN_PASSWORD": "secret",
    "KEYCLOAK_REALM": "nebari",
    "NEBI_CLIENT_ID": "nebi-public",
    "NEBI_AUDIENCE_SCOPE": "nebi-public-audience",
    "NEBI_PUBLIC_URL": "https://nebi.example.com",
}


class FakeKeycloak:
    """The admin API calls the script makes, on dicts. Records every write."""

    def __init__(self, scopes=("groups", "offline_access")):
        self.clients = {}
        self.scopes = {}
        self.scope_mappers = {}
        self.client_mappers = {}
        self.assigned = {}
        self.writes = []
        self.logins = 0
        for name in scopes:
            self._add_scope({"name": name})

    def _add_scope(self, body):
        scope = {"id": str(uuid.uuid4()), **copy.deepcopy(body)}
        self.scopes[scope["id"]] = scope
        self.scope_mappers[scope["id"]] = []
        return scope

    def add_client(self, body):
        client = {"id": str(uuid.uuid4()), **copy.deepcopy(body)}
        self.clients[client["id"]] = client
        self.client_mappers[client["id"]] = []
        self.assigned[client["id"]] = {"default": [], "optional": []}
        return client

    def login(self, user, password):
        self.logins += 1

    def call(self, method, path, body=None):
        if method != "GET":
            self.writes.append((method, path))
        path, _, query = path.partition("?")
        if path == "/clients":
            if method == "POST":
                self.add_client(body)
                return None
            wanted = query.removeprefix("clientId=")
            return [copy.deepcopy(c) for c in self.clients.values() if c["clientId"] == wanted]
        if path == "/client-scopes":
            if method == "POST":
                self._add_scope(body)
                return None
            return [copy.deepcopy(s) for s in self.scopes.values()]
        if m := re.fullmatch(r"/clients/([^/]+)", path):
            assert method == "PUT"
            self.clients[m[1]] = copy.deepcopy(body)
            return None
        if m := re.fullmatch(r"/(clients|client-scopes)/([^/]+)/protocol-mappers/models(?:/([^/]+))?", path):
            mappers = (self.client_mappers if m[1] == "clients" else self.scope_mappers)[m[2]]
            if method == "GET":
                return copy.deepcopy(mappers)
            if method == "POST":
                mappers.append({"id": str(uuid.uuid4()), **copy.deepcopy(body)})
                return None
            assert method == "PUT"
            mappers[:] = [copy.deepcopy(body) if x["id"] == m[3] else x for x in mappers]
            return None
        if m := re.fullmatch(r"/clients/([^/]+)/(default|optional)-client-scopes(?:/([^/]+))?", path):
            assigned = self.assigned[m[1]][m[2]]
            if method == "GET":
                return [copy.deepcopy(self.scopes[i]) for i in assigned]
            if method == "PUT":
                assigned.append(m[3])
            else:
                assert method == "DELETE"
                assigned.remove(m[3])
            return None
        raise AssertionError(f"unexpected call {method} {path}")

    def client(self, client_id="nebi-public"):
        (found,) = [c for c in self.clients.values() if c["clientId"] == client_id]
        return found

    def scope_names(self, kind, client_id="nebi-public"):
        return sorted(self.scopes[i]["name"] for i in self.assigned[self.client(client_id)["id"]][kind])


def run(kc, **env):
    bootstrap.run(bootstrap.Settings({**ENV, **env}), kc)


def test_creates_the_public_client():
    kc = FakeKeycloak()
    run(kc)
    client = kc.client()
    assert client["publicClient"] is True
    assert client["standardFlowEnabled"] is True
    assert client["directAccessGrantsEnabled"] is False
    assert client["redirectUris"] == ["https://nebi.example.com/auth/callback"]
    assert client["webOrigins"] == ["https://nebi.example.com"]
    assert client["attributes"] == {
        "pkce.code.challenge.method": "S256",
        "oauth2.device.authorization.grant.enabled": "true",
        "post.logout.redirect.uris": "https://nebi.example.com/login",
    }


def test_base_path_is_in_the_redirect_uri_but_not_the_origin():
    kc = FakeKeycloak()
    run(kc, NEBI_PUBLIC_URL="https://apps.example.com/nebi/")
    client = kc.client()
    assert client["redirectUris"] == ["https://apps.example.com/nebi/auth/callback"]
    assert client["webOrigins"] == ["https://apps.example.com"]
    assert client["attributes"]["post.logout.redirect.uris"] == "https://apps.example.com/nebi/login"


def test_audience_scope_adds_the_client_to_aud():
    kc = FakeKeycloak()
    run(kc)
    (scope,) = [s for s in kc.scopes.values() if s["name"] == "nebi-public-audience"]
    (mapper,) = kc.scope_mappers[scope["id"]]
    assert mapper["protocolMapper"] == "oidc-audience-mapper"
    assert mapper["config"]["included.custom.audience"] == "nebi-public"
    assert mapper["config"]["access.token.claim"] == "true"
    assert "nebi-public-audience" in kc.scope_names("default")


def test_groups_come_from_the_realm_scope_when_there_is_one():
    kc = FakeKeycloak()
    run(kc)
    assert "groups" in kc.scope_names("default")
    assert kc.client_mappers[kc.client()["id"]] == []


def test_groups_mapper_on_the_client_without_a_realm_scope():
    kc = FakeKeycloak(scopes=("offline_access",))
    run(kc)
    (mapper,) = kc.client_mappers[kc.client()["id"]]
    assert mapper["protocolMapper"] == "oidc-group-membership-mapper"
    assert mapper["config"]["claim.name"] == "groups"
    assert mapper["config"]["access.token.claim"] == "true"


def test_offline_access_is_optional():
    kc = FakeKeycloak()
    run(kc)
    assert kc.scope_names("optional") == ["offline_access"]


def test_a_second_run_writes_nothing():
    kc = FakeKeycloak()
    run(kc)
    kc.writes.clear()
    run(kc)
    assert kc.writes == []


def test_an_audience_scope_the_operator_created_empty_gets_the_mapper():
    kc = FakeKeycloak()
    scope = kc._add_scope({"name": "nebi-public-audience", "description": "Managed by nebari-operator"})
    run(kc)
    assert [m["name"] for m in kc.scope_mappers[scope["id"]]] == ["nebi-audience"]
    assert len([s for s in kc.scopes.values() if s["name"] == "nebi-public-audience"]) == 1


def test_drift_is_repaired_and_other_settings_are_kept():
    kc = FakeKeycloak()
    run(kc)
    client = kc.client()
    client["redirectUris"] = ["https://old.example.com/auth/callback"]
    client["attributes"]["access.token.lifespan"] = "600"
    client["attributes"].pop("oauth2.device.authorization.grant.enabled")
    run(kc)
    client = kc.client()
    assert client["redirectUris"] == ["https://nebi.example.com/auth/callback"]
    assert client["attributes"]["oauth2.device.authorization.grant.enabled"] == "true"
    assert client["attributes"]["access.token.lifespan"] == "600"


def test_a_confidential_client_with_the_same_id_is_not_changed():
    kc = FakeKeycloak()
    kc.add_client({"clientId": "nebi-public", "publicClient": False, "secret": "s3cret"})
    with pytest.raises(bootstrap.BootstrapError, match="not a public client"):
        run(kc)
    assert kc.writes == []


def test_a_groups_scope_moved_to_optional_becomes_default_again():
    kc = FakeKeycloak()
    run(kc)
    assigned = kc.assigned[kc.client()["id"]]
    (groups_id,) = [i for i, s in kc.scopes.items() if s["name"] == "groups"]
    assigned["default"].remove(groups_id)
    assigned["optional"].append(groups_id)
    run(kc)
    assert "groups" in kc.scope_names("default")
    assert "groups" not in kc.scope_names("optional")


@pytest.mark.parametrize("missing", sorted(ENV))
def test_every_setting_is_required(missing):
    env = {k: v for k, v in ENV.items() if k != missing}
    with pytest.raises(bootstrap.BootstrapError, match=missing):
        bootstrap.Settings(env)


def test_main_reports_a_failure_as_exit_code_1(capsys):
    assert bootstrap.main({}) == 1
    assert "KEYCLOAK_URL is not set" in capsys.readouterr().err


def test_login_is_retried_until_keycloak_answers():
    class Flaky(FakeKeycloak):
        def login(self, user, password):
            super().login(user, password)
            if self.logins < 3:
                raise OSError("connection refused")

    kc = Flaky()
    bootstrap.wait_for_login(kc, bootstrap.Settings(ENV), sleep=lambda _: None)
    assert kc.logins == 3


def test_login_gives_up_after_the_wait():
    class Down(FakeKeycloak):
        def login(self, user, password):
            raise OSError("connection refused")

    ticks = iter(range(0, 10_000, 100))
    with pytest.raises(bootstrap.BootstrapError, match="did not answer"):
        bootstrap.wait_for_login(
            Down(), bootstrap.Settings(ENV), sleep=lambda _: None, clock=lambda: next(ticks)
        )
