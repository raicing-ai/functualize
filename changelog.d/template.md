{#-
  The towncrier template for CHANGELOG.md (ADR-051). towncrier writes the
  `## [X.Y.Z] - YYYY-MM-DD` heading itself, from `title_format`; this renders
  the sections under it, one `###` heading per type, in the order the types are
  declared in pyproject.toml.

  Each fragment becomes one bullet. Its pull request link goes on the bullet's
  last line, or on a line of its own when the entry ends in a code block or a
  nested list, where an appended link would land inside the block.
-#}
{%- set newline = "\n" -%}
{%- for section, _ in sections.items() %}
{%- if sections[section] %}
{%- for category, val in definitions.items() if category in sections[section] %}
{{- newline ~ "### " ~ definitions[category]['name'] ~ newline ~ newline }}
{%- for text, values in sections[section][category].items() %}
{%- set issues = [] %}
{%- for v in values %}{%- set _ = issues.append(v.split(": ", 1)[0]) %}{%- endfor %}
{%- set links = issues | join(", ") %}
{%- set own_line = text.rstrip().endswith("```") or ("\n  - " in text) or ("\n  * " in text) %}
{%- if links and own_line %}
{{- "- " ~ text ~ newline ~ newline ~ "  (" ~ links ~ ")" ~ newline }}
{%- elif links %}
{{- "- " ~ text ~ " (" ~ links ~ ")" ~ newline }}
{%- else %}
{{- "- " ~ text ~ newline }}
{%- endif %}
{%- endfor %}
{%- endfor %}
{%- else %}
{{- newline ~ "No user-visible changes." ~ newline }}
{%- endif %}
{%- endfor %}
{{- newline -}}
