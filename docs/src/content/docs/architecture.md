---
title: Architecture & auth
description: How Nebi, PostgreSQL, Keycloak, and the nebari-operator fit together, and why Nebi verifies access tokens itself instead of relying on a gateway login.
---

## One service, one hostname

The pack is deliberately small: a single Nebi Deployment (`nebi-server`), an optional PostgreSQL
StatefulSet, one `NebariApp` that tells the platform the service exists, and a Job that registers
Nebi's sign-in client in Keycloak.

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#eceafa','primaryBorderColor':'#6f63c8','primaryTextColor':'#1b1b26','lineColor':'#7b7b96','clusterBkg':'#f6f6fa','clusterBorder':'#c6c6d6','fontSize':'14px'}}}%%
flowchart LR
  U([Browser<br/>Nebi UI])
  CLI([nebi CLI<br/>desktop app])
  GW[Gateway]

  subgraph kcns["keycloak namespace"]
    direction TB
    KC[(Keycloak)]
    JOB["client bootstrap Job<br/>post-install, post-upgrade"]
    JOB -->|"registers the public client<br/>and the audience scope"| KC
  end

  subgraph ns["Release namespace"]
    direction TB
    NEBI["nebi-server :8460"]
    PG[("PostgreSQL :5432<br/>projects and versions")]
    NEBI --> PG
  end

  U -.->|"sign in: authorization code + PKCE"| KC
  CLI -.->|"sign in: device authorization grant"| KC
  U -->|"Authorization: Bearer"| GW
  CLI -->|"Authorization: Bearer"| GW
  GW -->|"path / with no gateway login"| NEBI
  NEBI -.->|"discovery document and keys"| KC
```

Nebi keeps projects and their versions in its database. It runs no environment builds and writes
nothing to disk, so there is no queue, no worker and no volume on the Nebi pod.

## What the NebariApp does

The chart emits exactly one `NebariApp`, with one route (`/`) and `auth.enabled: false`. The
[nebari-operator](https://github.com/nebari-dev/nebari-operator) turns it into routing for the
hostname, a TLS certificate and a landing-page tile. It provisions no Keycloak client for Nebi and
the gateway enforces no login.

That is deliberate:

- Nebi verifies the access token of every API request itself, and its UI signs the user in from
  the browser. A gateway login in front of it would only add a second one.
- A gateway login would block the `nebi` CLI and the desktop app, which send bearer tokens.
- The clients the operator provisions (one confidential client, plus separate `-spa` and
  `-device` ones) cannot be the single public client Nebi needs. The chart registers that client
  itself, as described under [The Keycloak client](#the-keycloak-client).

## Authentication

Nebi is an OIDC resource server. It runs with `NEBI_AUTH_TYPE=oidc`, never mints tokens and holds
no client secret. Its clients (the web UI in the browser, the `nebi` CLI and the desktop app) get
an access token from Keycloak themselves and send it with each API request as
`Authorization: Bearer`.

The server accepts a token when:

- its `iss` claim equals `auth.oidc.issuerURL`, and
- its `aud` claim lists `auth.oidc.clientID`.

Authorization is group-based. Nebi reads the caller's groups from the token's `groups` claim, and
members of the groups in `auth.adminGroups` (`admin,nebi-admin` by default) are Nebi admins. An
admin can read, push to and delete every project on the server.

`GET /api/v1/auth/config` reports the issuer and the client ID, which is how clients learn where
to sign in. A request to the API without a token gets a `401` from Nebi itself.

### The Keycloak client

All of Nebi's clients sign in with one public Keycloak client: authorization code with PKCE in the
browser, and the device authorization grant for the CLI and the desktop app. The UI's redirect URI
is `<public URL>/auth/callback`, where the public URL is `https://<nebariapp.hostname>` followed by
`server.basePath`. There is no oauth2-proxy and no gateway callback path.

The chart registers that client with a Job (`keycloak.clientBootstrap.*`) that Helm runs as a
`post-install` and `post-upgrade` hook, which ArgoCD runs as a PostSync hook. The Job runs
`files/keycloak_client_bootstrap.py` in a plain Python image, in the namespace that holds the
Keycloak admin credentials Secret (`keycloak` by default), and calls the Keycloak admin API
through the in-cluster Service. It makes sure that:

1. the public client `auth.oidc.clientID` exists, with the redirect URI, web origin, PKCE (`S256`)
   and device authorization grant Nebi needs;
2. a client scope named `<clientID>-audience` exists, with a mapper that adds the client ID to the
   `aud` claim of access tokens, and is a default scope of Nebi's client;
3. access tokens carry `groups`: through the realm's `groups` client scope when it exists (Nebari
   creates it), otherwise through a group membership mapper on the client;
4. `offline_access` is an optional scope of the client, so the CLI and the desktop app get a
   refresh token.

Every step reads before it writes, so running the Job again changes nothing when the client is
already as it should be. It never changes a client that is not public: if a confidential client
with the same ID exists, the Job fails and leaves it alone.

The Job is rendered only when `nebariapp.enabled` is `true`, `auth.type` is `oidc` and
`keycloak.clientBootstrap.enabled` is `true`. For a Keycloak this chart may not administer, turn
it off and create the client by hand, as the
[Nebi server documentation](https://github.com/nebari-dev/nebi/blob/ux-rework-dev/docs/src/content/docs/server-setup.md)
describes.

### Tokens from other clients

The audience client scope is what lets another application call Nebi on a user's behalf. Give the
scope to another Keycloak client and the access tokens that client obtains list Nebi's client ID
in `aud`, so Nebi accepts them.

That is how the [data-science-pack](https://github.com/nebari-dev/data-science-pack) lets
JupyterHub users reach Nebi with no second sign-in: see
https://github.com/nebari-dev/data-science-pack/pull/278.

### Split-horizon discovery

The issuer URL is public (`https://keycloak.example.com/realms/nebari`) but pods often cannot
resolve or reach it. So the chart separates the two jobs:

- **`issuerURL`**: what the token's `iss` claim must equal. Public.
- **`discoveryURL`**: where Nebi fetches `.well-known/openid-configuration`. On Nebari it defaults
  to the in-cluster Keycloak Service.

Nebi fetches the provider's metadata from the second while validating tokens against the first, so
token validation works without the pod reaching the public hostname. Details in
[Helm values](/helm-values/#auth-and-oidc).

## State

PostgreSQL is the only stateful piece. It holds everything the server stores. It is embedded by
default as a single-instance StatefulSet with a `ReadWriteOnce` volume (`10Gi` by default); set
`postgres.enabled=false` and name a DSN Secret in `externalDatabase.dsnSecretName` to use your own.

The server needs a new, empty database. It refuses to start on a database that a Nebi server older
than the rework used, and changes nothing in it.

The Nebi pod itself holds no volume, so the Deployment uses `strategy.type: RollingUpdate` and
pods can be replaced one at a time. On `SIGTERM` the server lets running requests finish for 30
seconds, and the pod's termination grace period is 45 seconds.

## Secret bootstrap

The PostgreSQL password is generated by a `secret-init` Job, not by Helm templating, and the Job
is annotated as an ArgoCD `PreSync` hook. It is rendered only when the embedded PostgreSQL is
enabled. It is the only secret the chart generates: the server has no signing secret and no client
secret.

The reason for a Job is a known ArgoCD behavior: ArgoCD renders Helm templates client-side, so
`lookup()` always returns nil and `randAlphaNum` would generate a fresh password on every single
sync. No combination of ArgoCD annotations reliably prevents it (see
https://github.com/argoproj/argo-cd/issues/5202 and
https://github.com/argoproj/argo-cd/issues/8551).

Creating the Secret from an idempotent Job instead means it is not part of the Helm-managed
resource set, so ArgoCD never diffs or overwrites it. The Job checks for the Secret and exits
early if it exists, so upgrades preserve the password. It runs under its own ServiceAccount with a
Role scoped to `get` and `create` on Secrets in the release namespace.

## Egress

The server builds no environments, so it has no need to reach conda-forge or PyPI. What it does
fetch is the identity provider's discovery document and signing keys. When the provider's
certificate is signed by a CA that is not in the container's default trust store, those requests
fail until the CA is trusted, which is what `orgCABundle.configMapName` is for. It mounts the
bundle and sets `SSL_CERT_FILE` to point at it. See [Helm values](/helm-values/#tls-trust).
