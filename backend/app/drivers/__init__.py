"""驱动注册表。"""
from .base import Driver, DriverError
from .fnos import FnosDriver
from .frigate import FrigateDriver
from .homeassistant import HomeAssistantDriver
from .ikuai import IkuaiDriver

DRIVERS: dict[str, type[Driver]] = {
    d.type: d for d in (FrigateDriver, HomeAssistantDriver, IkuaiDriver, FnosDriver)
}

__all__ = ["DRIVERS", "Driver", "DriverError"]
