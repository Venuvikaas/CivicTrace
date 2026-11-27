{{/*
Expand the name of the chart.
*/}}
{{- define "civictrace.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
*/}}
{{- define "civictrace.fullname" -}}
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
{{- define "civictrace.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels
*/}}
{{- define "civictrace.labels" -}}
helm.sh/chart: {{ include "civictrace.chart" . }}
{{ include "civictrace.selectorLabels" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels
*/}}
{{- define "civictrace.selectorLabels" -}}
app.kubernetes.io/name: {{ include "civictrace.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{/*
Create the name of the service account to use
*/}}
{{- define "civictrace.serviceAccountName" -}}
{{- if .Values.serviceAccount.create }}
{{- default (include "civictrace.fullname" .) .Values.serviceAccount.name }}
{{- else }}
{{- default "default" .Values.serviceAccount.name }}
{{- end }}
{{- end }}

{{/* Operator inputs replace the former unsafe placeholder defaults. */}}
{{- define "civictrace.apiImage" -}}
{{- $repo := required "image.repository must identify the API workload" .Values.image.repository -}}
{{- $digest := required "image.digest must pin the reviewed API artifact" .Values.image.digest -}}
{{- if not (regexMatch "^sha256:[a-f0-9]{64}$" $digest) -}}
{{- fail "image.digest must be a complete sha256 digest" -}}
{{- end -}}
{{- if or (contains "@" $repo) (contains " " $repo) (regexMatch ":[^/]*$" $repo) (hasKey .Values.image "tag") -}}
{{- fail "use image.repository and image.digest without a tag or embedded reference" -}}
{{- end -}}
{{- printf "%s@%s" $repo $digest -}}
{{- end -}}

{{- define "civictrace.validate" -}}
{{- if or (hasKey .Values "secrets") (hasKey .Values "env") -}}
{{- fail "legacy inline env/secrets are unsupported; supply existingSecret references" -}}
{{- end -}}
{{- $_ := include "civictrace.apiImage" . -}}
{{- $_ := required "existingSecret.name required; this chart creates no credentials" .Values.existingSecret.name -}}
{{- if eq .Values.existingSecret.keys.runtimeDatabaseUrl .Values.existingSecret.keys.identityDatabaseUrl -}}
{{- fail "runtime and identity database secret keys must be separated" -}}
{{- end -}}
{{- if or (not (hasPrefix "https://" .Values.identity.issuer)) (not .Values.identity.audience) -}}
{{- fail "registered HTTPS OIDC issuer and API audience are required" -}}
{{- end -}}
{{- if or (not (hasPrefix "https://" .Values.storage.endpoint)) (not .Values.storage.bucket) -}}
{{- fail "HTTPS object-store endpoint and existing bucket are required" -}}
{{- end -}}
{{- if or (not .Values.networkPolicy.enabled) (not .Values.networkPolicy.ingress) (not .Values.networkPolicy.egress) -}}
{{- fail "restricted ingress and DNS/service HTTPS egress are required" -}}
{{- end -}}
{{- if or (not .Values.ingress.enabled) (not .Values.ingress.className) (not .Values.ingress.hosts) (not .Values.ingress.tls) -}}
{{- fail "ingress class, hosts and existing TLS secret references are required" -}}
{{- end -}}
{{- if and (not .Values.serviceAccount.create) (or (not .Values.serviceAccount.name) (eq .Values.serviceAccount.name "default")) -}}
{{- fail "an explicit dedicated service account is required" -}}
{{- end -}}
{{- end -}}
