"""
Image processing pipeline for the SecuGen Hamster Pro 20.

Ported from libfprint secugen.c (copyright 2026, LGPL 2.1).

Pipeline:
  1. Band compensation at 956x688        (BLC — calibration-driven)
  2. Edge-aware unsharp mask at 956x688
  3. Bilinear downsample → 300x400
  4. Flat-field blend correction          (calibration-driven)
  5. 6-directional sharpening             (calibration-driven, optional)
  6. Bitwise NOT invert

Without calibration data (stages 1, 4, 5) the output is still usable but
will have more fixed-pattern noise and lower contrast.
"""

import struct
import numpy as np

from .protocol import (
    RAW_WIDTH, RAW_HEIGHT,
    IMG_WIDTH, IMG_HEIGHT,
    REF_WIDTH, REF_HEIGHT, REF_SIZE, REF_OFFSET,
    BLC_OFFSETS_FW, CAL_VALUE_FW,
    SHARPEN_THRESH_FW, SHARPEN_AMOUNT_FW,
    BLEND_CAL_VAL, BLEND_CURVE,
    FW_DATA_SIZE,
)


# ---------------------------------------------------------------------------
# Calibration data extraction from FW dump
# ---------------------------------------------------------------------------

def extract_calibration(fw_data: bytes) -> dict:
    """
    Parse image-processing parameters from the firmware data blob.

    Returns a dict with keys:
        blc_offsets  – list of 16 int16 band-level offsets (or None)
        ref_image    – 300×400 flat-field reference as uint8 ndarray (or None)
        cal_value    – uint16 blend target (default 240)
        sharpen_threshold / sharpen_amount – uint8 sharpening params
    """
    cal = {
        "blc_offsets":       None,
        "ref_image":         None,
        "cal_value":         BLEND_CAL_VAL,
        "sharpen_threshold": 0,
        "sharpen_amount":    0,
        "sharpen_enabled":   False,
    }

    n = len(fw_data)

    # 16 × int16 BLC region offsets at fw_data[0x0e]
    if n >= BLC_OFFSETS_FW + 32:
        cal["blc_offsets"] = list(struct.unpack_from("<16h", fw_data, BLC_OFFSETS_FW))

    # uint16 blend target at fw_data[0x5892]
    if n >= CAL_VALUE_FW + 2:
        cal["cal_value"] = struct.unpack_from("<H", fw_data, CAL_VALUE_FW)[0]

    # Sharpening parameters
    if n >= SHARPEN_AMOUNT_FW + 1:
        cal["sharpen_threshold"] = fw_data[SHARPEN_THRESH_FW]
        cal["sharpen_amount"]    = fw_data[SHARPEN_AMOUNT_FW]
        cal["sharpen_enabled"]   = (cal["sharpen_threshold"] > 0 and
                                    cal["sharpen_amount"]    > 0)

    # 150×100 flat-field reference image at fw_data[0x1df8]
    if n >= REF_OFFSET + REF_SIZE:
        src = np.frombuffer(fw_data[REF_OFFSET:REF_OFFSET + REF_SIZE],
                            dtype=np.uint8).reshape(REF_HEIGHT, REF_WIDTH)
        cal["ref_image"] = _resize_bilinear(src, IMG_WIDTH, IMG_HEIGHT)

    return cal


# ---------------------------------------------------------------------------
# Image processing stages
# ---------------------------------------------------------------------------

_PHASE_TABLE = [7, 11, 13, 14, 5, 3, 6, 9, 4, 8, 2, 1]


def _blc_scale_offset(pixel: int, offset: int) -> int:
    """Brightness-dependent offset scaling for band compensation."""
    if pixel > 200:
        return offset
    elif pixel > 160:
        return (offset * 3) >> 2
    elif pixel > 100:
        return offset >> 1
    elif pixel > 70:
        return offset >> 2
    elif pixel >= 26:
        return offset >> 3
    return 0


def blc_compensate(image: np.ndarray, offsets: list) -> np.ndarray:
    """
    Per-region band compensation on a 956×688 uint8 image.
    Region layout: 2 rows × 8 columns (16 regions total).
    Modifies image in-place and returns it.
    """
    height, width = image.shape
    half_h   = height // 2
    eighth_w = width  // 8

    for region in range(16):
        rc     = region % 8
        rr     = region // 8
        x0     = rc * eighth_w
        x1     = width  - 1 if rc == 7 else (rc + 1) * eighth_w - 1
        y0     = rr * half_h
        y1     = height - 1 if rr == 1 else half_h - 1
        offset = offsets[region]

        phase_counter = -1
        for row in range(y0 + 1, y1 + 1, 2):
            phase_counter = (phase_counter + 1) % 3
            for col in range(x0, x1 + 1):
                pixel  = int(image[row, col])
                scaled = _blc_scale_offset(pixel, offset)
                quot   = scaled // 100
                rem    = scaled - quot * 100
                abs_rem = abs(rem)

                bit_idx = (col - x0) & 3
                extra = 0
                if abs_rem > 74:
                    extra = (_PHASE_TABLE[phase_counter]     >> bit_idx) & 1
                elif abs_rem > 49:
                    extra = (_PHASE_TABLE[phase_counter + 4] >> bit_idx) & 1
                elif abs_rem > 24:
                    extra = (_PHASE_TABLE[phase_counter + 8] >> bit_idx) & 1

                if scaled >= 0:
                    result = pixel - (quot + extra)
                else:
                    result = pixel - (quot - extra)

                image[row, col] = max(0, min(255, result))

    return image


def unsharp_mask(image: np.ndarray) -> np.ndarray:
    """
    Edge-aware unsharp mask on a 956×688 uint8 image.
    3×3 box filter; only boosts bright-side edges above pixel/8+2 threshold.
    Modifies image in-place and returns it.
    """
    height, width = image.shape
    original = image.copy()

    # 3×3 box filter (avoid border rows/cols)
    averaged = original.copy()
    averaged[1:-1, 1:-1] = (
        original[:-2, :-2].astype(np.uint32) + original[:-2, 1:-1] + original[:-2, 2:] +
        original[1:-1, :-2]                  + original[1:-1, 1:-1] + original[1:-1, 2:] +
        original[2:, :-2]                    + original[2:, 1:-1]   + original[2:, 2:]
    ) // 9

    # Edge-aware sharpening: rows 2..H-2, cols 1..W-2
    for r in range(2, height - 1):
        for c in range(1, width - 1):
            idx_c  = image[r, c]
            orig_c = original[r, c]
            threshold = (int(orig_c) >> 3) + 2
            neighbors = [
                original[r, c - 1], original[r, c + 1],
                original[r - 1, c], original[r + 1, c],
            ]
            if any(abs(int(orig_c) - int(n)) > threshold for n in neighbors):
                avg = int(averaged[r, c])
                if orig_c > avg + 1:
                    boost  = (int(orig_c) - avg) // 2
                    result = min(255, int(orig_c) + boost)
                    image[r, c] = result

    return image


def _resize_bilinear(src: np.ndarray, dst_w: int, dst_h: int) -> np.ndarray:
    """
    Bilinear resize using integer fixed-point weights (8-bit fraction).
    Bit-identical to the C implementation in libfprint secugen.c.
    """
    src_h, src_w = src.shape
    FRAC = 256  # 8-bit fixed point

    dst = np.empty((dst_h, dst_w), dtype=np.uint8)
    src32 = src.astype(np.int32)

    for r in range(dst_h):
        src_r = r * (src_h - 1) * FRAC // (dst_h - 1)
        r0    = src_r >> 8
        r1    = min(r0 + 1, src_h - 1)
        wr1   = src_r & (FRAC - 1)
        wr0   = FRAC - wr1

        for c in range(dst_w):
            src_c = c * (src_w - 1) * FRAC // (dst_w - 1)
            c0    = src_c >> 8
            c1    = min(c0 + 1, src_w - 1)
            wc1   = src_c & (FRAC - 1)
            wc0   = FRAC - wc1

            acc = (wr0 * wc0 * src32[r0, c0]
                 + wr0 * wc1 * src32[r0, c1]
                 + wr1 * wc0 * src32[r1, c0]
                 + wr1 * wc1 * src32[r1, c1])
            pixel = (acc + FRAC * FRAC // 2) >> 16
            dst[r, c] = min(255, pixel)

    return dst


def resize_bilinear(raw: np.ndarray) -> np.ndarray:
    """Downsample 956×688 raw frame to 300×400."""
    return _resize_bilinear(raw, IMG_WIDTH, IMG_HEIGHT)


def blend_correct(image: np.ndarray, ref_image: np.ndarray, cal_value: int) -> np.ndarray:
    """
    Flat-field blend correction.
    result = pixel + ((cal_value - ref[i]) * curve[pixel]) >> 8
    Modifies image in-place and returns it.
    """
    curve = np.frombuffer(BLEND_CURVE, dtype=np.uint8)
    img32 = image.astype(np.int32)
    ref32 = ref_image.astype(np.int32)
    crv32 = curve[img32]

    corrected = img32 + (((cal_value - ref32) * crv32) >> 8)
    image[:] = np.clip(corrected, 0, 255).astype(np.uint8)
    return image


def sharpen(src: np.ndarray, threshold: int, amount: int, limit: int = 10) -> np.ndarray:
    """
    6-directional gradient sharpening on a 300×400 image.
    Returns a new sharpened array.
    """
    height, width = src.shape
    dst = src.copy()
    neg_threshold = -threshold
    neg_amount    = -amount

    src32 = src.astype(np.int32)

    for r in range(1, height - 1):
        for c in range(1, width - 1):
            center  = src32[r, c]
            d_up    = center - src32[r - 1, c]
            d_down  = center - src32[r + 1, c]
            d_left  = center - src32[r, c - 1]
            d_right = center - src32[r, c + 1]
            d_ul    = src32[r, c - 1] - src32[r - 1, c - 1]
            d_dr    = src32[r, c + 1] - src32[r + 1, c + 1]

            if (d_up    > threshold and d_down  > threshold and
                    d_left  > threshold and d_right > threshold and
                    d_ul    > threshold and d_dr    > threshold):
                g1   = min(min(d_up, d_left), amount)
                g2   = min(min(d_down, d_right), amount)
                g3   = min(min(d_ul, d_dr), amount)
                avg  = (g1 + g2 + g3) // 3
                boost = (avg - threshold) * limit // 10
                dst[r, c] = max(0, min(255, center + boost))

            elif (d_up    < neg_threshold and d_down  < neg_threshold and
                      d_left  < neg_threshold and d_right < neg_threshold and
                      d_ul    < neg_threshold and d_dr    < neg_threshold):
                g1   = max(max(d_up, d_left), neg_amount)
                g2   = max(max(d_down, d_right), neg_amount)
                g3   = max(max(d_ul, d_dr), neg_amount)
                avg  = (g1 + g2 + g3) // 3
                boost = (avg + threshold) * limit // 10
                dst[r, c] = max(0, min(255, center + boost))

    return dst


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------

def process_frame(raw_bytes: bytes, cal: dict) -> np.ndarray:
    """
    Run the full processing pipeline on a raw 956×688 frame.

    Parameters
    ----------
    raw_bytes : bytes
        Exactly RAW_SIZE (657,728) bytes of raw sensor data.
    cal : dict
        Calibration dict from extract_calibration() or {} for defaults.

    Returns
    -------
    np.ndarray
        300×400 uint8 fingerprint image (dark ridges on bright background).
    """
    raw = np.frombuffer(raw_bytes[:RAW_WIDTH * RAW_HEIGHT], dtype=np.uint8).reshape(
        RAW_HEIGHT, RAW_WIDTH).copy()

    # Stage 1: Band compensation
    blc_offsets = cal.get("blc_offsets")
    if blc_offsets:
        raw = blc_compensate(raw, blc_offsets)

    # Stage 2: Edge-aware unsharp mask
    raw = unsharp_mask(raw)

    # Stage 3: Bilinear downsample 956×688 → 300×400
    image = resize_bilinear(raw)

    # Stage 4: Flat-field blend correction
    ref_image = cal.get("ref_image")
    if ref_image is not None:
        cal_value = int(cal.get("cal_value", BLEND_CAL_VAL))
        image = blend_correct(image, ref_image, cal_value)

    # Stage 5: 6-directional sharpening (optional)
    if cal.get("sharpen_enabled"):
        image = sharpen(
            image,
            threshold=int(cal["sharpen_threshold"]),
            amount=int(cal["sharpen_amount"]),
            limit=10,
        )

    # Stage 6: Bitwise NOT invert (ridges → dark on bright bg)
    image ^= 0xFF

    return image


def finger_present(frame_bytes: bytes, cal_bytes: bytes) -> bool:
    """
    Detect whether a finger is present by comparing the frame to a
    background calibration frame.  Mean of center 50% region > threshold.
    """
    from .protocol import FINGER_THRESHOLD

    frame = np.frombuffer(frame_bytes[:RAW_WIDTH * RAW_HEIGHT], dtype=np.uint8).reshape(
        RAW_HEIGHT, RAW_WIDTH).astype(np.int16)
    cal   = np.frombuffer(cal_bytes[:RAW_WIDTH * RAW_HEIGHT], dtype=np.uint8).reshape(
        RAW_HEIGHT, RAW_WIDTH).astype(np.int16)

    y0 = RAW_HEIGHT // 4
    y1 = 3 * RAW_HEIGHT // 4
    x0 = RAW_WIDTH  // 4
    x1 = 3 * RAW_WIDTH  // 4

    # Finger absorbs/frustrates TIR → frame darker than background cal
    diff = np.clip(cal[y0:y1, x0:x1] - frame[y0:y1, x0:x1], 0, 255)
    return bool(diff.mean() >= FINGER_THRESHOLD)
