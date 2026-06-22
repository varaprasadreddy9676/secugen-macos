"""
SecuGen Hamster Pro 20 USB driver (cross-platform, user-space).

Platform notes
--------------
Linux   Full protocol works. init_device() + capture() produce 300×400 images.
macOS   macOS IOKit blocks vendor-class control transfers for unmatched USB
        devices (pure VID/PID 0x1162:0x2360, interface class 0xFF). Until a
        DriverKit extension ships, use passive_capture() instead.

API
---
  init_device()        – I2C init + calibration (Linux only)
  capture()            – single fingerprint capture, 300×400 (Linux only)
  capture_loop()       – generator yielding images on finger detect (Linux only)
  passive_capture()    – low-level single-frame capture from power-on burst
                         (macOS + Linux, no init required, ~256×688 raw)

Requires: pyusb  (pip install pyusb)
          numpy  (pip install numpy)
          Pillow (pip install Pillow)
"""

from __future__ import annotations

import time
import logging
from typing import Generator

import usb.core
import usb.util
import numpy as np
from PIL import Image

from .protocol import (
    VENDOR_ID, PRODUCT_ID, EP_DATA,
    CTRL_OUT, CTRL_IN,
    REQ_START_STREAM, REQ_STOP_STREAM, REQ_START_CAPTURE,
    REQ_READ_FW_DATA, REQ_LED_CONTROL, REQ_GET_STATUS,
    REQ_I2C_REG, REQ_GET_DEVICE_ID, REQ_SET_EXPOSURE,
    I2C_ADDR,
    RAW_WIDTH, RAW_HEIGHT, RAW_SIZE,
    BULK_BUF_SIZE, BULK_CHUNK,
    EXPOSURE_INIT, EXPOSURE_NORMAL,
    FW_DATA_START, FW_DATA_CHUNK, FW_DATA_CHUNKS, FW_DATA_LAST_LEN, FW_DATA_SIZE,
    INIT_REGS, LATE_INIT_REGS, CAPTURE_WINDOW_REGS, FRAME_WINDOW_REGS,
    FINGER_THRESHOLD,
    CTRL_TIMEOUT, BULK_TIMEOUT, FW_TIMEOUT,
)
from .pipeline import process_frame, extract_calibration, finger_present

log = logging.getLogger(__name__)


class SecuGenDevice:
    """
    User-space macOS driver for the SecuGen Hamster Pro 20 (U20-AP).

    Usage::

        with SecuGenDevice() as fp:
            image = fp.capture()      # returns PIL.Image (300×400)
            image.save("finger.png")

    Or for live capture::

        with SecuGenDevice() as fp:
            for image in fp.capture_loop():
                image.save(f"finger_{n}.png")
                break
    """

    def __init__(self):
        self._dev = None
        self._cal: dict = {}
        self._cal_raw: bytes | None = None   # background frame for finger detection

    # ------------------------------------------------------------------
    # Context manager
    # ------------------------------------------------------------------

    def __enter__(self) -> SecuGenDevice:
        self.open()
        self.init_device()
        return self

    def __exit__(self, *_):
        self.close()

    # ------------------------------------------------------------------
    # Open / close
    # ------------------------------------------------------------------

    def open(self):
        dev = usb.core.find(idVendor=VENDOR_ID, idProduct=PRODUCT_ID)
        if dev is None:
            raise RuntimeError(
                "SecuGen Hamster Pro 20 not found. "
                "Check USB connection and run: brew install libusb"
            )
        try:
            dev.set_configuration()
        except usb.core.USBError:
            pass
        try:
            usb.util.claim_interface(dev, 0)
        except usb.core.USBError as exc:
            raise RuntimeError(f"Cannot claim USB interface: {exc}") from exc
        self._dev = dev
        log.info("Device opened: SecuGen U20-AP")

    def close(self):
        if self._dev:
            try:
                self._led(False)
            except Exception:
                pass  # silently ignore — LED control requires init (Linux only)
            try:
                usb.util.release_interface(self._dev, 0)
                usb.util.dispose_resources(self._dev)
            except Exception:
                pass
            self._dev = None
            log.info("Device closed")

    # ------------------------------------------------------------------
    # Low-level USB primitives
    # ------------------------------------------------------------------

    def _ctrl_out(self, req: int, val: int, idx: int):
        """OUT control transfer with no data payload."""
        self._dev.ctrl_transfer(CTRL_OUT, req, val, idx, None, CTRL_TIMEOUT)

    def _ctrl_out_data(self, req: int, val: int, idx: int, data: bytes | bytearray):
        """OUT control transfer with data payload."""
        self._dev.ctrl_transfer(CTRL_OUT, req, val, idx, bytes(data), CTRL_TIMEOUT)

    def _ctrl_in(self, req: int, val: int, idx: int, length: int) -> bytes:
        """IN control transfer; returns bytes."""
        result = self._dev.ctrl_transfer(CTRL_IN, req, val, idx, length, CTRL_TIMEOUT)
        return bytes(result)

    # ------------------------------------------------------------------
    # I2C helpers
    # ------------------------------------------------------------------

    def _i2c_write(self, reg: int, val: int):
        """Write a single byte to a SIDO020A sensor register via I2C-over-USB."""
        self._ctrl_out_data(REQ_I2C_REG, I2C_ADDR, reg, bytes([val]))

    def _i2c_read(self, reg: int) -> int:
        """Read a single byte from a SIDO020A sensor register."""
        result = self._ctrl_in(REQ_I2C_REG, I2C_ADDR, reg, 1)
        return result[0] if result else 0

    def _i2c_write_readback(self, reg: int, val: int):
        """Write register then read it back (diagnostic, non-fatal)."""
        self._i2c_write(reg, val)
        rb = self._i2c_read(reg)
        if rb != val:
            log.debug("I2C reg 0x%02x: wrote 0x%02x, got 0x%02x", reg, val, rb)

    def _i2c_write_regs(self, regs: list[tuple[int, int]]):
        """Write + readback a list of (reg, val) pairs."""
        for reg, val in regs:
            self._i2c_write_readback(reg, val)

    # ------------------------------------------------------------------
    # Exposure
    # ------------------------------------------------------------------

    def _set_exposure(self, exposure: int):
        """Set sensor exposure (0-65535)."""
        data = bytes([(exposure >> 8) & 0xFF, exposure & 0xFF, 0x00, 0x00])
        self._ctrl_out_data(REQ_SET_EXPOSURE, 0, 0, data)

    # ------------------------------------------------------------------
    # LED
    # ------------------------------------------------------------------

    def _led(self, on: bool):
        """Turn IR LED on or off."""
        self._ctrl_out(REQ_LED_CONTROL, 0x0001 if on else 0x0000, 0)

    # ------------------------------------------------------------------
    # Bulk frame read
    # ------------------------------------------------------------------

    def _read_raw_frame(self) -> bytes:
        """
        Read one complete raw frame (BULK_BUF_SIZE bytes) from EP 0x82.
        Reads 65 KB chunks until we have the full frame.
        """
        buf = bytearray()
        remaining = BULK_BUF_SIZE
        while remaining > 0:
            size = min(BULK_CHUNK, remaining)
            try:
                chunk = bytes(self._dev.read(EP_DATA, size, timeout=BULK_TIMEOUT))
                buf.extend(chunk)
                remaining -= len(chunk)
            except usb.core.USBTimeoutError:
                log.warning("Bulk timeout with %d bytes remaining", remaining)
                break
        return bytes(buf)

    def _capture_raw(self) -> bytes:
        """
        Execute one capture cycle:
          clear reg32 → LED on → SET_EXPOSURE → START_CAPTURE → START_STREAM
          → bulk read 657 KB → STOP_STREAM → GET_STATUS
        Returns RAW_SIZE bytes of pixel data.
        """
        self._i2c_write(0x32, 0x00)
        self._led(True)
        self._set_exposure(EXPOSURE_NORMAL)
        self._ctrl_out(REQ_START_CAPTURE, 0x0001, 0)
        self._ctrl_out(REQ_START_STREAM, 0x0000, 0)
        raw = self._read_raw_frame()
        self._ctrl_out(REQ_STOP_STREAM, 0x0000, 0)
        self._ctrl_in(REQ_GET_STATUS, 0, 0, 4)
        self._led(False)
        return raw[:RAW_SIZE]

    # ------------------------------------------------------------------
    # Firmware data read
    # ------------------------------------------------------------------

    def _read_fw_data(self) -> bytes:
        """
        Read 22,942 bytes of calibration data from device flash (6 chunks,
        starting at offset 0x2000).
        """
        buf = bytearray()
        for i in range(FW_DATA_CHUNKS):
            offset = FW_DATA_START + i * FW_DATA_CHUNK
            length = FW_DATA_LAST_LEN if i == FW_DATA_CHUNKS - 1 else FW_DATA_CHUNK
            chunk = self._ctrl_in(REQ_READ_FW_DATA, 0, offset, length)
            buf.extend(chunk)
        return bytes(buf)

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def init_device(self):
        """
        Full initialisation sequence.  Must be called once before capture().

        Sequence (mirroring libfprint secugen.c init state machine):
          1. GET_DEVICE_ID
          2. 54 I2C register writes + readbacks
          3. Power-enable (reg 0x03 = 0x05)
          4. 4 late-init register writes
          5. 8 capture-window register writes
          6. START_CAPTURE
          7. Read 22,942 bytes of firmware / calibration data
          8. Calibration capture: clear → expose → start → stream → bulk read → stop
          9. 8 frame-window register writes
         10. Post-calibration tuning: reg32=0, reg30=4, reg31=5c, reg32=24, SET_EXPOSURE
         11. Final calibration capture (stored as background for finger detection)
        """
        dev = self._dev
        log.info("Initialising SecuGen U20-AP sensor…")

        # Step 1: Get device ID
        device_id = self._ctrl_in(REQ_GET_DEVICE_ID, 0, 0, 30)
        log.info("Device ID: %s", device_id.hex())

        # Step 2: Write 54 main init registers
        log.debug("Writing %d main init registers", len(INIT_REGS))
        self._i2c_write_regs(INIT_REGS)

        # Step 3: Power enable — bring sensor out of reset
        self._i2c_write_readback(0x03, 0x05)

        # Step 4: Late init registers (written after power-on)
        self._i2c_write_regs(LATE_INIT_REGS)

        # Step 5: Capture-window registers
        self._i2c_write_regs(CAPTURE_WINDOW_REGS)

        # Step 6: Trigger a single capture to allow FW data read
        self._ctrl_out(REQ_START_CAPTURE, 0x0001, 0)

        # Step 7: Read factory calibration data from device flash
        log.debug("Reading firmware / calibration data…")
        fw_data = self._read_fw_data()
        log.info("FW data: %d bytes", len(fw_data))
        self._cal = extract_calibration(fw_data)
        log.info(
            "Calibration: blc=%s  cal_value=%d  sharpen=%s",
            "yes" if self._cal.get("blc_offsets") else "no",
            self._cal.get("cal_value", 240),
            "yes" if self._cal.get("sharpen_enabled") else "no",
        )

        # Step 8: Calibration capture (background frame with no finger)
        log.debug("Taking calibration capture…")
        self._i2c_write(0x32, 0x00)
        self._set_exposure(EXPOSURE_INIT)
        self._ctrl_out(REQ_START_CAPTURE, 0x0001, 0)
        self._ctrl_out(REQ_START_STREAM, 0x0000, 0)
        cal_frame = self._read_raw_frame()
        self._ctrl_out(REQ_STOP_STREAM, 0x0000, 0)

        # Step 9: Frame-window registers
        self._i2c_write_regs(FRAME_WINDOW_REGS)

        # Step 10: Post-calibration tuning
        self._i2c_write_readback(0x32, 0x00)
        self._i2c_write_readback(0x30, 0x04)
        self._i2c_write_readback(0x31, 0x5c)
        self._i2c_write_readback(0x32, 0x24)
        self._set_exposure(EXPOSURE_NORMAL)

        # Step 11: Final calibration capture (no-finger background for live detection)
        log.debug("Taking final calibration capture…")
        self._i2c_write(0x32, 0x00)
        self._set_exposure(EXPOSURE_NORMAL)
        self._ctrl_out(REQ_START_CAPTURE, 0x0001, 0)
        self._ctrl_out(REQ_START_STREAM, 0x0000, 0)
        self._cal_raw = self._read_raw_frame()
        self._ctrl_out(REQ_STOP_STREAM, 0x0000, 0)

        log.info("Device initialised and ready.")

    # ------------------------------------------------------------------
    # Public capture API
    # ------------------------------------------------------------------

    def capture(self, timeout: float = 30.0) -> Image.Image:
        """
        Wait for a finger, capture it, process it, and return a PIL Image.

        Parameters
        ----------
        timeout : float
            Maximum seconds to wait for a finger (default 30).

        Returns
        -------
        PIL.Image.Image
            300×400 8-bit greyscale fingerprint image.

        Raises
        ------
        TimeoutError
            If no finger is placed within ``timeout`` seconds.
        """
        deadline = time.monotonic() + timeout
        log.debug("Waiting for finger (timeout=%.1f s)…", timeout)

        while time.monotonic() < deadline:
            raw = self._capture_raw()
            if self._cal_raw and finger_present(raw, self._cal_raw):
                break
        else:
            raise TimeoutError("No finger detected within timeout")

        return self._to_pil(raw)

    def capture_loop(
        self,
        lift_threshold: int | None = None,
    ) -> Generator[Image.Image, None, None]:
        """
        Continuously yield fingerprint images as fingers are placed and lifted.

        Parameters
        ----------
        lift_threshold : int, optional
            If provided, use this brightness threshold to detect lift instead
            of the calibration comparison (useful when cal is unavailable).

        Yields
        ------
        PIL.Image.Image
            300×400 8-bit greyscale fingerprint image.
        """
        waiting_for_lift = False
        log.info("Live capture started. Place finger on scanner. Ctrl-C to stop.")

        while True:
            raw = self._capture_raw()
            present = (
                finger_present(raw, self._cal_raw)
                if self._cal_raw
                else np.frombuffer(raw[:RAW_SIZE], dtype=np.uint8).mean() > 60
            )

            if not waiting_for_lift and present:
                log.info("Finger detected — processing…")
                waiting_for_lift = True
                yield self._to_pil(raw)
            elif waiting_for_lift and not present:
                waiting_for_lift = False
                log.info("Finger lifted — ready.")

    # ------------------------------------------------------------------
    # Passive capture (macOS compatible)
    # ------------------------------------------------------------------

    PASSIVE_FRAME_W = 256
    PASSIVE_FRAME_H = 688

    @classmethod
    def wait_for_device(cls, timeout: float = 20.0):
        """Block until the scanner appears on USB. Returns a new SecuGenDevice."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            d = usb.core.find(idVendor=VENDOR_ID, idProduct=PRODUCT_ID)
            if d:
                return cls()
            time.sleep(0.05)
        raise TimeoutError("Scanner not detected within timeout")

    def passive_capture(self, duration: float = 2.0) -> Image.Image | None:
        """
        Read the power-on burst from EP 0x82 and return the brightest frame.

        On macOS the device emits ~8 sensor frames in the first second after
        power-on.  Frames 6-8 are brightest (full IR illumination). This method
        reads for ``duration`` seconds and returns the brightest as a PIL image.

        Returns None if no usable data arrives (device already awake).

        Call immediately after device.open() for best results; do not call
        init_device() first (that requires control transfers).
        """
        fw = self.PASSIVE_FRAME_W
        fh = self.PASSIVE_FRAME_H
        frame_sz = fw * fh

        buf = bytearray()
        t0 = time.monotonic()
        while time.monotonic() - t0 < duration:
            try:
                buf.extend(bytes(self._dev.read(EP_DATA, 512, timeout=150)))
            except usb.core.USBTimeoutError:
                pass

        n_frames = len(buf) // frame_sz
        if n_frames == 0:
            return None

        best = None
        best_mean = -1.0
        for i in range(n_frames):
            f = np.frombuffer(bytes(buf[i * frame_sz:(i + 1) * frame_sz]), dtype=np.uint8)
            m = float(f.mean())
            if m > best_mean:
                best_mean = m
                best = f.reshape(fh, fw)

        log.debug("passive_capture: %d frames, peak mean=%.1f", n_frames, best_mean)

        if best_mean < 5.0:
            log.warning("passive_capture: low brightness (%.1f) — device may already be awake", best_mean)
            return None

        return Image.fromarray(best, mode="L")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _to_pil(self, raw: bytes) -> Image.Image:
        """Run the image processing pipeline and return a PIL Image."""
        arr = process_frame(raw, self._cal)
        return Image.fromarray(arr, mode="L")
