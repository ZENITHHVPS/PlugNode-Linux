
#!/bin/bash
set -e

BR_VERSION=2026.02

# Always run from the repository directory
cd "$(dirname "$0")"

echo "=== PlugNode Buildroot Setup ==="

# Clone Buildroot if it does not already exist
if [ ! -d buildroot ]; then
    echo "Cloning Buildroot ${BR_VERSION}..."
    git clone --branch "$BR_VERSION" --depth 1 \
        https://gitlab.com/buildroot.org/buildroot.git buildroot
else
    echo "Buildroot directory already exists. Skipping clone."
fi

# Check that Wi-Fi configuration exists
if [ ! -f board/rootfs-overlay/etc/wpa_supplicant.conf ]; then
    echo "ERROR: Wi-Fi configuration is missing."
    echo "Copy board/wpa_supplicant.conf.example to:"
    echo "board/rootfs-overlay/etc/wpa_supplicant.conf"
    echo "Then configure your Wi-Fi credentials."
    exit 1
fi

# Copy PlugNode board configuration into Buildroot
mkdir -p buildroot/board/plugnode
cp -r board/. buildroot/board/plugnode/

# Install PlugNode defconfig
cp configs/plugnode_rpi4_defconfig \
    buildroot/configs/

# Configure Buildroot
cd buildroot
make plugnode_rpi4_defconfig

# Build the image
make

echo "=== PlugNode Build Complete ==="
echo "Images are available in buildroot/output/images/"
