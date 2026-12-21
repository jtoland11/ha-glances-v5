"""Pytest configuration: make ``custom_components`` importable.

The integration code (except the coordinator, which imports Home
Assistant) is deliberately HA-free so the parsers and the API client can
be tested with plain pytest.
"""

import sys
from pathlib import Path

CUSTOM_COMPONENTS = Path(__file__).parent.parent / "custom_components"
if str(CUSTOM_COMPONENTS) not in sys.path:
    sys.path.insert(0, str(CUSTOM_COMPONENTS))
