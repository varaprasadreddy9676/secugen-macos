"""
SecuGen Hamster Pro 20 (FDU05 / U20-AP) USB protocol constants.

Protocol reverse-engineered from USB packet captures and documented in
the libfprint secugen.c driver (copyright 2026, LGPL 2.1).

Device: SecuGen U20-AP, USB 0x1162:0x2360
Sensor: SIDO020A, configured via I2C-over-USB vendor control transfers.
Raw frame: 956×688 = 657,728 bytes, streamed via Bulk IN EP 0x82.
"""

VENDOR_ID  = 0x1162
PRODUCT_ID = 0x2360

# Bulk IN endpoint for frame data
EP_DATA = 0x82

# Control transfer directions
CTRL_OUT = 0x40   # vendor | device | host-to-device
CTRL_IN  = 0xC0   # vendor | device | device-to-host

# Vendor request codes
REQ_START_STREAM   = 1
REQ_STOP_STREAM    = 2
REQ_START_CAPTURE  = 5
REQ_READ_FW_DATA   = 8
REQ_LED_CONTROL    = 17
REQ_GET_STATUS     = 22
REQ_I2C_REG        = 34   # 0x22
REQ_GET_DEVICE_ID  = 37   # 0x25
REQ_SET_EXPOSURE   = 64   # 0x40

# I2C wValue used for all REQ_I2C_REG transfers
I2C_ADDR = 0x0037

# Raw sensor dimensions (SIDO020A full readout)
RAW_WIDTH  = 956
RAW_HEIGHT = 688
RAW_SIZE   = RAW_WIDTH * RAW_HEIGHT      # 657,728

# Actual USB stream size (RAW_SIZE + 192 trailing bytes)
BULK_BUF_SIZE = 657920
BULK_CHUNK    = 65536   # per-URB read size (multiple of 512-byte max-packet)

# Output image dimensions (downsampled to 500 DPI)
IMG_WIDTH  = 300
IMG_HEIGHT = 400
IMG_SIZE   = IMG_WIDTH * IMG_HEIGHT      # 120,000

# DPI / pixels-per-mm
DPI  = 500
PPMM = 19.685   # 500 / 25.4

# Exposure values
EXPOSURE_INIT   = 1000
EXPOSURE_NORMAL = 1116

# Firmware data (stored in device flash starting at 0x2000)
FW_DATA_START      = 0x2000
FW_DATA_CHUNK      = 4096
FW_DATA_CHUNKS     = 6
FW_DATA_LAST_LEN   = 2462
FW_DATA_SIZE       = 22942

# Calibration data offsets within FW data
BLC_OFFSETS_FW      = 0x0e      # 16 × int16 band-level compensation offsets
CAL_VALUE_FW        = 0x5892    # uint16 blend target (usually 240)
SHARPEN_THRESH_FW   = 0x599C    # uint8 sharpening threshold
SHARPEN_AMOUNT_FW   = 0x599D    # uint8 sharpening amount

# Reference flat-field image in FW data (150×100, used for blend correction)
REF_WIDTH  = 150
REF_HEIGHT = 100
REF_SIZE   = REF_WIDTH * REF_HEIGHT   # 15,000
REF_OFFSET = 0x1df8   # offset into FW data buffer

# Blend target when FW cal unavailable
BLEND_CAL_VAL = 240

# Finger detection: mean of center 50% of frame vs calibration frame
FINGER_THRESHOLD = 25

# USB timeouts (ms)
CTRL_TIMEOUT = 2000
BULK_TIMEOUT = 10000
FW_TIMEOUT   = 5000

# SIDO020A I2C registers – Phase 1 main init (54 registers)
INIT_REGS = [
    (0x03, 0x02),  # Power/reset control – hold in reset
    (0x04, 0x81),
    (0x05, 0x0a),
    (0x08, 0x00),
    (0x09, 0x11),
    (0x0a, 0x11),
    (0x10, 0x11),
    (0x11, 0x23),
    (0x12, 0x85),
    (0x13, 0x00),
    (0x14, 0x27),
    (0x16, 0xb6),
    (0x30, 0x01),
    (0x31, 0xc0),
    (0x32, 0x08),
    (0x41, 0x00),
    (0x42, 0x00),
    (0x43, 0x06),
    (0x44, 0x43),
    (0x45, 0x00),
    (0x46, 0x00),
    (0x47, 0x04),
    (0x48, 0xb3),
    (0x49, 0x00),
    (0x4a, 0x20),
    (0x4b, 0x00),
    (0x4c, 0x00),
    (0x4d, 0x00),
    (0x4e, 0x00),
    (0x60, 0x0b),
    (0x61, 0x16),
    (0x62, 0x32),
    (0x63, 0x80),
    (0x71, 0x08),
    (0x80, 0xf8),
    (0x81, 0x06),
    (0x90, 0xaa),
    (0x91, 0x08),
    (0x92, 0x10),
    (0x93, 0x40),
    (0x94, 0x04),
    (0x95, 0x01),
    (0x96, 0x02),
    (0x97, 0x08),
    (0x98, 0x10),
    (0x99, 0x08),
    (0x9a, 0x03),
    (0x9b, 0xb0),
    (0x9c, 0x08),
    (0x9d, 0x24),
    (0x9e, 0x30),
    (0xb7, 0x15),
    (0xb8, 0x28),
    (0xb9, 0x04),
]

# Phase 2 late init (written after power-enable reg 0x03 = 0x05)
LATE_INIT_REGS = [
    (0xa5, 0x00),
    (0xa6, 0x00),
    (0xa7, 0x00),
    (0xa8, 0x00),
]

# Phase 3 capture window (written after late init)
CAPTURE_WINDOW_REGS = [
    (0x41, 0x00), (0x42, 0xfa), (0x43, 0x04), (0x44, 0x4f),
    (0x45, 0x00), (0x46, 0x28), (0x47, 0x03), (0x48, 0x23),
]

# Phase 6 frame window (written after calibration capture)
FRAME_WINDOW_REGS = [
    (0x41, 0x01), (0x42, 0x48), (0x43, 0x03), (0x44, 0xbf),
    (0x45, 0x00), (0x46, 0xcc), (0x47, 0x02), (0x48, 0xb3),
]

# S-curve for flat-field blend correction (256 entries)
BLEND_CURVE = bytes([
      0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,   0,
      0,   1,   2,   3,   4,   5,   6,   7,   8,   9,  10,  11,  12,  13,  14,  15,
     16,  17,  19,  21,  23,  25,  27,  29,  31,  32,  34,  36,  38,  40,  42,  44,
     46,  47,  49,  51,  53,  55,  57,  59,  61,  62,  64,  66,  68,  70,  72,  74,
     76,  77,  79,  81,  83,  85,  87,  89,  91,  92,  94,  96,  98, 100, 102, 104,
    106, 107, 109, 111, 113, 115, 117, 119, 121, 122, 124, 126, 128, 130, 132, 134,
    136, 137, 138, 139, 141, 142, 143, 144, 146, 147, 148, 149, 151, 152, 153, 154,
    156, 157, 158, 159, 161, 162, 163, 164, 166, 167, 168, 169, 171, 172, 173, 174,
    176, 177, 178, 179, 181, 182, 183, 184, 186, 187, 188, 189, 191, 192, 193, 194,
    196, 197, 198, 199, 201, 202, 203, 204, 206, 207, 208, 209, 211, 212, 213, 214,
    216, 217, 218, 219, 221, 222, 223, 224, 226, 227, 228, 229, 231, 232, 233, 234,
    236, 237, 238, 239, 240, 241, 243, 244, 245, 246, 247, 249, 250, 251, 252, 253,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255,
    255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255,
])
