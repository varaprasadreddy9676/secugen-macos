"""
Unit tests for secugen pipeline and passive modules.
No hardware required.
"""
import numpy as np
import pytest
from PIL import Image

# ── Pipeline tests ────────────────────────────────────────────────────────────

def test_blc_compensate_shape():
    from secugen.pipeline import blc_compensate
    img = np.full((688, 956), 100, dtype=np.uint8)
    # blc_compensate expects a list of 16 signed int offsets (one per 2×8 region)
    offsets = [0] * 16
    result = blc_compensate(img, offsets)
    assert result.shape == (688, 956)

def test_resize_bilinear_output_size():
    from secugen.pipeline import _resize_bilinear
    src = np.random.randint(0, 200, (688, 956), dtype=np.uint8)
    dst = _resize_bilinear(src, 300, 400)
    assert dst.shape == (400, 300)

def test_process_frame_returns_expected_shape():
    from secugen.pipeline import process_frame
    # Synthetic raw frame (RAW_SIZE = 956*688 = 657728)
    raw = bytes(np.random.randint(80, 200, 956 * 688, dtype=np.uint8))
    result = process_frame(raw, {})
    assert result.shape == (400, 300)
    assert result.dtype == np.uint8

def test_finger_present_detects_change():
    from secugen.pipeline import finger_present
    # Background: uniform bright
    bg = bytes(np.full(956 * 688, 180, dtype=np.uint8))
    # Finger: centre 50% is darker
    arr = np.full((688, 956), 180, dtype=np.uint8)
    r0, r1 = int(688*0.25), int(688*0.75)
    c0, c1 = int(956*0.25), int(956*0.75)
    arr[r0:r1, c0:c1] = 120  # darker by 60 > FINGER_THRESHOLD(25)
    fp = bytes(arr)
    assert finger_present(fp, bg) is True

def test_finger_present_no_finger():
    from secugen.pipeline import finger_present
    bg = bytes(np.full(956 * 688, 180, dtype=np.uint8))
    fp = bytes(np.full(956 * 688, 178, dtype=np.uint8))   # only 2 darker
    assert finger_present(fp, bg) is False

# ── Passive tests ─────────────────────────────────────────────────────────────

def test_make_fingerprint_image_shape():
    from secugen.passive import make_fingerprint_image
    bg_arr = np.random.randint(80, 200, (688, 256), dtype=np.uint8)
    fp_arr = np.clip(bg_arr.astype(int) - 60, 0, 255).astype(np.uint8)
    bg = Image.fromarray(bg_arr, mode="L")
    fp = Image.fromarray(fp_arr, mode="L")
    result = make_fingerprint_image(bg, fp)
    assert isinstance(result, Image.Image)
    assert result.size == (256, 688)

def test_make_fingerprint_image_inverted():
    from secugen.passive import make_fingerprint_image
    # Partial-contact scenario: center has finger (dark), edges don't
    bg_arr = np.full((688, 256), 150, dtype=np.uint8)
    fp_arr = np.full((688, 256), 150, dtype=np.uint8)
    # Finger contact zone = centre 50% rows × 50% cols (darker by 100)
    r0, r1 = 688 // 4, 3 * 688 // 4
    c0, c1 = 256 // 4, 3 * 256 // 4
    fp_arr[r0:r1, c0:c1] = 50
    bg = Image.fromarray(bg_arr, mode="L")
    fp = Image.fromarray(fp_arr, mode="L")
    result = make_fingerprint_image(bg, fp, sharpen=False)
    arr = np.array(result)
    # Contact zone → high diff → stretched to ~255 → after invert → ~0 (dark)
    # Non-contact zone → diff≈0 → stretched to ~0 → after invert → ~255 (light)
    contact_mean = arr[r0:r1, c0:c1].mean()
    other_mean = arr[:r0, :].mean()
    assert contact_mean < other_mean, (
        f"Contact zone ({contact_mean:.0f}) should be darker than non-contact ({other_mean:.0f})"
    )

def test_finger_detected():
    from secugen.passive import finger_detected
    bg_arr = np.full((688, 256), 150, dtype=np.uint8)
    fp_arr = np.full((688, 256), 90, dtype=np.uint8)    # mean drop = 60 > 20
    assert finger_detected(Image.fromarray(fp_arr), Image.fromarray(bg_arr)) is True

def test_finger_detected_no_finger():
    from secugen.passive import finger_detected
    bg_arr = np.full((688, 256), 150, dtype=np.uint8)
    fp_arr = np.full((688, 256), 148, dtype=np.uint8)   # mean drop = 2 < 20
    assert finger_detected(Image.fromarray(fp_arr), Image.fromarray(bg_arr)) is False
