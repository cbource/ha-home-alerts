# Home Alerts

Home Assistant integration that turns the devices you already have into useful notifications, without writing automations.

- **Start from a device.** Pick a device and get suggested alerts for it (water detected, door left open, battery low, lock jammed, doorbell, offline…). Settings and diagnostic entities stay hidden unless they matter.
- **Or any entity.** Is / is not / above / below / unavailable / any new event, optionally only if it lasts N minutes.
- **Priorities.** Info (silent), Normal, Urgent (breaks through iPhone Focus), Critical (sounds even on silent).
- **Smart routing.** Send to your PC while it is in use (for example the go-hass-agent screen-lock sensor), otherwise to your phones. Critical alerts always reach the phones too. Or pick phones, PC or Home Assistant notifications explicitly.
- **Quiet hours.** Lower-priority alerts wait until quiet hours end and are dropped if they stop being true.
- **Cooldown and auto-clear.** No repeats within the cooldown; the phone notification disappears when the problem is gone.
- **One rule for many devices.** "Any battery below 20 %" or "any device offline for 30 minutes", optionally limited to areas or labels, skipping devices labelled `intentionally_offline`. New devices are picked up automatically.
- **Scan my home.** Lists every critical or urgent alert (leak, smoke, gas, lock jammed, doorbell…) that no rule covers yet, and adds the ones you keep as one rule.
- **Edit later.** Change an alert's value, timing, message or priority, or remove it; each alert keeps its own priority.
- **Critical alerts repeat** every few minutes until you tap **Got it** on the phone (or the problem goes away). `home_alerts.acknowledge` stops them too.
- **Daily summary.** Pick a time and Info alerts are collected into one notification instead of arriving one by one.
- **Home Assistant repairs** can be forwarded as notifications (off by default) and disappear when the repair is gone.
- **Phone extras** on `home_alerts.send`: `data` passes Companion app extras (action buttons, url, image) to phones.
- **Explicit names**: alerts read like "Water detected · Leak sensor (Utility room)"; new rules get names like "Safety: Water detected, Smoke detected" or "Front door lock: Unlocked, Jammed". Every rule has a category, picked automatically and changeable in the wizard.
- **Alerts page** in the sidebar (admins), in four tabs:
  - **Now**: what needs attention, with acknowledge.
  - **Recommended**: every alert worth having for your devices, by category (safety, security, doors and windows, devices, air, updates), plus whole-home battery and offline rules. Important ones are pre-ticked; pick what you want and install them in one go. Each category becomes one rule you can tune later. Open any item to see the exact device, sensor, area and current reading (whole-home rules list every entity they cover). Dismiss what you don't want; dismissed items can be restored.
  - **Automations**: finds automations that notify your phones or PC directly and converts them in one click. Only those notification steps are swapped for one `home_alerts.send` (priority taken from the iOS interruption level, buttons/links/tags kept); triggers, conditions, speakers, TV overlays and notifications to other people stay as they are. Each conversion can be undone.
  - **Rules**: grouped by category (Safety, Security, Doors & windows, Devices & appliances, Air quality, Batteries & connectivity, Updates, Other). Each card has an on/off switch, priority and destinations, and an **info** button that explains the rule in plain words (what it watches, when it alerts, where it goes right now, quiet hours, repeats, cooldown) and lists every sensor with its device, area, current reading and status, without opening the editor. **Add rule** and **Edit** open the rule wizard in a popup on the page; the edit popup can also delete the rule.
  - **Activity**: a 14-day chart and a timeline. History is kept across restarts (last 500).
- **`home_alerts.send` action** so existing automations use the same routing.
- One switch per rule to mute it, and a "Last alert" sensor with the last 20 alerts.

## Install

Copy `custom_components/home_alerts` into your `config/custom_components`, restart, then **Settings → Devices & services → Add integration → Home Alerts**. Open **Alerts → Recommended** to add a starter set in one go, or add rules one by one with **Add alert rule** on the integration page.

Requires Home Assistant 2026.10 or later.

## Develop

```
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest --cov
```

## License

MIT
