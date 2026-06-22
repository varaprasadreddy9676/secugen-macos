"""
secugen — open-source Python library for SecuGen Hamster Pro 20 (U20-AP).

Linux (full protocol)::

    from secugen import SecuGenDevice

    with SecuGenDevice() as fp:
        image = fp.capture()      # 300×400 PNG
        image.save("fingerprint.png")

macOS (passive mode)::

    from secugen import SecuGenDevice
    from secugen.passive import make_fingerprint_image

    dev = SecuGenDevice()
    dev.open()
    bg = dev.passive_capture()    # plug in, no finger
    dev.close()
    # unplug → place finger → replug
    dev = SecuGenDevice.wait_for_device()
    dev.open()
    fp = dev.passive_capture()
    dev.close()
    make_fingerprint_image(bg, fp).save("fingerprint.png")

Requirements:
    pip install pyusb numpy Pillow
    brew install libusb  # macOS
"""

from .device import SecuGenDevice
from .pipeline import process_frame, extract_calibration
from .passive import make_fingerprint_image, finger_detected
from .protocol import (
    VENDOR_ID, PRODUCT_ID,
    IMG_WIDTH, IMG_HEIGHT, DPI,
    RAW_WIDTH, RAW_HEIGHT,
)

__version__ = "0.1.0"
__all__ = [
    "SecuGenDevice",
    "process_frame",
    "extract_calibration",
    "make_fingerprint_image",
    "finger_detected",
    "VENDOR_ID",
    "PRODUCT_ID",
    "IMG_WIDTH",
    "IMG_HEIGHT",
    "DPI",
    "RAW_WIDTH",
    "RAW_HEIGHT",
]
