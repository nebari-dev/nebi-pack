"""Render tests for the nebi-server Deployment and its NebariApp."""

from conftest import NAMESPACE, RELEASE

FULLNAME = f"{RELEASE}-nebari-nebi-pack"
CLIENT_ID = f"{NAMESPACE}-{FULLNAME}-public"


class TestOIDCDefaults:
    """On Nebari, the hostname alone is enough to derive the OIDC settings."""

    def test_auth_type(self, render):
        assert render().env("NEBI_AUTH_TYPE") == "oidc"

    def test_issuer_is_derived_from_the_hostname(self, render):
        assert render().env("NEBI_AUTH_OIDC_ISSUER_URL") == "https://keycloak.example.com/realms/nebari"

    def test_discovery_uses_the_in_cluster_service(self, render):
        assert (
            render().env("NEBI_AUTH_OIDC_DISCOVERY_URL")
            == "http://keycloak-keycloakx-http.keycloak.svc.cluster.local:8080/realms/nebari"
        )

    def test_client_id_is_the_public_client(self, render):
        assert render().env("NEBI_AUTH_OIDC_CLIENT_ID") == CLIENT_ID

    def test_admin_groups(self, render):
        assert render().env("NEBI_AUTH_OIDC_ADMIN_GROUPS") == "admin,nebi-admin"

    def test_scopes_are_left_to_nebi(self, render):
        assert render().env_var("NEBI_AUTH_OIDC_SCOPES") is None

    def test_no_settings_of_the_old_server(self, render):
        manifests = render()
        for name in (
            "NEBI_AUTH_JWT_SECRET",
            "NEBI_AUTH_OIDC_CLIENT_SECRET",
            "NEBI_AUTH_OIDC_REDIRECT_URL",
            "NEBI_AUTH_PROXY_ADMIN_GROUPS",
            "NEBI_QUEUE_TYPE",
            "NEBI_SERVER_MODE",
            "NEBI_STORAGE_WORKSPACES_DIR",
        ):
            assert manifests.env_var(name) is None, name
        assert "args" not in manifests.container
        assert manifests.find("PersistentVolumeClaim") == []


class TestOIDCOverrides:
    def test_explicit_values_win(self, render):
        manifests = render(
            {
                "auth.oidc.issuerURL": "https://idp.example.org/realms/acme",
                "auth.oidc.discoveryURL": "http://idp.internal/realms/acme",
                "auth.oidc.clientID": "nebi",
                "auth.oidc.scopes": "openid,profile,email,groups",
                "auth.adminGroups": "platform-admins",
            }
        )
        assert manifests.env("NEBI_AUTH_OIDC_ISSUER_URL") == "https://idp.example.org/realms/acme"
        assert manifests.env("NEBI_AUTH_OIDC_DISCOVERY_URL") == "http://idp.internal/realms/acme"
        assert manifests.env("NEBI_AUTH_OIDC_CLIENT_ID") == "nebi"
        assert manifests.env("NEBI_AUTH_OIDC_SCOPES") == "openid,profile,email,groups"
        assert manifests.env("NEBI_AUTH_OIDC_ADMIN_GROUPS") == "platform-admins"

    def test_keycloak_hostname_realm_and_base_path(self, render):
        manifests = render(
            {
                "keycloak.hostname": "sso.example.org",
                "keycloak.realm": "acme",
                "keycloak.basePath": "/auth",
            }
        )
        assert manifests.env("NEBI_AUTH_OIDC_ISSUER_URL") == "https://sso.example.org/auth/realms/acme"

    def test_in_cluster_discovery_honours_the_base_path(self, render):
        manifests = render({"keycloak.basePath": "/auth"})
        assert (
            manifests.env("NEBI_AUTH_OIDC_DISCOVERY_URL")
            == "http://keycloak-keycloakx-http.keycloak.svc.cluster.local:8080/auth/realms/nebari"
        )


class TestWithoutNebari:
    def test_oidc_needs_an_issuer_and_a_client(self, render_error):
        stderr = render_error({"nebariapp.enabled": "false"}, defaults=False)
        assert "auth.oidc.issuerURL and auth.oidc.clientID are required" in stderr

    def test_explicit_oidc(self, render):
        manifests = render(
            {
                "nebariapp.enabled": "false",
                "auth.oidc.issuerURL": "https://idp.example.org",
                "auth.oidc.clientID": "nebi",
            },
            defaults=False,
        )
        assert manifests.env("NEBI_AUTH_OIDC_ISSUER_URL") == "https://idp.example.org"
        assert manifests.env("NEBI_AUTH_OIDC_CLIENT_ID") == "nebi"
        # No in-cluster Keycloak is assumed outside Nebari.
        assert manifests.env_var("NEBI_AUTH_OIDC_DISCOVERY_URL") is None
        assert manifests.find("NebariApp") == []
        assert manifests.find("Job", name_suffix="-client-bootstrap") == []

    def test_dummy_auth_for_local_development(self, render):
        manifests = render({"nebariapp.enabled": "false", "auth.type": "dummy"}, defaults=False)
        assert manifests.env("NEBI_AUTH_TYPE") == "dummy"
        assert manifests.env_var("NEBI_AUTH_OIDC_ISSUER_URL") is None
        assert manifests.env_var("NEBI_AUTH_OIDC_CLIENT_ID") is None

    def test_unknown_auth_type(self, render_error):
        assert 'auth.type must be "oidc" or "dummy"' in render_error({"auth.type": "basic"})


class TestDatabase:
    def test_embedded_postgres(self, render):
        manifests = render()
        assert manifests.env("NEBI_DATABASE_DRIVER") == "postgres"
        assert f"host={FULLNAME}-postgres" in manifests.env("NEBI_DATABASE_DSN")
        secret_ref = manifests.env_var("POSTGRES_PASSWORD")["valueFrom"]["secretKeyRef"]
        assert secret_ref == {"name": FULLNAME, "key": "postgres-password"}
        assert manifests.get("StatefulSet", name=f"{FULLNAME}-postgres")
        assert manifests.get("Job", name=f"{FULLNAME}-secret-init")

    def test_external_database(self, render):
        manifests = render(
            {"postgres.enabled": "false", "externalDatabase.dsnSecretName": "nebi-db"}
        )
        secret_ref = manifests.env_var("NEBI_DATABASE_DSN")["valueFrom"]["secretKeyRef"]
        assert secret_ref == {"name": "nebi-db", "key": "dsn"}
        assert manifests.find("StatefulSet") == []
        assert manifests.find("Job", name=f"{FULLNAME}-secret-init") == []

    def test_external_database_needs_a_secret(self, render_error):
        assert "externalDatabase.dsnSecretName" in render_error({"postgres.enabled": "false"})


class TestBasePath:
    def test_root_by_default(self, render):
        manifests = render()
        assert manifests.env_var("NEBI_SERVER_BASE_PATH") is None
        assert manifests.container["readinessProbe"]["httpGet"]["path"] == "/api/v1/health"

    def test_probes_follow_the_base_path(self, render):
        manifests = render({"server.basePath": "/nebi"})
        assert manifests.env("NEBI_SERVER_BASE_PATH") == "/nebi"
        assert manifests.container["readinessProbe"]["httpGet"]["path"] == "/nebi/api/v1/health"
        assert manifests.container["livenessProbe"]["httpGet"]["path"] == "/nebi/api/v1/health"


class TestNebariApp:
    def test_the_gateway_enforces_no_login(self, render):
        spec = render().get("NebariApp")["spec"]
        assert spec["auth"] == {"enabled": False}
        assert spec["routing"] == {"routes": [{"pathPrefix": "/"}]}
        assert spec["hostname"] == "nebi.example.com"
        assert spec["service"] == {"name": FULLNAME, "port": 80}


class TestClientBootstrap:
    NAME = f"{NAMESPACE}-{FULLNAME}-client-bootstrap"

    def _env(self, manifests):
        job = manifests.get("Job", name=self.NAME)
        container = job["spec"]["template"]["spec"]["containers"][0]
        return {var["name"]: var for var in container["env"]}

    def test_runs_next_to_the_admin_secret(self, render):
        manifests = render()
        job = manifests.get("Job", name=self.NAME)
        assert job["metadata"]["namespace"] == "keycloak"
        assert job["metadata"]["annotations"]["helm.sh/hook"] == "post-install,post-upgrade"
        config_map = manifests.get("ConfigMap", name=self.NAME)
        assert config_map["metadata"]["namespace"] == "keycloak"
        assert "def ensure_client(" in config_map["data"]["keycloak_client_bootstrap.py"]

    def test_registers_the_client_nebi_is_configured_with(self, render):
        manifests = render()
        env = self._env(manifests)
        assert env["NEBI_CLIENT_ID"]["value"] == manifests.env("NEBI_AUTH_OIDC_CLIENT_ID") == CLIENT_ID
        assert env["NEBI_AUDIENCE_SCOPE"]["value"] == f"{CLIENT_ID}-audience"
        assert env["NEBI_PUBLIC_URL"]["value"] == "https://nebi.example.com"
        assert env["KEYCLOAK_URL"]["value"] == "http://keycloak-keycloakx-http.keycloak.svc.cluster.local:8080"
        assert env["KEYCLOAK_REALM"]["value"] == "nebari"
        assert env["KEYCLOAK_ADMIN_PASSWORD"]["valueFrom"]["secretKeyRef"] == {
            "name": "keycloak-admin-credentials",
            "key": "admin-password",
        }

    def test_public_url_includes_the_base_path(self, render):
        env = self._env(render({"server.basePath": "/nebi"}))
        assert env["NEBI_PUBLIC_URL"]["value"] == "https://nebi.example.com/nebi"

    def test_custom_client_and_scope(self, render):
        env = self._env(
            render({"auth.oidc.clientID": "nebi", "keycloak.clientBootstrap.audienceScope": "nebi-aud"})
        )
        assert env["NEBI_CLIENT_ID"]["value"] == "nebi"
        assert env["NEBI_AUDIENCE_SCOPE"]["value"] == "nebi-aud"

    def test_can_be_turned_off(self, render):
        manifests = render({"keycloak.clientBootstrap.enabled": "false"})
        assert manifests.find("Job", name=self.NAME) == []
        assert manifests.find("ConfigMap", name=self.NAME) == []

    def test_not_rendered_with_dummy_auth(self, render):
        assert render({"auth.type": "dummy"}).find("Job", name=self.NAME) == []
