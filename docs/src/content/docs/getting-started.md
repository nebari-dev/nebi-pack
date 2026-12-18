---
title: Getting started
description: Install the Nebari Nebi Pack Helm chart on a Nebari cluster and open Nebi for the first time.
---

:::caution
The image this chart pins is a build of the unreleased `ux-rework-dev` branch of
[nebari-dev/nebi](https://github.com/nebari-dev/nebi). A Nebi client or server from before the
rework does not interoperate with one after it.
:::

## Prerequisites

- A Kubernetes cluster running [Nebari](https://www.nebari.dev/) with the
  [nebari-operator](https://github.com/nebari-dev/nebari-operator) installed. It provides the
  `NebariApp` CRD (`reconcilers.nebari.dev/v1`) the chart emits, and turns it into routing, TLS,
  and a landing-page tile.
- A Keycloak realm the cluster's users log in to (`nebari` by default), reachable in the cluster
  at `keycloak-keycloakx-http.keycloak.svc.cluster.local:8080` (`keycloak.serviceHost`).
- The Keycloak admin credentials Secret Nebari creates: `keycloak-admin-credentials` in the
  `keycloak` namespace, with the password under `admin-password` (`keycloak.clientBootstrap.*`).
  The chart runs a Job in that namespace to register Nebi's client, so whoever installs the chart
  needs permission to create a ConfigMap and a Job there.
- Helm 3.17+ (required for nebari-app subchart).
- One DNS name pointing at the cluster gateway, for Nebi.
- A default StorageClass, or a name to pass for `postgres.storage.storageClassName`, for the
  embedded PostgreSQL.

## Install

The chart is published to the central Nebari Helm repository:

```bash
helm repo add nebari https://raw.githubusercontent.com/nebari-dev/helm-repository/gh-pages/
helm repo update
```

It is also available as an OCI artifact, which needs no `helm repo add`:

```bash
helm install nebi oci://quay.io/nebari/charts/nebari-nebi-pack --version <version>
```

On a stock Nebari cluster a hostname is the only value you need:

```yaml
# nebi-values.yaml
nebariapp:
  hostname: nebi.example.com
```

```bash
helm install nebi nebari/nebari-nebi-pack \
  --namespace nebi --create-namespace \
  -f nebi-values.yaml
```

Everything else is derived. With `nebariapp.hostname: nebi.example.com`, release name `nebi` and
namespace `nebi`, the chart resolves:

| Setting | Derived value |
| --- | --- |
| Keycloak hostname | `keycloak.example.com`: `keycloak.` plus the base domain of the hostname |
| OIDC issuer | `https://keycloak.example.com/realms/nebari` |
| OIDC discovery | `http://keycloak-keycloakx-http.keycloak.svc.cluster.local:8080/realms/nebari` |
| OIDC client ID | `nebi-nebi-nebari-nebi-pack-public`: `<namespace>-<fullname>-public` |
| Audience client scope | `nebi-nebi-nebari-nebi-pack-public-audience`: `<client ID>-audience` |
| UI redirect URI | `https://nebi.example.com/auth/callback` |

If your cluster does not follow those conventions, override the pieces that differ. See
[Helm values](/helm-values/).

## The Keycloak client is registered for you

Nebi's UI, the `nebi` CLI and the desktop app all sign in with one public Keycloak client. The
nebari-operator does not provision it (the `NebariApp` is rendered with `auth.enabled: false`), so
the chart does: after each install and upgrade a Job in the `keycloak` namespace creates or
updates the client, a client scope that adds the client ID to the audience of access tokens, and
the `groups` claim. Running it again changes nothing when the client is already as it should be.

The Job is named `<namespace>-<fullname>-client-bootstrap`. It is deleted a day after it finishes,
and replaced on the next install or upgrade. See
[Architecture & auth](/architecture/#the-keycloak-client) for what it creates.

## Secrets are generated for you

When the embedded PostgreSQL is enabled, Nebi needs a database password. You do not supply it.
The chart ships a `secret-init` Job that creates it on first install, in a Secret named after the
chart fullname under the key `postgres-password`, and skips if the Secret already exists, so
re-installs and upgrades keep the same value.

The Job is annotated as an ArgoCD `PreSync` hook. That is deliberate: ArgoCD renders Helm
templates client-side, so `lookup()` always returns nil and `randAlphaNum` would mint a new
password on every sync. Generating it in a Job keeps the Secret outside the Helm-managed resource
set, where ArgoCD will not diff or overwrite it.

There is nothing else to generate: the server mints no tokens, so it has no signing secret, and
its Keycloak client is public, so it has no client secret.

## Verify

```bash
kubectl -n nebi get pods
kubectl -n nebi get nebariapp
kubectl -n keycloak logs job/nebi-nebi-nebari-nebi-pack-client-bootstrap
curl -fsS https://nebi.example.com/api/v1/health
curl -fsS https://nebi.example.com/api/v1/auth/config
```

The Job's log ends with `nebi client nebi-nebi-nebari-nebi-pack-public is ready in realm nebari`.
`/api/v1/auth/config` reports the issuer and the client ID that clients sign in with; they should
match the derived values above.

The `NebariApp` is what tells the platform this service exists. Once the operator reconciles it,
Nebi is routed at your hostname, has a certificate, and appears as a tile on the Nebari landing
page under the **Platform** category.

Browse to `https://nebi.example.com`. Nebi serves its UI itself, and the UI sends you to Keycloak
to sign in. Members of the `admin` or `nebi-admin` groups are Nebi admins, who can read, push to
and delete every project on the server; change the groups with `auth.adminGroups`.

To connect the `nebi` CLI or the desktop app to the server, see the
[Nebi server documentation](https://github.com/nebari-dev/nebi/blob/ux-rework-dev/docs/src/content/docs/server-setup.md).

## Common adjustments

**Use an external database.** Turn off the embedded PostgreSQL and name a Secret that holds the
DSN of your own:

```yaml
postgres:
  enabled: false
externalDatabase:
  dsnSecretName: nebi-db
```

The Secret must exist in the release namespace and hold the DSN under the key `dsn` (change the
key with `externalDatabase.dsnSecretKey`), for example
`host=db.example.com port=5432 user=nebi password=... dbname=nebi sslmode=require`. The chart
refuses to render with `postgres.enabled: false` and no `externalDatabase.dsnSecretName`. The
database must be new and empty: the server refuses to start on one that a Nebi server older than
the rework used.

**Size the database volume.** The embedded PostgreSQL holds everything the server stores; 10Gi is
the default:

```yaml
postgres:
  storage:
    size: 50Gi
    storageClassName: fast-ssd
```

**Change who is an admin.** List the identity-provider groups whose members are Nebi admins,
comma-separated:

```yaml
auth:
  adminGroups: "platform-admins"
```

**Use a Keycloak the chart may not administer.** Turn off the client bootstrap Job and create the
client by hand, as the
[Nebi server documentation](https://github.com/nebari-dev/nebi/blob/ux-rework-dev/docs/src/content/docs/server-setup.md)
describes:

```yaml
keycloak:
  clientBootstrap:
    enabled: false
```

**Deploy outside Nebari.** Without the operator there is no `NebariApp` to emit:

```yaml
nebariapp:
  enabled: false
auth:
  oidc:
    issuerURL: https://idp.example.org/realms/acme
    clientID: nebi
```

This also drops the client bootstrap Job, and nothing is derived from a hostname any more:
`auth.oidc.issuerURL` and `auth.oidc.clientID` are required, and the chart refuses to render
without them. You are then responsible for routing and for creating the client in your identity
provider.

**Trust a private CA.** When the identity provider's certificate is signed by a CA that is not in
the container's default trust store, Nebi cannot fetch the provider's discovery document and keys
until that CA is trusted:

```yaml
orgCABundle:
  configMapName: org-ca-bundle
```

See [Helm values](/helm-values/#tls-trust) for the ConfigMap's required shape.

## Upgrading

```bash
helm upgrade nebi nebari/nebari-nebi-pack --namespace nebi -f nebi-values.yaml
```

The Nebi pod holds no volume, so the Deployment uses the `RollingUpdate` strategy and pods are
replaced one at a time. The client bootstrap Job runs again after each upgrade and changes nothing
when the Keycloak client is already as it should be.

A release that ran a Nebi server from before the rework cannot keep its database. The reworked
server needs a new, empty one: it refuses to start on a database the old server used, and changes
nothing in it. The chart does not migrate or clear the old database.
