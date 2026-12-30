{{- define "model-gate.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "model-gate.selector" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "model-gate.labels" -}}
{{ include "model-gate.selector" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | quote }}
{{- end -}}

{{- define "model-gate.image" -}}
{{- if .Values.image.digest -}}
{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}@{{ .Values.image.digest }}
{{- else -}}
{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}
{{- end -}}
{{- end -}}

{{/* The settings, with the key files where the chart mounts them. */}}
{{- define "model-gate.settings" -}}
{{- $s := deepCopy .Values.settings -}}
{{- $_ := set $s "api_key_file" "/etc/gate-keys/api-key" -}}
{{- if .Values.apiKey.upstreamKey -}}
{{- $_ := set $s "upstream_key_file" "/etc/gate-keys/upstream-key" -}}
{{- else -}}
{{- $_ := unset $s "upstream_key_file" -}}
{{- end -}}
{{- toPrettyJson $s -}}
{{- end -}}
