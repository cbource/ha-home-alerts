# Contributing

Bug reports, alert ideas and pull requests are welcome.

## Set up

```bash
python3.14 -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest --cov
```

To try changes in Home Assistant, copy `custom_components/home_alerts` into your `config/custom_components` and restart.

## Where things live

| File | What it does |
| --- | --- |
| `suggest.py` | Suggested alerts per entity type (domain + device class) |
| `naming.py` | Categories, names and per-entity details |
| `recommend.py` | Recommended tab and one-go install |
| `group.py` | Whole-home rules (batteries, offline) |
| `engine.py` | Watches entities, quiet hours, repeats, history |
| `router.py` | Smart routing to phones, PC and the notification list |
| `convert.py` | Converts notification automations |
| `explain.py` | The read-only rule info view |
| `config_flow.py` | Setup, options and the rule wizard |
| `panel.py`, `frontend/panel.js` | The Alerts page and its websocket API |

## Screenshots

`scripts/screenshots/make.sh` renders the real Alerts page with the made-up home in `scripts/screenshots/demo.html` and writes `docs/screenshots/*.png`. It needs Node.js and Chromium (`CHROME=/path/to/chrome` if it isn't on your PATH), plus Pillow to shrink the images. Re-run it when the page changes.

## Adding a suggested alert

Add a template to `TEMPLATES` in `suggest.py`, map its kind to a category in `naming.py`, and add a test in `tests/test_suggest.py`.

## Guidelines

- Keep user-facing text in `strings.json` and `translations/en.json` (identical files).
- The panel inserts Home Assistant data with `textContent` only, never as HTML.
- Nothing personal in the repository: `tests/test_no_private_data.py` checks for e-mail addresses, LAN addresses and tokens.
- Add an entry under **Unreleased** in `CHANGELOG.md`.

## Releasing (maintainers)

1. Move the **Unreleased** notes to a new version section in `CHANGELOG.md`.
2. Set the same version in `custom_components/home_alerts/manifest.json`.
3. Commit, then `git tag vX.Y.Z && git push origin vX.Y.Z`. The Release workflow runs the tests, checks the versions match, and publishes the release with a zip.
