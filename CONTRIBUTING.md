# Contributing

Issues and pull requests are welcome. For anything bigger than a fix, open an issue first so we can agree on the shape.

## Checks

```sh
python3.14 -m venv .venv && .venv/bin/pip install -r requirements_test.txt
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest -q
```

CI runs the same, plus hassfest and the HACS validation.

Keep the privacy promise in the README true: nothing beyond an agent's tool and state may be stored, logged or sent.

## Releasing

1. Bump `version` in `custom_components/foreman/manifest.json` and `pyproject.toml`. If the Claude Code plugin changed, bump `claude-plugin/.claude-plugin/plugin.json` too.
2. Add the release to `CHANGELOG.md`.
3. Merge to `main` with CI green.
4. Tag `vX.Y.Z` for the integration (and `plugin-vX.Y.Z` for the plugin if it changed) and push the tags.
5. Create a GitHub release for `vX.Y.Z` with its changelog entry as the notes. The Marketplace only offers full releases, not bare tags.
