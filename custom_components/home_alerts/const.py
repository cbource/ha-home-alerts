"""Constants for Home Alerts."""

from __future__ import annotations

DOMAIN = "home_alerts"
SUBENTRY_RULE = "rule"

# Main entry settings.
CONF_PHONE_TARGETS = "phone_targets"
CONF_PC_TARGET = "pc_target"
CONF_PC_ACTIVE_ENTITY = "pc_active_entity"
CONF_PC_ACTIVE_STATE = "pc_active_state"
CONF_QUIET_START = "quiet_start"
CONF_QUIET_END = "quiet_end"
CONF_QUIET_MIN_PRIORITY = "quiet_min_priority"
CONF_DIGEST_TIME = "digest_time"
CONF_REPEAT_CRITICAL = "repeat_critical_minutes"
CONF_FORWARD_REPAIRS = "forward_repairs"
CONF_SIDEBAR = "sidebar"

# Rule (subentry) settings.
CONF_CHECKS = "checks"
CONF_ENTITY_ID = "entity_id"
CONF_CONDITION = "condition"
CONF_VALUE = "value"
CONF_FOR_MINUTES = "for_minutes"
CONF_MESSAGE = "message"
CONF_TITLE = "title"
CONF_PRIORITY = "priority"
CONF_DESTINATIONS = "destinations"
CONF_COOLDOWN = "cooldown_minutes"
CONF_CLEAR = "clear_when_resolved"
CONF_GROUP = "group"

# Conditions a check can use.
COND_STATE = "state"
COND_NOT_STATE = "not_state"
COND_ABOVE = "above"
COND_BELOW = "below"
COND_UNAVAILABLE = "unavailable"
COND_EVENT = "event"
CONDITIONS = [COND_STATE, COND_NOT_STATE, COND_ABOVE, COND_BELOW, COND_UNAVAILABLE, COND_EVENT]

# Priorities, lowest first.
PRIORITIES = ["info", "normal", "urgent", "critical"]
PRIORITY_RANK = {name: rank for rank, name in enumerate(PRIORITIES)}
# iOS Companion app interruption level for each priority.
IOS_LEVEL = {
    "info": "passive",
    "normal": "active",
    "urgent": "time-sensitive",
    "critical": "critical",
}

# Destinations.
DEST_SMART = "smart"
DEST_PHONE = "phone"
DEST_PC = "pc"
DEST_IN_APP = "in_app"
DESTINATIONS = [DEST_SMART, DEST_PHONE, DEST_PC, DEST_IN_APP]

DEFAULT_COOLDOWN = 30
DEFAULT_QUIET_MIN_PRIORITY = "urgent"
HISTORY_SIZE = 500
SENSOR_HISTORY = 20
STORAGE_VERSION = 1

SERVICE_SEND = "send"
SERVICE_ACKNOWLEDGE = "acknowledge"
ACK_ACTION_PREFIX = "HOME_ALERTS_ACK_"
DEFAULT_REPEAT_CRITICAL = 5
MAX_REPEATS = 12
DIGEST_MAX_LINES = 25
SIGNAL_HISTORY = f"{DOMAIN}_history_{{}}"
