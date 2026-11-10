"""Configuration loading for the PlugNode sensor service.

Two files, deliberately separate:

  /etc/plugnode/sensord.conf   how the *service* runs (sink, paths, log level)
  /etc/plugnode/sensors.json   *which* sensors exist, on which GPIO pins

The registry is a separate file because it is board wiring data: changing a
sensor means editing JSON, never editing code.  Both files live in the
rootfs overlay, so they are part of the read-only root filesystem.

Environment variables win over the file, which is how the init script and
the test suite point the service at a scratch directory.
"""

import configparser
import os

from .errors import ConfigError

DEFAULT_CONF_PATH = "/etc/plugnode/sensord.conf"
DEFAULT_REGISTRY_PATH = "/etc/plugnode/sensors.json"

#: section.key -> default value
#: ``%(state_dir)s`` and ``%(device_id)s`` are expanded after loading.
DEFAULTS = {
    ("sensord", "device_id"): "plugnode-01",
    ("sensord", "registry"): DEFAULT_REGISTRY_PATH,
    ("sensord", "state_dir"): "/run/plugnode",
    ("sensord", "log_level"): "info",
    ("sensord", "log_file"): "/var/log/plugnode/sensord.log",
    ("sensord", "status_interval_s"): "5",
    ("sensord", "heartbeat_s"): "60",
    ("sensord", "sensor_stagger_ms"): "250",

    ("sink", "kind"): "socket",
    ("sink", "also"): "",
    ("sink", "socket_path"): "%(state_dir)s/events.sock",
    ("sink", "socket_backlog"): "8",
    ("sink", "file_path"): "/var/log/plugnode/events.jsonl",
    ("sink", "file_max_bytes"): "1048576",
    ("sink", "file_backups"): "3",
    ("sink", "mqtt_host"): "127.0.0.1",
    ("sink", "mqtt_port"): "1883",
    ("sink", "mqtt_qos"): "0",
    ("sink", "mqtt_keepalive"): "30",
    ("sink", "mqtt_client_id"): "%(device_id)s-sensord",
    ("sink", "mqtt_topic"): "plugnode/%(device_id)s/sensor/%(sensor_id)s/%(metric)s",
    ("sink", "mqtt_username"): "",
    ("sink", "mqtt_password"): "",
    ("sink", "mqtt_ca_file"): "",
}

#: environment variable -> (section, key)
ENV_OVERRIDES = {
    "PLUGNODE_CONF": (None, None),           # handled separately
    "PLUGNODE_DEVICE_ID": ("sensord", "device_id"),
    "PLUGNODE_REGISTRY": ("sensord", "registry"),
    "PLUGNODE_STATE_DIR": ("sensord", "state_dir"),
    "PLUGNODE_LOG_LEVEL": ("sensord", "log_level"),
    "PLUGNODE_LOG_FILE": ("sensord", "log_file"),
    "PLUGNODE_SINK": ("sink", "kind"),
    "PLUGNODE_SOCKET_PATH": ("sink", "socket_path"),
    "PLUGNODE_FILE_PATH": ("sink", "file_path"),
    "PLUGNODE_MQTT_HOST": ("sink", "mqtt_host"),
    "PLUGNODE_MQTT_PORT": ("sink", "mqtt_port"),
    "PLUGNODE_MQTT_CA_FILE": ("sink", "mqtt_ca_file"),
}

_TRUE = ("1", "yes", "true", "on")
_FALSE = ("0", "no", "false", "off")


class Config(object):
    def __init__(self, values=None, path=None):
        self.values = dict(DEFAULTS)
        if values:
            self.values.update(values)
        self.path = path

    # -- construction ----------------------------------------------------

    @classmethod
    def load(cls, path=None, environ=None):
        environ = os.environ if environ is None else environ
        path = path or environ.get("PLUGNODE_CONF") or DEFAULT_CONF_PATH
        values = {}
        # interpolation=None: we do our own %(state_dir)s expansion, and
        # %(sensor_id)s/%(metric)s in the MQTT topic are expanded per event.
        parser = configparser.ConfigParser(interpolation=None)
        if os.path.exists(path):
            try:
                read = parser.read(path)
            except configparser.Error as exc:
                raise ConfigError("cannot parse %s: %s" % (path, exc))
            if not read:
                raise ConfigError("cannot read %s" % path)
            for section in parser.sections():
                for key, value in parser.items(section):
                    values[(section, key)] = value.strip()
        cfg = cls(values, path=path)

        for env_name, (section, key) in ENV_OVERRIDES.items():
            if section is None:
                continue
            if env_name in environ and environ[env_name] != "":
                cfg.values[(section, key)] = environ[env_name]
        return cfg

    # -- accessors -------------------------------------------------------

    def _expand(self, value):
        mapping = {
            "state_dir": self.values[("sensord", "state_dir")],
            "device_id": self.values[("sensord", "device_id")],
            "sensor_id": "%(sensor_id)s",     # expanded per event by sinks
            "metric": "%(metric)s",
        }
        try:
            return value % mapping
        except (KeyError, TypeError, ValueError):
            return value

    def get(self, section, key):
        if (section, key) not in self.values:
            raise ConfigError("unknown config key %s.%s" % (section, key))
        raw = self.values[(section, key)]
        return self._expand(raw) if isinstance(raw, str) else raw

    def get_int(self, section, key):
        try:
            return int(self.get(section, key))
        except (TypeError, ValueError):
            raise ConfigError("%s.%s must be an integer, got %r"
                              % (section, key, self.values[(section, key)]))

    def get_float(self, section, key):
        try:
            return float(self.get(section, key))
        except (TypeError, ValueError):
            raise ConfigError("%s.%s must be a number, got %r"
                              % (section, key, self.values[(section, key)]))

    def get_bool(self, section, key):
        raw = str(self.get(section, key)).strip().lower()
        if raw in _TRUE:
            return True
        if raw in _FALSE:
            return False
        raise ConfigError("%s.%s must be a boolean, got %r"
                          % (section, key, raw))

    # -- derived paths ---------------------------------------------------

    @property
    def device_id(self):
        return self.get("sensord", "device_id")

    @property
    def registry_path(self):
        return self.get("sensord", "registry")

    @property
    def state_dir(self):
        return self.get("sensord", "state_dir")

    @property
    def log_level(self):
        return self.get("sensord", "log_level")

    @property
    def status_path(self):
        return os.path.join(self.state_dir, "status.json")

    def describe(self):
        return {
            "config_file": self.path,
            "device_id": self.device_id,
            "registry": self.registry_path,
            "state_dir": self.state_dir,
            "sink": self.get("sink", "kind"),
        }
