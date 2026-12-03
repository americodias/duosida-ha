# Contributing

Issues and pull requests are welcome. For a bug, include your Home Assistant version, the integration version, the charger model and firmware, and the debug logs (see the README). Remove the charger's serial number and your IP addresses first.

## Development

The tests use a fake client that returns the real `duosida_ev` model objects, so they run without a charger. Never test against a charger that someone is charging a car with.

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python 'pytest-homeassistant==2026.12.0' \
  'duosida-ev==0.2.3' pytest-cov mypy

.venv/bin/python -m pytest -q --cov=custom_components.duosida_ev
uvx ruff@0.14.5 check custom_components tests
uvx black@25.11.0 --check custom_components tests
.venv/bin/python -m mypy custom_components/duosida_ev
```

To test against the oldest supported Home Assistant, make a second venv with `pytest-homeassistant==2026.11.0` and run pytest with `-p no:respx` (that release imports `httpx` too early otherwise).

## Pull requests

- One change per pull request, with tests.
- Don't change entity unique IDs or status values without a migration and a note in the changelog: automations depend on them.
- English strings go in `translations/en.json`; add the same keys to the other languages.
