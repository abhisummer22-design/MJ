"""System adapter interfaces and implementations."""

from mj.tools.system.adapters.base import BaseSystemAdapter
from mj.tools.system.adapters.fake import FakeSystemAdapter
from mj.tools.system.adapters.windows import WindowsAdapter

__all__ = [
    "BaseSystemAdapter",
    "FakeSystemAdapter",
    "WindowsAdapter",
]
