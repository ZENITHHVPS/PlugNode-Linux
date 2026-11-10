"""Exception types used across the PlugNode sensor stack."""


class PlugNodeError(Exception):
    """Base class for every PlugNode error."""


class ConfigError(PlugNodeError):
    """Configuration file is missing or malformed."""


class RegistryError(ConfigError):
    """The sensor registry failed validation."""


class GpioError(PlugNodeError):
    """A GPIO line could not be set up or read."""


class SensorError(PlugNodeError):
    """Base class for sensor-level failures."""


class SensorInitError(SensorError):
    """The sensor could not be initialised (probe failed)."""


class SensorReadError(SensorError):
    """A read was attempted but the value could not be obtained."""


class SinkError(PlugNodeError):
    """An event sink could not be created or used."""
