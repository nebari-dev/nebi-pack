---
title: Nebi Pack
description: The Nebi team server for Nebari. One Helm chart deploys Nebi and an embedded PostgreSQL and registers Nebi's sign-in client in Keycloak.
---

The Nebari Nebi Pack deploys the **[Nebi](https://github.com/nebari-dev/nebi)** team server onto a
[Nebari](https://www.nebari.dev/) cluster. Nebi is where a team shares and versions its Pixi
environments: the server keeps Nebi projects and their versions, clients push versions to it and
pull them from it, and it has its own web UI. Users sign in through Keycloak; operators get one
Helm chart that deploys Nebi and its database, registers Nebi's client in Keycloak, and hands
routing, TLS, and the landing-page tile to the
[nebari-operator](https://github.com/nebari-dev/nebari-operator).

Other applications on the cluster can call Nebi for a signed-in user. The chart creates a Keycloak
client scope that adds Nebi to the audience of access tokens, and a client that takes that scope
gets tokens Nebi accepts. The [data-science-pack](https://github.com/nebari-dev/data-science-pack)
uses it so that JupyterHub users reach Nebi with no second sign-in.

:::caution
This chart deploys the reworked Nebi server, which is not released yet: the image pinned in
`values.yaml` is a build of the `ux-rework-dev` branch of
[nebari-dev/nebi](https://github.com/nebari-dev/nebi). A Nebi client or server from before the
rework does not interoperate with one after it.
:::

## What ships today

| Component | What it is | Image / chart |
| --- | --- | --- |
| Nebi | The team server (`nebi-server`) and its web UI. Keeps projects and their versions in its database, runs no environment builds and writes nothing to disk. Listens on `:8460`. | `quay.io/nebari/nebi` |
| PostgreSQL | An embedded single-instance database for everything Nebi stores, deployed as a StatefulSet. Optional: point Nebi at your own with `postgres.enabled=false` and `externalDatabase.dsnSecretName`. | `postgres:16` |
| Client bootstrap Job | Registers Nebi's public OIDC client and its audience client scope in Keycloak after each install and upgrade. | `python:3.13-alpine` |
| This chart | Renders all three, plus a `NebariApp` that gets the service routed, certificated, and put on the Nebari landing page. | `oci://quay.io/nebari/charts/nebari-nebi-pack` |

The service is exposed at a single hostname you choose:

```
https://nebi.example.com                      # the Nebi UI (signs in at Keycloak from the browser)
https://nebi.example.com/api/v1/              # the API (bearer access token, verified by Nebi)
https://nebi.example.com/api/v1/health        # health endpoint
https://nebi.example.com/api/v1/auth/config   # the issuer and client ID that clients sign in with
```

## In this guide

- **[Getting started](/getting-started/)**: install the chart on a Nebari cluster and open Nebi
  for the first time
- **[Local development](/local-development/)**: run the chart on a local k3d cluster with Tilt

## Reference pages

- **[Helm values](/helm-values/)**: every value the chart accepts, and what each one derives when
  left empty
- **[Architecture & auth](/architecture/)**: how Nebi, PostgreSQL, Keycloak, and the
  nebari-operator fit together, and why Nebi verifies access tokens itself instead of relying on a
  gateway login

## Convention over configuration

A stock Nebari install needs almost nothing beyond a hostname. `nebariapp.hostname` is the only
required value: from it the chart derives the Keycloak hostname, the OIDC issuer, and the ID of
the client it registers in Keycloak and configures Nebi with. Every derived value has an explicit
override if your cluster does not follow the convention. See [Helm values](/helm-values/).
