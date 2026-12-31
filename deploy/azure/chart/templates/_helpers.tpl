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

{{/* Require a canonical IPv4 network on older API servers as well as 1.38. */}}
{{- define "frost.checkCIDR" -}}
{{- $parts := splitList "/" . -}}
{{- $prefix := int (index $parts 1) -}}
{{- range $i, $octet := splitList "." (index $parts 0) -}}
  {{- $n := int $octet -}}
  {{- $bits := max 0 (min 8 (sub $prefix (mul $i 8))) -}}
  {{- $step := index (list 256 128 64 32 16 8 4 2 1) $bits -}}
  {{- if or (gt $n 255) (ne (toString $n) $octet) (ne (mod $n $step) 0) -}}
    {{- fail "cameraCIDR must be a canonical IPv4 network without host bits" -}}
  {{- end -}}
{{- end -}}
{{- end -}}
