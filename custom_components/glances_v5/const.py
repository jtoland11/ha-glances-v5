"""Constants for the Glances v5 integration."""

from __future__ import annotations

import sys
from datetime import timedelta
from typing import Final

DOMAIN: Final = "glances_v5"

# Major Glances REST API versions supported by this integration.
API_V4: Final = 4
API_V5: Final = 5

# Configuration defaults (mirrors the core "glances" integration).
DEFAULT_HOST: Final = "localhost"
DEFAULT_PORT: Final = 61208
DEFAULT_SSL: Final = False
DEFAULT_VERIFY_SSL: Final = True

# Username Glances expects for HTTP basic authentication.
DEFAULT_USERNAME: Final = "glances"

# Default polling interval and request timeout, same as the core integration.
DEFAULT_SCAN_INTERVAL: Final = timedelta(seconds=60)
DEFAULT_TIMEOUT: Final = 30

CPU_ICON: Final = f"mdi:cpu-{64 if sys.maxsize > 2**32 else 32}-bit"
