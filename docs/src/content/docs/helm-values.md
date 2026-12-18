---
title: Helm values
description: Every value the nebari-nebi-pack chart accepts, and what each one derives when left empty.
---

`nebari-nebi-pack` is a Helm chart with the official `nebari-app` chart as a subchart. To see the shipped defaults for the version
you are installing:

```bash
helm show values oci://quay.io/nebari/charts/nebari-nebi-pack --version <version>
```

Many values default to `""` and are *derived* rather than empty. The derivations all assume a
stock Nebari deployment, so overriding them is only necessary when your cluster differs.

## Required values

| Value | Purpose |
| --- | --- |
| `nebariapp.hostname` | Public hostname for Nebi. Required whenever `nebariapp.enabled` is `true` (the default): the chart refuses to render without it. Also the base for the derived Keycloak hostname and for the redirect URI registered in Keycloak. |
| `externalDatabase.dsnSecretName` | Required when `postgres.enabled` is `false`. |
| `auth.oidc.issuerURL`, `auth.oidc.clientID` | Required when `nebariapp.enabled` is `false` and `auth.type` is `oidc`, as nothing is derived from a hostname then. |

## Nebari integration

The `nebariapp.*` tree is passed to the official `nebari-app` chart's `nebariApp` template
(https://github.com/nebari-dev/nebari-operator/tree/main/charts/nebari-app) with templating enabled.
It becomes a `NebariApp` resource (`reconcilers.nebari.dev/v1`) that the nebari-operator turns into
routing, TLS, and a landing-page tile.

| Value | Default | Purpose |
| --- | --- | --- |
| `nebariapp.enabled` | `true` | Set `false` to deploy outside Nebari. No `NebariApp` and no client bootstrap Job are rendered, the OIDC settings are no longer derived, and routing becomes your responsibility. |
| `nebariapp.hostname` | none | Required. See above. |
| `nebariapp.service.name` | chart fullname | Service the `NebariApp` routes to. Defaults to the chart fullname template. |
| `nebariapp.service.port` | `80` | Service port to route to. |
| `nebariapp.routing.routes` | `[{pathPrefix: /}]` | Paths routed to Nebi. The UI and the API are both under this one route. |

### Auth

| Value | Default | Purpose |
| --- | --- | --- |
| `nebariapp.auth.enabled` | `false` | Keep `false`. The operator then provisions no Keycloak client and the gateway enforces no login for Nebi. Nebi verifies the access token of every API request itself and its UI signs the user in from the browser, so a gateway login would only add a second one, and it would block the CLI and the desktop app, which send bearer tokens. The client Nebi signs in with is registered by [`keycloak.clientBootstrap`](#keycloak-client-bootstrap). |

### Landing page

Controls whether and how Nebi appears on the Nebari landing page portal.

| Value | Default |
| --- | --- |
| `nebariapp.landingPage.enabled` | `true` |
| `nebariapp.landingPage.displayName` | `Nebi` |
| `nebariapp.landingPage.description` | `Share and version Pixi environments with your team` |
| `nebariapp.landingPage.icon` | the Nebi icon on GitHub |
| `nebariapp.landingPage.category` | `Platform` |
| `nebariapp.landingPage.priority` | `10` |
| `nebariapp.landingPage.externalUrl` | unset, which defaults to the hostname |
| `nebariapp.landingPage.healthCheck.enabled` | `true` |
| `nebariapp.landingPage.healthCheck.path` | `/api/v1/health` |
| `nebariapp.landingPage.healthCheck.intervalSeconds` | `30` |
| `nebariapp.landingPage.healthCheck.timeoutSeconds` | `5` |

## Application

| Value | Default | Purpose |
| --- | --- | --- |
| `image.repository` | `quay.io/nebari/nebi` | Nebi image. |
| `image.tag` | `sha-3d72512` | A build of the `ux-rework-dev` branch of [nebari-dev/nebi](https://github.com/nebari-dev/nebi). Nothing is released from that branch yet, so the tag is a commit build rather than a version. |
| `image.pullPolicy` | `IfNotPresent` | |
| `replicaCount` | `1` | Number of Nebi pods. |
| `strategy.type` | `RollingUpdate` | The server holds no volume, so pods can be replaced one at a time. |
| `server.port` | `8460` | Container port (`NEBI_SERVER_PORT`). |
| `server.basePath` | `""` | Prefix of every route, such as `/nebi`, for a server that shares its hostname with other applications. Empty serves at the root. Sets `NEBI_SERVER_BASE_PATH`. |
| `log.format` | `json` | |
| `log.level` | `info` | |
| `resources` | `{}` | Unset by default; the file shows a commented-out starting point. |

The Deployment's liveness and readiness probes call `<server.basePath>/api/v1/health`, and the
redirect URI registered in Keycloak includes `server.basePath`. The landing page health check does
not follow it: `nebariapp.landingPage.healthCheck.path` is a separate value.

## Auth and OIDC

Nebi is an OIDC resource server: it accepts access tokens issued by an OpenID Connect provider
and mints none itself. A token is accepted when its `iss` equals `auth.oidc.issuerURL` and its
`aud` lists `auth.oidc.clientID`. The `auth.oidc.*` values are only used when `auth.type` is
`oidc`.

| Value | Default | Purpose |
| --- | --- | --- |
| `auth.type` | `oidc` | `oidc` or `dummy`; anything else fails the render. `dummy` is for development and tests only: any JWT with a `user` claim is believed and nothing in it is verified, so anyone who can reach the server can act as any user. Never use it for a deployment. |
| `auth.adminGroups` | `admin,nebi-admin` | Identity-provider groups whose members are Nebi admins, comma-separated. An admin can read, push to and delete every project on the server. Sets `NEBI_AUTH_OIDC_ADMIN_GROUPS`. |
| `auth.oidc.issuerURL` | `""` | Must equal the `iss` claim of access tokens. Empty derives `https://<keycloak.hostname><keycloak.basePath>/realms/<keycloak.realm>`. |
| `auth.oidc.discoveryURL` | `""` | For split-horizon clusters where the public issuer is unreachable from in-cluster pods. Nebi fetches `.well-known/openid-configuration` here while still validating the token `iss` against `issuerURL`. See below for what empty derives. |
| `auth.oidc.clientID` | `""` | The public client the UI, the CLI and the desktop app sign in with. Access tokens must list it in `aud`. Empty derives `<release namespace>-<fullname>-public`. The client bootstrap Job registers a client with this ID. |
| `auth.oidc.scopes` | `""` | Scopes the clients request, comma-separated. Empty uses Nebi's default, `openid,profile,email`. Add `groups` for a provider that only releases the `groups` claim when it is requested. |

### Keycloak

Used to derive the OIDC URLs when they are not set explicitly, and by the client bootstrap Job.

| Value | Default | Purpose |
| --- | --- | --- |
| `keycloak.hostname` | `""` | Public Keycloak hostname. Empty derives `keycloak.<base domain of nebariapp.hostname>`. |
| `keycloak.serviceHost` | `keycloak-keycloakx-http.keycloak.svc.cluster.local:8080` | In-cluster Keycloak service (`host:port`) used to derive `discoveryURL` and the address the client bootstrap Job calls. Matches the codecentric/keycloakx Service naming of the canonical Nebari deploy (release `keycloak`, namespace `keycloak`). |
| `keycloak.basePath` | `""` | Path prefix Keycloak is served under (`KC_HTTP_RELATIVE_PATH`), such as `/auth`. Empty for the default. |
| `keycloak.realm` | `nebari` | Realm name. |

### Keycloak client bootstrap

A Job that registers Nebi's OIDC client in the realm after each install and upgrade (Helm
`post-install` and `post-upgrade` hooks), by running `files/keycloak_client_bootstrap.py` against
the Keycloak admin API. It creates or updates:

- the public client `auth.oidc.clientID`: authorization code with PKCE for the UI (redirect URI
  `https://<nebariapp.hostname><server.basePath>/auth/callback`) and the device authorization
  grant for the CLI and the desktop app;
- the client scope `audienceScope`, whose mapper adds the client ID to `aud` of access tokens. It
  is a default scope of Nebi's client. Give the same scope to another Keycloak client and Nebi
  accepts that client's tokens too, which is what the
  [data-science-pack](https://github.com/nebari-dev/data-science-pack) does for JupyterHub;
- the `groups` claim, through the realm's `groups` client scope when it exists (Nebari creates
  it), else through a mapper on the client.

The Job is rendered only when `nebariapp.enabled` is `true` and `auth.type` is `oidc`.

| Value | Default | Purpose |
| --- | --- | --- |
| `keycloak.clientBootstrap.enabled` | `true` | Set `false` for a Keycloak this chart may not administer, and create the client by hand, as the [Nebi server documentation](https://github.com/nebari-dev/nebi/blob/ux-rework-dev/docs/src/content/docs/server-setup.md) describes. |
| `keycloak.clientBootstrap.namespace` | `keycloak` | Namespace the Job runs in. It reads the admin password from a Secret there, so it has to be the namespace that holds it. |
| `keycloak.clientBootstrap.adminSecretName` | `keycloak-admin-credentials` | Secret with the password of a Keycloak admin of the master realm. The default is what Nebari creates. |
| `keycloak.clientBootstrap.adminSecretKey` | `admin-password` | The key the password is under. |
| `keycloak.clientBootstrap.adminUser` | `admin` | The admin's username. |
| `keycloak.clientBootstrap.audienceScope` | `""` | Name of the client scope that adds Nebi's client ID to `aud`. Empty derives `<auth.oidc.clientID>-audience`. |
| `keycloak.clientBootstrap.image.repository` | `python` | The script uses only the standard library, so it runs in a plain Python image. |
| `keycloak.clientBootstrap.image.tag` | `3.13-alpine` | |
| `keycloak.clientBootstrap.image.pullPolicy` | `IfNotPresent` | |
| `keycloak.clientBootstrap.waitSeconds` | `300` | Seconds to wait for Keycloak to answer before the Job fails. |

### What the derivations produce

Installing with `--namespace nebi`, release name `nebi`, and
`nebariapp.hostname: nebi.example.com` yields, on the Nebi container:

```
NEBI_AUTH_TYPE                oidc
NEBI_AUTH_OIDC_ADMIN_GROUPS   admin,nebi-admin
NEBI_AUTH_OIDC_ISSUER_URL     https://keycloak.example.com/realms/nebari
NEBI_AUTH_OIDC_DISCOVERY_URL  http://keycloak-keycloakx-http.keycloak.svc.cluster.local:8080/realms/nebari
NEBI_AUTH_OIDC_CLIENT_ID      nebi-nebi-nebari-nebi-pack-public
```

and on the client bootstrap Job `nebi-nebi-nebari-nebi-pack-client-bootstrap` in the `keycloak`
namespace:

```
KEYCLOAK_URL         http://keycloak-keycloakx-http.keycloak.svc.cluster.local:8080
KEYCLOAK_REALM       nebari
NEBI_CLIENT_ID       nebi-nebi-nebari-nebi-pack-public
NEBI_AUDIENCE_SCOPE  nebi-nebi-nebari-nebi-pack-public-audience
NEBI_PUBLIC_URL      https://nebi.example.com
```

`discoveryURL` has three levels of precedence: an explicit `auth.oidc.discoveryURL`; otherwise
`https://<keycloak.hostname><keycloak.basePath>/realms/<realm>` if `keycloak.hostname` is set;
otherwise the in-cluster `keycloak.serviceHost` URL shown above. `NEBI_AUTH_OIDC_DISCOVERY_URL` is
set when `nebariapp.enabled` is `true` or `auth.oidc.discoveryURL` is given: outside Nebari no
in-cluster Keycloak is assumed. `NEBI_AUTH_OIDC_SCOPES` is set only when `auth.oidc.scopes` is.

## TLS trust

| Value | Default | Purpose |
| --- | --- | --- |
| `orgCABundle.configMapName` | `""` | Mounts a ConfigMap of CA certificates into the pod and sets `SSL_CERT_FILE` to `/etc/ssl/certs/org-ca.crt`. |
| `orgCABundle.key` | `ca-bundle.crt` | The key in that ConfigMap holding the PEM-encoded certificates. |

Needed when the identity provider's certificate is signed by a CA that is not in the container's
default trust store. Without it, fetching the provider's discovery document and keys fails.

The bundle replaces the container's default trust store, so it should include the public roots
too.

The ConfigMap must already exist in the release namespace and hold one or more PEM-encoded CA
certificates under `orgCABundle.key` (`ca-bundle.crt` by default):

```bash
kubectl create configmap org-ca-bundle -n nebi \
  --from-file=ca-bundle.crt=/path/to/corporate-ca.pem
```

On Nebari, trust-manager projects the cluster's CA bundle into every namespace as the ConfigMap
`nebari-trust-bundle` with the key `ca-certificates.crt`. It includes the public roots, the
cluster's own CA on self-signed clusters, and any org CA:

```yaml
orgCABundle:
  configMapName: nebari-trust-bundle
  key: ca-certificates.crt
```

When `configMapName` is empty (the default), no mount is added and `SSL_CERT_FILE` is not set.

## Embedded PostgreSQL

The server keeps everything in its database. It needs a new, empty one: it refuses to start on a
database that a Nebi server older than the rework used, and changes nothing in it.

| Value | Default | Purpose |
| --- | --- | --- |
| `postgres.enabled` | `true` | Deploys a single-instance PostgreSQL StatefulSet. Set `false` to use your own database through `externalDatabase.*`. |
| `postgres.image.repository` | `postgres` | |
| `postgres.image.tag` | `16` | |
| `postgres.image.pullPolicy` | `IfNotPresent` | |
| `postgres.storage.size` | `10Gi` | |
| `postgres.storage.storageClassName` | `""` | Empty uses the cluster default. |
| `postgres.resources` | `{}` | |

The generated DSN points at the `<fullname>-postgres` Service with `sslmode=disable` (in-cluster
traffic) and interpolates the password from the generated Secret rather than embedding it.

## External database

Used when `postgres.enabled` is `false`. The DSN is read from a Secret, as it holds the password,
and becomes `NEBI_DATABASE_DSN`.

| Value | Default | Purpose |
| --- | --- | --- |
| `externalDatabase.dsnSecretName` | `""` | Secret in the release namespace that holds the DSN. Required when `postgres.enabled` is `false`: the chart refuses to render without it. |
| `externalDatabase.dsnSecretKey` | `dsn` | The key the DSN is under. |

An example DSN:

```
host=db.example.com port=5432 user=nebi password=... dbname=nebi sslmode=require
```

## Service, service account, overrides

| Value | Default |
| --- | --- |
| `service.type` | `ClusterIP` |
| `service.port` | `80` |
| `service.targetPort` | `8460` |
| `serviceAccount.create` | `true` |
| `serviceAccount.name` | `""`, which derives the fullname |
| `serviceAccount.annotations` | `{}` |
| `nameOverride` / `fullnameOverride` | `""`, the standard Helm name overrides |

## Values you do not set

The PostgreSQL password is generated by the chart's `secret-init` Job on first install and reused
on every upgrade. There is no value for it. See
[Getting started](/getting-started/#secrets-are-generated-for-you).

There are no values for a token signing secret or an OIDC client secret either: the server mints
no tokens and its Keycloak client is public.
