# Home Alerts

[![Release](https://img.shields.io/github/v/release/cbource/ha-home-alerts)](https://github.com/cbource/ha-home-alerts/releases)
[![Tests](https://github.com/cbource/ha-home-alerts/actions/workflows/tests.yml/badge.svg)](https://github.com/cbource/ha-home-alerts/actions/workflows/tests.yml)
[![Validate](https://github.com/cbource/ha-home-alerts/actions/workflows/validate.yml/badge.svg)](https://github.com/cbource/ha-home-alerts/actions/workflows/validate.yml)
[![HACS custom repository](https://img.shields.io/badge/HACS-custom-41BDF5)](https://hacs.xyz/docs/faq/custom_repositories/)
[![Home Assistant 2026.10+](https://img.shields.io/badge/Home%20Assistant-2026.10%2B-18BCF2)](https://www.home-assistant.io/)
[![License: MIT](https://img.shields.io/github/license/cbource/ha-home-alerts)](LICENSE)

A Home Assistant integration that turns the devices you already have into useful notifications, without writing automations. One place for every alert, sent to your PC while you're using it and to your phone otherwise.

- **Recommended alerts, installed in one go.** Home Alerts looks at your devices and suggests what is worth knowing: water leaks, smoke, doors left open, locks jammed, batteries low, devices offline. Tick what you want, press Install.
- **Priorities that mean something.** Info is silent, Normal is a usual notification, Urgent breaks through iPhone Focus, Critical sounds even on silent and repeats until you tap **Got it**.
- **Smart routing.** Alerts go to your PC while it's in use (for example with [go-hass-agent](https://github.com/joshuar/go-hass-agent)'s screen-lock sensor), otherwise to your phones. Critical alerts always reach the phones.
- **Quiet hours, cooldowns, auto-clear and a daily summary**, so you only get what matters, when it matters.
- **An Alerts page** to see what needs attention now, understand every rule at a glance, and move your existing notification automations over.

<p align="center">
  <img src="docs/screenshots/now.png" alt="The Alerts page: a critical water leak waiting to be acknowledged, with today's counts and where alerts are being sent" width="860">
</p>

<details>
<summary><strong>More screenshots</strong></summary>

| Recommended alerts, installed in one go | What a rule does, without opening the editor |
| --- | --- |
| ![Recommended tab with categories, ticked alerts and the details of a door lock](docs/screenshots/recommended.png) | ![Rule info: the rule explained in plain sentences and every sensor it watches](docs/screenshots/rule-info.png) |
| **Rules grouped by category** | **Converting existing notification automations** |
| ![Rules tab with Safety, Security and Doors & windows sections](docs/screenshots/rules.png) | ![Automations tab with automations ready to convert and one converted](docs/screenshots/automations.png) |
| **Activity: 14-day chart and timeline** | **Dark theme** |
| ![Activity tab with a stacked bar chart and today's timeline](docs/screenshots/activity.png) | ![The Now tab in a dark theme](docs/screenshots/now-dark.png) |

<p align="center"><img src="docs/screenshots/phone.png" alt="The Alerts page on a phone" width="320"></p>

Screenshots use a made-up demo home; regenerate them with `scripts/screenshots/make.sh`.

</details>

## Install

### HACS (recommended)

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=cbource&repository=ha-home-alerts&category=integration)

Or in HACS: **⋮ → Custom repositories**, add `https://github.com/cbource/ha-home-alerts` as an **Integration**, then download **Home Alerts** and restart Home Assistant.

### Manual

Download `home_alerts.zip` from the [latest release](https://github.com/cbource/ha-home-alerts/releases/latest), unzip it into `config/custom_components/home_alerts`, and restart Home Assistant.

### Set up

[![Open your Home Assistant instance and start setting up Home Alerts.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=home_alerts)

**Settings → Devices & services → Add integration → Home Alerts**, then:

1. **Phones**: pick your Companion app notify services.
2. **PC** (optional): its notify service and the entity that says it's in use, such as a screen-lock sensor.
3. **Quiet hours and extras** (optional): quiet hours, daily summary time, critical repeat interval, forwarding Home Assistant repairs.

Then open **Alerts → Recommended** in the sidebar and install a starter set.

Requires Home Assistant 2026.10 or later.

## The Alerts page

Admins get an **Alerts** page in the sidebar with five tabs.

| Tab | What it's for |
| --- | --- |
| **Now** | What needs attention, sorted by priority, with **Got it** for critical alerts. |
| **Recommended** | Alerts worth having for your devices, by category, plus whole-home rules (any battery below 20 %, any device offline for 30 minutes). Open any item to see its exact device, sensor, area and current reading. Install in one go, or dismiss what you don't want. |
| **Rules** | Your rules grouped by category, each with an on/off switch, plus automations that send through Home Alerts. **ⓘ** explains a rule in plain words and lists every sensor it watches; **Add rule** and **Edit** open the wizard in a popup. |
| **Automations** | Finds automations that notify your phones or PC directly and turns them into rules or routes them through Home Alerts (see below). |
| **Activity** | A 14-day chart and a timeline of what was sent, where, and why. |

## Rules

A rule watches one or more entities and sends an alert when a condition becomes true.

- **From a device**: pick a device and choose from suggested alerts for it. Settings and diagnostic entities stay hidden unless they matter (battery, problem, connectivity, updates).
- **Any entity**: is / is not / above / below / unavailable / any new event, optionally only if it lasts N minutes.
- **Many devices at once**: any battery below X %, or any device offline for N minutes, optionally limited to areas or labels. Devices labelled `intentionally_offline` are skipped. New devices are picked up automatically. Remove single entities (or add extra ones) from the rule's info view or when editing it.
- **Scan my home**: every critical or urgent alert no rule covers yet.

Each rule has a name, a category, a priority (each alert can keep its own), destinations (Smart, phones, PC, Home Assistant notifications), a cooldown, and whether to clear the notification when the problem goes away. Every rule gets a switch entity so you can mute it, including from automations.

## Converting existing automations

The **Automations** tab lists automations that call your phones' or PC's notify services, send through `home_alerts.send`, or create Home Assistant notifications. There are two ways to bring them in.

**Make it a rule** (for simple automations: a state, numeric or event-entity trigger, no conditions, one fixed message). The trigger, message, title and priority become a Home Alerts rule that you edit and inspect on the Alerts page like any other. The notification steps leave the automation; everything else (speakers, TV overlays, other people's phones) stays in it. If nothing else is left, the automation is switched off. Durations are rounded to whole minutes and notification buttons are not kept; the page tells you before you confirm.

**Route through Home Alerts** (for everything else: conditions, templates, different messages per trigger). Only the notification steps are replaced with one `home_alerts.send`:

- the priority comes from the iOS `interruption-level` (or critical sound), and you can change it before converting;
- action buttons, links, images and tags are kept;
- triggers, conditions, speakers, TV overlays and notifications to other people's phones are not touched.

Routed automations show up in the Rules tab; the pencil opens a popup to edit their notification (title, message, priority, destinations) without the automation editor.

Either way the original is saved, and **Undo** puts it back (and deletes the rule). Automations defined only in YAML (without an `id`) are listed but have to be edited by hand.

## Actions

### `home_alerts.send`

Send through Home Alerts' routing, priorities and quiet hours from any automation or script.

```yaml
action: home_alerts.send
data:
  title: Front door
  message: The front door has been unlocked for 15 minutes.
  priority: urgent            # info | normal | urgent | critical
  destinations: [smart]       # smart | phone | pc | in_app
  tag: front-door             # a later alert with the same tag replaces this one
  data:                       # Companion app extras for phones
    url: /lovelace/security
    actions:
      - action: LOCK_FRONT_DOOR
        title: Lock now
```

It returns the outcome (`sent`, `sent_fallback`, `held`, `digest`, `no_target`) and the targets reached.

### `home_alerts.acknowledge`

Stop a repeating critical alert (`tag`), or all of them (no data).

## Entities

- **Rule switches**: one per rule, to mute it.
- **Last alert** sensor: the last alert, with the last 20 in its attributes, plus whether the PC is in use and how many entities are watched.

## Notifications on a Linux or Windows PC

Any notify service works as the PC target. [go-hass-agent](https://github.com/joshuar/go-hass-agent) gives you both a notify service and a screen-lock sensor for Smart routing.

If the PC is in use but can't be reached, Smart routing falls back to the phones, and the Activity tab shows `sent_fallback`. Some go-hass-agent versions stop receiving notifications after Home Assistant restarts ([joshuar/go-hass-agent#1029](https://github.com/joshuar/go-hass-agent/issues/1029)); restarting the agent fixes it.

## Privacy

Everything stays in Home Assistant: no cloud service and no outside network connections. Rules live in the config entry. History, dismissed recommendations and copies of converted automations are stored in `.storage/home_alerts.*`.

## Contributing

Bug reports, alert ideas and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md), and [CHANGELOG.md](CHANGELOG.md) for what changed in each release.

## License

[MIT](LICENSE)
