"""Driver factory: registry ``type`` field -> driver class."""

from ..errors import RegistryError
from .base import SensorDriver
from .dht11 import Dht11Driver
from .pir import PirDriver

DRIVERS = {
    "dht11": Dht11Driver,
    "pir": PirDriver,
}


def create_driver(spec, logger=None, state_dir=None):
    """Instantiate the driver for one registry entry."""
    try:
        cls = DRIVERS[spec["type"]]
    except KeyError:
        raise RegistryError("no driver for sensor type %r" % (spec["type"],))
    return cls(spec, logger=logger, state_dir=state_dir)


__all__ = ["create_driver", "DRIVERS", "SensorDriver", "Dht11Driver",
           "PirDriver"]
