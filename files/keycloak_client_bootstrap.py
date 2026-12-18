"""Register nebi's OIDC client in a Keycloak realm.

nebi-server is an OIDC resource server: it never mints tokens and holds no
client secret. Its web UI, the CLI and the desktop app all sign in with one
public client (authorization code with PKCE in the browser, the device
authorization grant everywhere else) and send the access token to the API.
The server accepts a token whose ``aud`` lists that client and reads the
caller's groups from its ``groups`` claim.

The nebari-operator provisions a confidential client per NebariApp, with
separate ``-spa`` and ``-device`` clients, which cannot express that single
public client. This script creates it instead. It makes sure that:

  1. the public client exists, with the redirect URI, web origin, PKCE and
     device grant nebi needs;
  2. a client scope ``<client id>-audience`` exists whose mapper adds the
     client ID to ``aud``, and is a default scope of the client. Another
     client (JupyterHub, for one) gets tokens nebi accepts by taking the same
     scope;
  3. access tokens carry ``groups``: through the realm's ``groups`` client
     scope when there is one (Nebari creates it), else through a mapper on
     the client;
  4. ``offline_access`` is an optional scope of the client, so the CLI and
     the desktop app get a refresh token.

Every step reads before it writes, so running it again changes nothing. It
never changes a client that is not public: a confidential client with the
same ID belongs to something else.

Only the standard library is used, so it runs in a plain python image.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

AUDIENCE_MAPPER = "nebi-audience"
GROUPS_MAPPER = "nebi-groups"
PKCE_ATTRIBUTE = "pkce.code.challenge.method"
DEVICE_GRANT_ATTRIBUTE = "oauth2.device.authorization.grant.enabled"
POST_LOGOUT_ATTRIBUTE = "post.logout.redirect.uris"


class BootstrapError(Exception):
    """A step that cannot be completed. The message is printed and the Job fails."""


class Settings:
    """What the Job is asked to do, read from the environment."""

    def __init__(self, env):
        self.keycloak_url = _required(env, "KEYCLOAK_URL").rstrip("/")
        self.admin_user = env.get("KEYCLOAK_ADMIN_USER") or "admin"
        self.admin_password = _required(env, "KEYCLOAK_ADMIN_PASSWORD")
        self.realm = _required(env, "KEYCLOAK_REALM")
        self.client_id = _required(env, "NEBI_CLIENT_ID")
        self.audience_scope = _required(env, "NEBI_AUDIENCE_SCOPE")
        self.public_url = _required(env, "NEBI_PUBLIC_URL").rstrip("/")
        self.groups_scope = env.get("KEYCLOAK_GROUPS_SCOPE", "groups")
        self.wait_seconds = int(env.get("KEYCLOAK_WAIT_SECONDS") or "300")

    @property
    def origin(self):
        """scheme://host[:port] of nebi's public URL."""
        parts = urllib.parse.urlsplit(self.public_url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise BootstrapError(f"NEBI_PUBLIC_URL is not an http(s) URL: {self.public_url!r}")
        return f"{parts.scheme}://{parts.netloc}"


def _required(env, name):
    value = (env.get(name) or "").strip()
    if not value:
        raise BootstrapError(f"{name} is not set")
    return value


class Keycloak:
    """The few calls of the Keycloak admin REST API this script needs."""

    def __init__(self, base_url, realm, opener=urllib.request.urlopen):
        self.base_url = base_url
        self.realm = realm
        self._open = opener
        self._token = ""

    def login(self, user, password):
        body = urllib.parse.urlencode(
            {
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": user,
                "password": password,
            }
        ).encode()
        request = urllib.request.Request(
            f"{self.base_url}/realms/master/protocol/openid-connect/token",
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with self._open(request, timeout=30) as response:
            self._token = json.loads(response.read())["access_token"]

    def call(self, method, path, body=None):
        """Call the admin API of the realm. Returns the parsed JSON body, or None."""
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            f"{self.base_url}/admin/realms/{urllib.parse.quote(self.realm, safe='')}{path}",
            data=data,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
            method=method,
        )
        try:
            with self._open(request, timeout=30) as response:
                raw = response.read()
        except urllib.error.HTTPError as err:
            detail = err.read().decode("utf-8", "replace")[:500]
            raise BootstrapError(f"{method} {path} failed: HTTP {err.code} {detail}") from err
        return json.loads(raw) if raw else None


def desired_client(settings):
    """The fields of the client this script owns."""
    return {
        "clientId": settings.client_id,
        "name": "Nebi",
        "description": "Sign-in for the Nebi server UI, CLI and desktop app (managed by nebari-nebi-pack)",
        "enabled": True,
        "protocol": "openid-connect",
        "publicClient": True,
        "standardFlowEnabled": True,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
        "baseUrl": f"{settings.public_url}/",
        "redirectUris": [f"{settings.public_url}/auth/callback"],
        "webOrigins": [settings.origin],
        "attributes": {
            PKCE_ATTRIBUTE: "S256",
            DEVICE_GRANT_ATTRIBUTE: "true",
            POST_LOGOUT_ATTRIBUTE: f"{settings.public_url}/login",
        },
    }


def merged_client(existing, desired):
    """The existing client with the fields of desired set. Other fields are kept."""
    merged = dict(existing)
    for key, value in desired.items():
        if key == "attributes":
            merged["attributes"] = {**(existing.get("attributes") or {}), **value}
        else:
            merged[key] = value
    return merged


def ensure_client(kc, settings):
    """Create or update the public client. Returns its internal ID."""
    desired = desired_client(settings)
    found = kc.call("GET", f"/clients?clientId={urllib.parse.quote(settings.client_id, safe='')}") or []
    found = [c for c in found if c.get("clientId") == settings.client_id]
    if not found:
        kc.call("POST", "/clients", desired)
        created = kc.call("GET", f"/clients?clientId={urllib.parse.quote(settings.client_id, safe='')}") or []
        created = [c for c in created if c.get("clientId") == settings.client_id]
        if not created:
            raise BootstrapError(f"client {settings.client_id} was created but cannot be read back")
        print(f"created client {settings.client_id}")
        return created[0]["id"]

    existing = found[0]
    if not existing.get("publicClient"):
        raise BootstrapError(
            f"client {settings.client_id} exists and is not a public client; it was not changed. "
            "Choose another auth.oidc.clientID or remove that client."
        )
    merged = merged_client(existing, desired)
    if merged != existing:
        kc.call("PUT", f"/clients/{existing['id']}", merged)
        print(f"updated client {settings.client_id}")
    else:
        print(f"client {settings.client_id} is up to date")
    return existing["id"]


def find_scope(kc, name):
    for scope in kc.call("GET", "/client-scopes") or []:
        if scope.get("name") == name:
            return scope
    return None


def ensure_mapper(kc, models_path, mapper):
    """Create or update a protocol mapper under models_path, matched by name."""
    for existing in kc.call("GET", models_path) or []:
        if existing.get("name") != mapper["name"]:
            continue
        wanted = {**existing, **mapper, "config": {**(existing.get("config") or {}), **mapper["config"]}}
        if wanted != existing:
            kc.call("PUT", f"{models_path}/{existing['id']}", wanted)
            print(f"updated mapper {mapper['name']}")
        return
    kc.call("POST", models_path, mapper)
    print(f"created mapper {mapper['name']}")


def ensure_audience_scope(kc, settings):
    """Create the audience client scope and its mapper. Returns the scope's ID."""
    scope = find_scope(kc, settings.audience_scope)
    if scope is None:
        kc.call(
            "POST",
            "/client-scopes",
            {
                "name": settings.audience_scope,
                "description": f"Adds {settings.client_id} to the audience of access tokens, so nebi accepts them",
                "protocol": "openid-connect",
                "attributes": {
                    "include.in.token.scope": "false",
                    "display.on.consent.screen": "false",
                },
            },
        )
        scope = find_scope(kc, settings.audience_scope)
        if scope is None:
            raise BootstrapError(f"client scope {settings.audience_scope} was created but cannot be read back")
        print(f"created client scope {settings.audience_scope}")
    ensure_mapper(
        kc,
        f"/client-scopes/{scope['id']}/protocol-mappers/models",
        {
            "name": AUDIENCE_MAPPER,
            "protocol": "openid-connect",
            "protocolMapper": "oidc-audience-mapper",
            "config": {
                "included.custom.audience": settings.client_id,
                "access.token.claim": "true",
                "id.token.claim": "false",
                "introspection.token.claim": "true",
            },
        },
    )
    return scope["id"]


def ensure_client_scope(kc, client_uuid, scope_id, scope_name, kind):
    """Make a client scope a default or an optional scope of the client."""
    other = "optional" if kind == "default" else "default"
    assigned = kc.call("GET", f"/clients/{client_uuid}/{kind}-client-scopes") or []
    if any(s.get("id") == scope_id for s in assigned):
        return
    # A scope is default or optional, never both: leave a scope that an
    # administrator moved to the other list where it is, except that a
    # default scope must really be one for the claim to be in every token.
    elsewhere = kc.call("GET", f"/clients/{client_uuid}/{other}-client-scopes") or []
    if any(s.get("id") == scope_id for s in elsewhere):
        if kind == "optional":
            return
        kc.call("DELETE", f"/clients/{client_uuid}/{other}-client-scopes/{scope_id}")
    kc.call("PUT", f"/clients/{client_uuid}/{kind}-client-scopes/{scope_id}")
    print(f"added {kind} client scope {scope_name}")


def ensure_groups_claim(kc, settings, client_uuid):
    """Make access tokens of the client carry the user's groups."""
    scope = find_scope(kc, settings.groups_scope) if settings.groups_scope else None
    if scope is not None:
        ensure_client_scope(kc, client_uuid, scope["id"], settings.groups_scope, "default")
        return
    ensure_mapper(
        kc,
        f"/clients/{client_uuid}/protocol-mappers/models",
        {
            "name": GROUPS_MAPPER,
            "protocol": "openid-connect",
            "protocolMapper": "oidc-group-membership-mapper",
            "config": {
                "claim.name": "groups",
                "full.path": "false",
                "access.token.claim": "true",
                "id.token.claim": "true",
                "userinfo.token.claim": "true",
            },
        },
    )


def wait_for_login(kc, settings, sleep=time.sleep, clock=time.monotonic):
    """Log in, retrying until Keycloak answers or the wait runs out."""
    deadline = clock() + settings.wait_seconds
    while True:
        try:
            kc.login(settings.admin_user, settings.admin_password)
            return
        except urllib.error.HTTPError as err:
            if err.code in (400, 401, 403):
                raise BootstrapError(
                    f"Keycloak refused the admin credentials (HTTP {err.code}); "
                    "check keycloak.clientBootstrap.adminSecretName and adminUser"
                ) from err
            reason = f"HTTP {err.code}"
        except (urllib.error.URLError, OSError, ValueError, KeyError) as err:
            reason = str(err)
        if clock() >= deadline:
            raise BootstrapError(f"Keycloak at {settings.keycloak_url} did not answer: {reason}")
        print(f"waiting for Keycloak: {reason}")
        sleep(5)


def run(settings, kc):
    wait_for_login(kc, settings)
    client_uuid = ensure_client(kc, settings)
    audience_scope_id = ensure_audience_scope(kc, settings)
    ensure_client_scope(kc, client_uuid, audience_scope_id, settings.audience_scope, "default")
    ensure_groups_claim(kc, settings, client_uuid)
    offline = find_scope(kc, "offline_access")
    if offline is not None:
        ensure_client_scope(kc, client_uuid, offline["id"], "offline_access", "optional")
    else:
        print("the realm has no offline_access client scope; CLI sign-ins will not get a refresh token")
    print(f"nebi client {settings.client_id} is ready in realm {settings.realm}")


def main(env=None):
    try:
        settings = Settings(os.environ if env is None else env)
        run(settings, Keycloak(settings.keycloak_url, settings.realm))
    except BootstrapError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
