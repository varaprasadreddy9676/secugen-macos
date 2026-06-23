#!/bin/bash
# Run this INSIDE the Ubuntu VM after installation to set up SecuGen scanning.
set -e

echo "=== SecuGen Linux Test Environment Setup ==="

sudo apt-get update -q
sudo apt-get install -y python3-pip libusb-1.0-0 libusb-1.0-0-dev usbutils git

pip3 install --break-system-packages pyusb numpy Pillow 2>/dev/null || pip3 install pyusb numpy Pillow

[ ! -d ~/secugen-macos ] && git clone https://github.com/varaprasadreddy9676/secugen-macos ~/secugen-macos

echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="1162", ATTR{idProduct}=="2360", MODE="0666", GROUP="plugdev"' \
    | sudo tee /etc/udev/rules.d/99-secugen.rules
sudo udevadm control --reload-rules
sudo usermod -aG plugdev $USER

echo ""
echo "Done. Replug the scanner, then:"
echo "  lsusb | grep 1162    # verify visible"
echo "  cd ~/secugen-macos && python3 capture.py"
