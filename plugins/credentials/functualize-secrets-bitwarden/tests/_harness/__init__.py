"""Test-only helpers for this plugin's suites, one concern per module.

- ``fake_bws`` — the Secrets Manager SDK faked at the library boundary, usable
  in-process and inside a ``func`` child.
- ``backends`` — every way of reaching ``bw``: the fake shim and a real
  Vaultwarden.
- ``project`` — a temp project, the doors (``func``, ``FunctualizeApp``), the
  blocked second run and the leak scanner.

Nothing here is imported by the plugin itself.
"""
