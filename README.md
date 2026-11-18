# OS_PlugNode-Linux project

1. Problem Statement
Traditional IoT gateways often require manual configuration, sensor-specific setup, and service restarts when integrating new devices. These requirements increase deployment complexity and maintenance effort. General-purpose operating systems may also include unnecessary services and components for a dedicated IoT gateway.
This project aims to develop PlugNode Linux, a lightweight, application-specific Linux distribution for Raspberry Pi using Buildroot. The system will support selected sensors, automatic initialization and management of supported devices, MQTT-based communication, and persistent data buffering during network outages. Selected OS-level security measures will also be implemented. The customized distribution will be evaluated against Raspberry Pi OS Lite in terms of image size, memory usage, boot time, and running services.
The prototype will integrate a DHT11 sensor for temperature and humidity monitoring and a PIR motion sensor for detecting movement. Both sensors use GPIO-based interfaces, allowing the project to demonstrate hardware interaction, device management, process supervision, and reliable data collection on a customized Linux system.

2. Project Objectives
Custom Linux Distribution: Build a minimal, bootable Linux image using Buildroot, with a tailored Linux kernel, root filesystem, and required IoT services.
Hardware and Sensor Integration: Configure GPIO support and integrate two sensors: DHT11 for temperature and humidity measurements, and PIR for motion detection.
Automatic Sensor Initialization and Management: Develop a sensor-management service that initializes the configured sensors, maintains a registry of supported devices and GPIO pins, handles sensor read failures, and retries initialization where appropriate without requiring a system reboot. Since both sensors use GPIO, the system will manage their configured connections rather than relying on I²C scanning or USB device identification.
MQTT-Based Communication: Publish sensor readings and motion events through MQTT using standardized JSON messages containing device identity, measurement type, unit where applicable, timestamp, and value.
Live Monitoring Dashboard: Develop a basic dashboard to display temperature, humidity, and motion status using data received through the MQTT pipeline.
Reliability and Security: Implement persistent buffering during network outages, a read-only root filesystem with writable data storage, MQTT over TLS, and restricted remote access where feasible.
Performance Evaluation: Compare PlugNode Linux with Raspberry Pi OS Lite using image size, RAM usage, boot time, and running services under documented and consistent test conditions.
Documentation and Testing: Provide reproducible build instructions, architecture documentation, functional test results, and a final demonstration. Signed OTA updates and rollback will be attempted as advanced objectives if time permits.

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