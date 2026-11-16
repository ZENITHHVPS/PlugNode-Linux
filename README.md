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

