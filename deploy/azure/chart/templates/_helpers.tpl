{{/* Deployment selectors stay immutable across releases and profile changes. */}}
{{- define "frost.labels" -}}
app.kubernetes.io/name: frost
app.kubernetes.io/instance: {{ .Release.Name | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service | quote }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | quote }}
{{- end -}}

{{/* Pin every replica to the same artifact throughout a calibration sweep. */}}
{{- define "frost.image" -}}
{{- $values := index . 0 -}}
{{- $name := index . 1 -}}
{{- if $values.digests -}}
{{ printf "%s/%s@%s" $values.registry $name (index $values.digests $name) | quote }}
{{- else -}}
{{ printf "%s/%s:%s" $values.registry $name $values.tag | quote }}
{{- end -}}
{{- end -}}
