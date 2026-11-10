"""PlugNode Linux sensor-management stack (member 2).

Modules
    config     configuration loading (INI + environment overrides)
    registry   supported-device registry: which sensors exist on which GPIO
    gpio       GPIO access backends (libgpiod, sysfs, mock)
    drivers    per-sensor drivers (DHT11, PIR)
    events     standardised JSON event schema
    sinks      event delivery (unix socket, file, stdout, MQTT)
    service    the supervised sensor-management service
    status     atomic status snapshot for dashboards / health checks
"""

__version__ = "1.0.0"
