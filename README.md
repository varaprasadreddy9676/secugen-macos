# secugen-macos

Open-source Python library for the **SecuGen Hamster Pro 20** (model U20-AP / FDU05) fingerprint scanner. Targets macOS (passive mode) and Linux (full protocol).

Protocol reverse-engineered from USB captures of a working Linux system. No official SDK required.

---

## Platform status

| Feature | Linux | macOS |
|---------|-------|-------|
| Full init + 300×400 capture | ✓ | ✗ (see below) |
| Passive mode (256×688 burst) | ✓ | ✓ |
| Finger presence detection | ✓ | ✓ (passive) |

### Why macOS is limited

macOS IOKit blocks **all** non-standard USB control transfers to devices with no matched kernel or DriverKit driver. The SecuGen U20-AP has a single vendor-class interface (`bInterfaceClass=0xFF`) and no CDC/HID interface that would cause macOS to load a standard driver. Without a DriverKit extension carrying Apple's `com.apple.developer.driverkit.transport.usb` entitlement, the init sequence (which uses vendor control transfers to configure the SIDO020A image sensor) cannot run.

**Bulk IN (EP 0x82) works fine** — only control transfers are blocked.

**Passive mode capability**: The sensor emits ~8 frames of raw data in the first second after power-on. These frames show the finger contact zone (high contrast between contact and non-contact areas) but NOT individual fingerprint ridges, because:
- Without I2C register initialization, the sensor uses default (non-optimal) illumination geometry
- Without `SET_EXPOSURE`, timing is uncalibrated
- Ridge detail requires sub-mm spatial resolution that depends on proper sensor tuning

Passive mode is useful for **finger presence detection** and **basic contact shape** capture. For biometric-grade fingerprint images with ridge/valley detail, use Linux with libfprint.

---

## Device

| | |
|---|---|
| USB IDs | `0x1162:0x2360` |
| Sensor | SIDO020A, I²C-configured via USB vendor control transfers |
| Full frame | 956 × 688 px, 8-bit greyscale, 657,728 bytes |
| Full output | 300 × 400 px at 500 DPI |
| Passive frame | 256 × 688 px (default sensor window, no init) |
| Bulk endpoint | IN, EP 0x82, 512-byte packets |

---

## Quick start

### Prerequisites

```bash
brew install libusb        # macOS
# or
sudo apt install libusb-1.0-0  # Debian/Ubuntu
```

```bash
pip install pyusb numpy Pillow
pip install -e .
```

### Linux — full capture

```python
from secugen import SecuGenDevice

with SecuGenDevice() as fp:
    # init_device() runs automatically in __enter__
    image = fp.capture()          # 300×400 PNG, blocks until finger
    image.save("fingerprint.png")
```

Or continuous:

```python
with SecuGenDevice() as fp:
    for image in fp.capture_loop():
        image.save(f"scan_{n}.png")
```

### macOS — passive capture

On macOS, capture fingerprints using the sensor's power-on burst:

```python
from secugen import SecuGenDevice
import time

# Step 1: background (no finger)
dev = SecuGenDevice()
dev.open()
bg = dev.passive_capture(duration=2.0)   # plug in scanner, no finger
dev.close()

# Step 2: finger capture (unplug, place finger, replug)
input("Unplug, place finger on sensor, replug — then press Enter")
dev = SecuGenDevice.wait_for_device()
dev.open()
fp = dev.passive_capture(duration=2.0)
dev.close()

# Step 3: difference image
from secugen.passive import make_fingerprint_image
result = make_fingerprint_image(bg, fp)
result.save("fingerprint.png")
```

Or use the bundled CLI (guides you through the plug/unplug steps):

```bash
python capture.py --passive
```

---

## API

### `SecuGenDevice`

```python
# Linux — full protocol
device.open()                     # open USB device
device.init_device()              # configure sensor, load calibration (~5 s)
device.capture(timeout=30.0)      # → PIL.Image 300×400
device.capture_loop()             # → generator of PIL.Image
device.close()                    # release USB

# macOS / Linux — passive mode
device.open()
image = device.passive_capture(duration=2.0)   # → PIL.Image 256×688 or None
device.close()

# Wait for scanner to appear after plug-in
dev = SecuGenDevice.wait_for_device(timeout=20.0)
```

`SecuGenDevice` is a context manager (`with SecuGenDevice() as fp:` calls `open()` + `init_device()` + `close()`).

---

## Image processing pipeline (Linux / full mode)

Ported from libfprint secugen.c:

| Stage | Operation | Size |
|-------|-----------|------|
| 1 | Band-level compensation (BLC) | 956 × 688 |
| 2 | Edge-aware unsharp mask | 956 × 688 |
| 3 | Bilinear downsample | → 300 × 400 |
| 4 | Flat-field blend correction (factory calibration data) | 300 × 400 |
| 5 | 6-directional gradient sharpening | 300 × 400 |
| 6 | Bitwise NOT invert (ridges dark on light background) | 300 × 400 |

---

## Fixing macOS vendor control transfers (help wanted)

The correct fix is a **DriverKit extension** (DEXT) that:

1. Matches the device (`idVendor=0x1162, idProduct=0x2360`)
2. Holds the `com.apple.developer.driverkit.transport.usb` entitlement (requires Apple approval)
3. Exposes a local socket or XPC interface that the Python library talks to
4. Passes all vendor control transfers through to the device

If you have an Apple Developer account and want to contribute the DEXT, see `docs/driverkit.md` for the protocol specification.

---

## Protocol reference

All USB commands reverse-engineered from `secugen/protocol.py`:

| Command | Request | Direction | Description |
|---------|---------|-----------|-------------|
| GET_DEVICE_ID | 37 | IN | 30-byte device ID string |
| LED_CONTROL | 17 | OUT | wValue=1 on, 0 off |
| SET_EXPOSURE | 64 | OUT | 4-byte [hi, lo, 0, 0] |
| START_CAPTURE | 5 | OUT | wValue=1 trigger |
| START_STREAM | 1 | OUT | begin bulk stream |
| STOP_STREAM | 2 | OUT | end bulk stream |
| GET_STATUS | 22 | IN | 4-byte status |
| I2C_REG | 34 | IN/OUT | wValue=0x0037 (I2C addr), wIndex=register |
| READ_FW_DATA | 8 | IN | wIndex=offset, read calibration flash |

---

## Tested on

- macOS 15 Sequoia, Apple Silicon (M-series), libusb 1.0.30
- Python 3.12
- SecuGen Hamster Pro 20 (U20-AP), bcdDevice=0x0106

---

## License

LGPL 2.1 or later — same as libfprint.
