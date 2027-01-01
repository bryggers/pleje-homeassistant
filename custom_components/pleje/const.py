"""Constants for the Pleje integration."""

from datetime import timedelta
from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "pleje"
MANUFACTURER: Final = "Pleje"

# Value of "app" in GET /api/v1/info that identifies a Pleje server
APP_PLEJE: Final = "pleje"

# Sensors first: Home Assistant writes the states in this order. An automation that
# starts with a binary sensor then finds the matching list, not the one from before.
PLATFORMS: Final[list[Platform]] = [
    Platform.SENSOR,
    Platform.TODO,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CALENDAR,
    Platform.EVENT,
]

# Shown in the forms, because translations must not contain addresses
EXAMPLE_URL: Final = "https://pleje.example.net"

# Config entry data besides CONF_URL and CONF_API_KEY
CONF_SLUG: Final = "slug"
CONF_HA_USER_ID: Final = "ha_user_id"

# Fields of the "connect" step
CONF_CONNECT_HOME_ASSISTANT: Final = "connect_home_assistant"
CONF_HOME_ASSISTANT_URL: Final = "home_assistant_url"
CONF_CONNECT_STYR: Final = "connect_styr"
CONF_STYR_ENTRY: Final = "styr_entry"

# Option keys and defaults
CONF_TASK_SENSORS: Final = "task_sensors"
CONF_DEVICE_SENSORS: Final = "device_sensors"
CONF_TODO_HORIZON: Final = "todo_horizon"
CONF_CALENDAR_DAYS: Final = "calendar_days"
CONF_POLLING_INTERVAL: Final = "polling_interval"

TODO_HORIZON_DUE: Final = "due"
TODO_HORIZON_DUE_AND_SOON: Final = "due_and_soon"
TODO_HORIZONS: Final[tuple[str, ...]] = (TODO_HORIZON_DUE, TODO_HORIZON_DUE_AND_SOON)

DEFAULT_TODO_HORIZON: Final = TODO_HORIZON_DUE
DEFAULT_CALENDAR_DAYS: Final = 90
DEFAULT_POLLING_INTERVAL: Final = 300

MIN_CALENDAR_DAYS: Final = 1
MAX_CALENDAR_DAYS: Final = 365
MIN_POLLING_INTERVAL: Final = 30
MAX_POLLING_INTERVAL: Final = 3600

# Polling & SSE backoff settings
SSE_HEARTBEAT_TIMEOUT: Final = 60.0
SSE_RECONNECT_BASE_DELAY: Final = 2.0
SSE_RECONNECT_MAX_DELAY: Final = 60.0
SSE_REFRESH_COOLDOWN: Final = 0.5
POLLING_WHEN_SSE_CONNECTED: Final = timedelta(minutes=30)
API_TIMEOUT_SECONDS: Final = 15.0
# Pleje calls the other app back before it answers, so give it more time
CONNECT_TIMEOUT_SECONDS: Final = 45.0
UNREACHABLE_REPAIR_THRESHOLD: Final = 3

MAX_CALENDAR_QUERY_DAYS: Final = 400
COMPLETED_DAYS: Final = 7
# Longest list of names in a state attribute
MAX_LISTED_NAMES: Final = 10

# Other apps Pleje can be connected to through /api/v1/verbund
APP_HOME_ASSISTANT: Final = "home_assistant"
APP_STYR: Final = "styr"
STYR_DOMAIN: Final = "styr"

# Connection states ("stand") in /api/v1/verbund
CONNECTION_UP: Final = "verbunden"
CONNECTION_BROKEN: Final = "fehler"
# Local state for the Supervisor-managed Home Assistant connection, even during startup
CONNECTION_MANAGED: Final = "fest"

# Scope ("bereich") of an API key that may only read
SCOPE_READ: Final = "lesen"

# The access token handed to Pleje lives as long as a long-lived access token
HA_USER_NAME: Final = "Pleje"
HA_TOKEN_EXPIRATION: Final = timedelta(days=3650)

# Home Assistant bus event name
EVENT_PLEJE: Final = "pleje_event"

# Task states ("stand") of the Pleje API
STATUS_OVERDUE: Final = "ueberfaellig"
STATUS_WEEK: Final = "woche"
STATUS_SOON: Final = "bald"
STATUS_LATER: Final = "spaeter"
STATUS_UNKNOWN: Final = "unbekannt"
TASK_STATUSES: Final[tuple[str, ...]] = (
    STATUS_OVERDUE,
    STATUS_WEEK,
    STATUS_SOON,
    STATUS_LATER,
    STATUS_UNKNOWN,
)
DUE_STATUSES: Final[frozenset[str]] = frozenset({STATUS_OVERDUE, STATUS_WEEK})
HORIZON_STATUSES: Final[dict[str, frozenset[str]]] = {
    TODO_HORIZON_DUE: DUE_STATUSES,
    TODO_HORIZON_DUE_AND_SOON: DUE_STATUSES | {STATUS_SOON},
}

# Kinds ("art") in /api/v1/erledigt and /api/v1/kalender
KIND_COMPLETED: Final = "erledigt"
KIND_DUE: Final = "faellig"

# Sources ("quelle") of a completion
SOURCE_MANUAL: Final = "hand"
SOURCE_DETECTED: Final = "ha"
SOURCE_SKIPPED: Final = "uebersprungen"

# Pleje SSE event types
SSE_EVENT_TASKS: Final = "pflege"
SSE_EVENT_BATTERIES: Final = "batterien"
SSE_EVENT_MATERIAL: Final = "material"
SSE_EVENT_CONNECTIONS: Final = "verbund"
SSE_EVENT_TASK_DUE: Final = "aufgabe_faellig"
SSE_EVENT_TASK_COMPLETED: Final = "aufgabe_erledigt"
SSE_EVENT_BATTERY_REPLACED: Final = "batterie_gewechselt"

SSE_STRUCTURED_EVENTS: Final[frozenset[str]] = frozenset(
    {
        SSE_EVENT_TASK_DUE,
        SSE_EVENT_TASK_COMPLETED,
        SSE_EVENT_BATTERY_REPLACED,
    }
)

# Service / action names
SERVICE_COMPLETE_TASK: Final = "complete_task"
SERVICE_UNDO_COMPLETION: Final = "undo_completion"
SERVICE_SNOOZE_TASK: Final = "snooze_task"
SERVICE_SKIP_TASK: Final = "skip_task"
SERVICE_BATTERY_REPLACED: Final = "battery_replaced"
SERVICE_SET_MATERIAL_STOCK: Final = "set_material_stock"
SERVICE_ORDER_MATERIAL: Final = "order_material"
SERVICE_ORDER_ARRIVED: Final = "order_arrived"
SERVICE_GET_TASKS: Final = "get_tasks"
SERVICE_GET_BATTERIES: Final = "get_batteries"
SERVICE_GET_MATERIAL: Final = "get_material"

# Service field names
ATTR_ENTRY_ID: Final = "entry_id"
ATTR_TASK_ID: Final = "task_id"
ATTR_TITLE: Final = "title"
ATTR_DEVICE: Final = "device"
ATTR_DATE: Final = "date"
ATTR_NOTE: Final = "note"
ATTR_COST: Final = "cost"
ATTR_DEDUCT_MATERIAL: Final = "deduct_material"
ATTR_COMPLETION_ID: Final = "completion_id"
ATTR_UNTIL: Final = "until"
ATTR_BATTERY_ID: Final = "battery_id"
ATTR_MATERIAL_ID: Final = "material_id"
ATTR_NAME: Final = "name"
ATTR_STOCK: Final = "stock"
ATTR_QUANTITY: Final = "quantity"
ATTR_ORDER_ID: Final = "order_id"
ATTR_STATUS: Final = "status"

# Assist intents
INTENT_WHAT_IS_DUE: Final = "PlejeWhatIsDue"
INTENT_COMPLETE_TASK: Final = "PlejeCompleteTask"

# Repair issue prefixes
REPAIR_AUTH_FAILED_PREFIX: Final = "auth_failed_"
REPAIR_UNREACHABLE_PREFIX: Final = "unreachable_"
