"""
GUI frames package for pyhavior.

Contains frame classes for organizing GUI layout.
"""

from .hardware import HardwareFrame
from .info_display import InfoDisplayFrame
from .setup import SetupFrame
from .settings import SettingsFrame
from .save import SaveFrame
from .record import RecordFrame

__all__ = [
    'HardwareFrame', 'InfoDisplayFrame', 'RecordFrame', 'SaveFrame', 'SettingsFrame', 'SetupFrame'
]
