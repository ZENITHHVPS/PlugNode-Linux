# OS_PlugNode-Linux project

PlugNode Linux is an application specific Linux distribution, built with Buildroot, that turns a Raspberry Pi 4 into a dedicated IoT gateway for a DHT11 temperature/humidity sensor and a PIR motion sensor. It boots from a USB drive, manages its sensors as supervised services, publishes readings over MQTT and its benchmarks are evaluated against Raspberry Pi OS Lite.

1.1 Problem Statement
Traditional IoT gateways often need manual configuration, sensor-specific setup and service restarts when devices are added or fail, which raises deployment and maintenance effort. General purpose operating systems also carry components a dedicated gateway does not need.
This project builds PlugNode Linux, a lightweight Linux distribution for the Raspberry Pi 4 that initialises and supervises its configured sensors automatically, publishes their data over MQTT, buffers readings during network outages and applies selected OS-level security measures. The distribution is compared with Raspberry Pi OS Lite on image size, memory use, boot time and running services.

1.2 Objectives
- Custom Linux distribution: a minimal, bootable Buildroot image with a tailored kernel, root filesystem and only the services the gateway needs.
- Hardware and sensor integration: GPIO support for a DHT11 (temperature and humidity) and a PIR (motion) sensor.
- Automatic sensor initialisation and management: a service that keeps a registry of configured sensors and their GPIO pins, handles read failures and retries without a reboot.
- MQTT-based communication: standardised JSON messages carrying device identity, measurement type, unit, timestamp and value.
- Live monitoring dashboard: temperature, humidity and motion status shown from the MQTT stream.
- Reliability and security: persistent buffering during outages, a read-only root filesystem with separate writable storage, and key-based remote access.
- Performance evaluation: a documented comparison with Raspberry Pi OS Lite on the same hardware.

**Viewing the dashboard**

Power on the PlugNode Pi on the same network as your computer.
Find the Pi's IP address (router or hotspot device list, or plugnode-boot-report.txt on the boot partition of the USB drive).
Open http:///dashboard.html in a browser.
The page shows live temperature, humidity and motion. "Show graph" displays the last five minutes. The page connects to the Mosquitto broker on the Pi (WebSocket port 9001) and needs internet access once to load the MQTT client library, unless mqtt.min.js is placed next to dashboard.html.

Without a rebuilt image, run the page locally instead:

cd board/rootfs-overlay/var/www
python -m http.server 8000
and open http://localhost:8000/dashboard.html?host=

## Viewing the dashboard

1. Power on the PlugNode Pi on the same network as your computer.
2. Find the Pi's IP address (router or hotspot device list, or
   plugnode-boot-report.txt on the boot partition of the USB drive).
3. Open http://<pi-ip>/dashboard.html in a browser.

The page shows live temperature, humidity and motion. "Show graph" displays
the last five minutes. The page connects to the Mosquitto broker on the Pi
(WebSocket port 9001) and needs internet access once to load the MQTT
client library, unless mqtt.min.js is placed next to dashboard.html.

Without a rebuilt image, run the page locally instead:

    cd board/rootfs-overlay/var/www
    python -m http.server 8000

and open http://localhost:8000/dashboard.html?host=<pi-ip>