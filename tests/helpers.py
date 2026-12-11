from pyhavior.core.hardware import HardwareConfig


def default_config() -> HardwareConfig:
    """A fresh copy of the shipped default configuration."""
    return HardwareConfig.load(HardwareConfig.default_config_path())
