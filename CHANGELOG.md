# Changelog

All notable changes to Home Alerts. Versions follow [Semantic Versioning](https://semver.org/); each one is a [GitHub release](https://github.com/cbource/ha-home-alerts/releases).

## [Unreleased]

## [0.8.0] - 2026-12-21

### Added
- **Make it a rule**: a simple notification automation (state, numeric or event-entity trigger, no conditions, one fixed message) becomes a real Home Alerts rule, editable in the rule popup. Its other steps stay in the automation, which is switched off only if nothing is left. Undo deletes the rule and restores the automation.
- Edit the notification of an automation that sends through Home Alerts (title, message, priority, destinations) in a popup on the Alerts page.
- The Automations tab says why an automation can't become a rule.

### Changed
- The old Convert is now **Route through Home Alerts**, for automations that can't become rules.

### Fixed
- Preferences (dismissed recommendations, converted automations) are written before the integration reloads, so a change made just before a reload is not lost.

## [0.7.1] - 2026-12-21

### Fixed
- The Rules tab count and the banner's rules count include automations that send through Home Alerts.

### Changed
- Clearer wording when converting an automation and in its info view: the automation stays on and keeps doing everything else; only its notifications change.

## [0.7.0] - 2026-12-21

### Added
- Whole-home rules (any battery low, any device offline): remove an entity from the rule's info view, add it back later, or always include extra entities. Also available as **Always include** and **Never include** when editing the rule. Removed entities stay out when new devices are picked up.
- Screenshots in the README, made from a demo home with `scripts/screenshots/make.sh`.

### Changed
- Battery and offline alerts are named "Battery below 20 %" and "Offline 30 min" instead of "Below 20" and "Offline 30 min" for any timing.
- Messages in the details views show the device name instead of `{name}`.

## [0.6.1] - 2026-12-21

### Added
- The Rules tab also lists automations that send through Home Alerts (for example ones converted on the Automations tab), in their category, with an on/off switch and an info view: what triggers it, what it sends, where, and a button to undo the conversion. Their category is picked from the trigger and can be changed.

## [0.6.0] - 2026-12-21

### Added
- Explicit names: alerts read like "Water detected · Leak sensor (Utility room)"; new rules get descriptive names such as "Safety: Water detected, Smoke detected".
- Rule categories (Safety, Security, Doors & windows, Devices & appliances, Air quality, Batteries & connectivity, Updates, Other), picked automatically and changeable in the wizard. The Rules tab is grouped by category.
- Info button on every rule: a read-only, plain-language explanation of the rule and every sensor it watches, with device, area, reading and status.

### Fixed
- Device registry iteration that Home Assistant 2027.9 will stop supporting.

## [0.5.0] - 2026-12-20

### Added
- Recommended tab: open any item to see its exact device, sensor, area and current reading; whole-home rules list every entity they cover.
- Dismiss recommendations, and restore them later.
- Automations tab: finds automations that notify your phones or PC directly and converts only those steps to `home_alerts.send`, keeping buttons, links and tags. Every conversion can be undone.
- `home_alerts.send` accepts `data` for Companion app extras (actions, url, image).

## [0.4.0] - 2026-12-20

### Added
- Redesigned Alerts page: status banner, Now / Recommended / Rules / Activity tabs, 14-day chart and timeline.
- Recommended alerts by category plus whole-home battery and offline rules, installable in one go.
- Add and edit rules in a popup on the Alerts page; the edit popup can delete the rule.
- Alert history kept across restarts (last 500).

### Fixed
- The Last alert sensor shows the watched count right after start-up.

## [0.3.0] - 2026-12-20

### Added
- Alerts page in the sidebar (admins).
- Critical alerts repeat until acknowledged (**Got it** on the phone, or `home_alerts.acknowledge`).
- Daily summary for Info alerts.
- Optional forwarding of Home Assistant repairs.

## [0.2.1] - 2026-12-20

### Fixed
- Alerts that are already true when Home Assistant starts are not re-sent, so restarts no longer cause a burst of notifications.

## [0.2.0] - 2026-12-20

### Added
- Per-alert priority inside a device rule.
- Group rules: any battery below X %, any device offline for N minutes.
- Scan my home for uncovered critical and urgent alerts.
- Edit individual alerts after creating a rule.

## [0.1.2] - 2026-12-20

### Fixed
- Smart routing falls back to the phones when the PC is in use but cannot be reached.

## [0.1.1] - 2026-12-20

### Added
- First release: device-first alert rules with suggestions, priorities, smart routing, quiet hours, cooldown, auto-clear, per-rule switches, Last alert sensor and the `home_alerts.send` action.

[Unreleased]: https://github.com/cbource/ha-home-alerts/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/cbource/ha-home-alerts/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/cbource/ha-home-alerts/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/cbource/ha-home-alerts/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/cbource/ha-home-alerts/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/cbource/ha-home-alerts/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/cbource/ha-home-alerts/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/cbource/ha-home-alerts/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/cbource/ha-home-alerts/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/cbource/ha-home-alerts/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/cbource/ha-home-alerts/compare/v0.1.2...v0.2.0
[0.1.2]: https://github.com/cbource/ha-home-alerts/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/cbource/ha-home-alerts/releases/tag/v0.1.1
