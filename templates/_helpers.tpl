{{/*
Expand the name of the chart.
*/}}
{{- define "nebari-nebi-pack.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
We truncate at 63 chars because some Kubernetes name fields are limited to this (by the DNS naming spec).
If release name contains chart name it will be used as a full name.
*/}}
{{- define "nebari-nebi-pack.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "nebari-nebi-pack.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "nebari-nebi-pack.labels" -}}
helm.sh/chart: {{ include "nebari-nebi-pack.chart" . }}
{{ include "nebari-nebi-pack.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "nebari-nebi-pack.selectorLabels" -}}
app.kubernetes.io/name: {{ include "nebari-nebi-pack.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
PostgreSQL selector labels
*/}}
{{- define "nebari-nebi-pack.postgresSelectorLabels" -}}
app.kubernetes.io/name: {{ include "nebari-nebi-pack.name" . }}-postgres
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Service account name
*/}}
{{- define "nebari-nebi-pack.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "nebari-nebi-pack.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/*
PostgreSQL DSN
*/}}
{{- define "nebari-nebi-pack.postgresDSN" -}}
{{- $host := printf "%s-postgres" (include "nebari-nebi-pack.fullname" .) }}
{{- printf "host=%s port=5432 user=nebi password=$(POSTGRES_PASSWORD) dbname=nebi sslmode=disable" $host }}
{{- end }}

{{/*
Keycloak hostname used to derive the OIDC issuer. Falls back to
keycloak.<base domain of nebariapp.hostname> (the operator convention).
*/}}
{{- define "nebari-nebi-pack.keycloakHostname" -}}
{{- if .Values.keycloak.hostname -}}
{{- .Values.keycloak.hostname -}}
{{- else -}}
{{- printf "keycloak.%s" (.Values.nebariapp.hostname | default "" | splitList "." | rest | join ".") -}}
{{- end -}}
{{- end }}

{{/*
OIDC issuer URL. Uses auth.oidc.issuerURL when set, otherwise derives it from
the Keycloak hostname and keycloak.realm.
*/}}
{{- define "nebari-nebi-pack.oidcIssuerURL" -}}
{{- if .Values.auth.oidc.issuerURL -}}
{{- .Values.auth.oidc.issuerURL -}}
{{- else -}}
{{- printf "https://%s%s/realms/%s" (include "nebari-nebi-pack.keycloakHostname" .) (.Values.keycloak.basePath | default "" | trimSuffix "/") (.Values.keycloak.realm | default "nebari") -}}
{{- end -}}
{{- end }}

{{/*
OIDC discovery URL for in-cluster pod-to-Keycloak communication (split-horizon).
Order of precedence:
  1. auth.oidc.discoveryURL (explicit)
  2. https://<keycloak.hostname>/realms/<realm>
  3. http://<keycloak.serviceHost>/realms/<realm>  (in-cluster default)
The in-cluster default matches the codecentric/keycloakx Service naming
convention that every nebari deployment ships with.
*/}}
{{- define "nebari-nebi-pack.oidcDiscoveryURL" -}}
{{- $explicit := .Values.auth.oidc.discoveryURL | default "" -}}
{{- $realm := .Values.keycloak.realm | default "nebari" -}}
{{- if $explicit -}}
{{- $explicit -}}
{{- else if .Values.keycloak.hostname -}}
{{- printf "https://%s%s/realms/%s" .Values.keycloak.hostname (.Values.keycloak.basePath | default "" | trimSuffix "/") $realm -}}
{{- else -}}
{{- printf "%s/realms/%s" (include "nebari-nebi-pack.keycloakInternalURL" .) $realm -}}
{{- end -}}
{{- end }}

{{/*
OIDC client ID: the public client the UI, the CLI and the desktop app sign in
with, and the audience nebi requires in access tokens. Uses auth.oidc.clientID
when set, otherwise <release namespace>-<fullname>-public. The suffix keeps it
apart from the clients the nebari-operator names <namespace>-<name>,
<namespace>-<name>-spa and <namespace>-<name>-device.
*/}}
{{- define "nebari-nebi-pack.oidcClientID" -}}
{{- if .Values.auth.oidc.clientID -}}
{{- .Values.auth.oidc.clientID -}}
{{- else -}}
{{- printf "%s-%s-public" .Release.Namespace (include "nebari-nebi-pack.fullname" .) -}}
{{- end -}}
{{- end }}

{{/*
Name of the Keycloak client scope that adds the OIDC client ID to the audience
of access tokens.
*/}}
{{- define "nebari-nebi-pack.audienceScope" -}}
{{- .Values.keycloak.clientBootstrap.audienceScope | default (printf "%s-audience" (include "nebari-nebi-pack.oidcClientID" .)) -}}
{{- end }}

{{/*
Public URL of nebi: https://<nebariapp.hostname><server.basePath>.
*/}}
{{- define "nebari-nebi-pack.publicURL" -}}
{{- printf "https://%s%s" .Values.nebariapp.hostname (.Values.server.basePath | default "" | trimSuffix "/") -}}
{{- end }}

{{/*
In-cluster base URL of Keycloak, for the client bootstrap Job.
*/}}
{{- define "nebari-nebi-pack.keycloakInternalURL" -}}
{{- printf "http://%s%s" (.Values.keycloak.serviceHost | default "keycloak-keycloakx-http.keycloak.svc.cluster.local:8080") (.Values.keycloak.basePath | default "" | trimSuffix "/") -}}
{{- end }}

{{/*
Whether the Keycloak client bootstrap Job is rendered: only on Nebari
(nebariapp.enabled), with OIDC, and when it is not turned off. Renders "true"
or nothing.
*/}}
{{- define "nebari-nebi-pack.clientBootstrapEnabled" -}}
{{- if and .Values.nebariapp.enabled .Values.keycloak.clientBootstrap.enabled (eq (.Values.auth.type | default "oidc") "oidc") -}}
true
{{- end -}}
{{- end }}

{{/*
Path of the health endpoint, under server.basePath.
*/}}
{{- define "nebari-nebi-pack.healthPath" -}}
{{- printf "%s/api/v1/health" (.Values.server.basePath | default "" | trimSuffix "/") -}}
{{- end }}
