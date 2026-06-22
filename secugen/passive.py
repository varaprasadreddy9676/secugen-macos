"""
Passive capture post-processing for macOS.

make_fingerprint_image() turns two raw PIL images from passive_capture()
(background and finger) into a NIST-style fingerprint image.
"""

from __future__ import annotations
import numpy as np
from PIL import Image, ImageFilter


def make_fingerprint_image(
    bg: Image.Image,
    fp: Image.Image,
    *,
    sharpen: bool = True,
) -> Image.Image:
    """
    Compute background−finger difference and return a ridge image.

    Parameters
    ----------
    bg : PIL.Image
        Raw passive frame with NO finger (brighter, from power-on burst).
    fp : PIL.Image
        Raw passive frame WITH finger (darker contact zone).
    sharpen : bool
        Apply unsharp mask to enhance ridge contrast.

    Returns
    -------
    PIL.Image
        Greyscale image (ridges dark on light background).
    """
    bg_arr = np.array(bg).astype(np.int16)
    fp_arr = np.array(fp).astype(np.int16)

    diff = np.clip(bg_arr - fp_arr, 0, 255)

    lo, hi = np.percentile(diff, 2), np.percentile(diff, 98)
    if hi > lo:
        stretched = np.clip((diff.astype(float) - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)
    else:
        stretched = diff.astype(np.uint8)

    img = Image.fromarray(stretched, mode="L")

    if sharpen:
        img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=200, threshold=8))

    return Image.fromarray(255 - np.array(img), mode="L")


def finger_detected(frame: Image.Image, bg: Image.Image, threshold: int = 20) -> bool:
    """
    Return True if a finger is present in ``frame`` relative to ``bg``.

    ``threshold`` is the minimum mean brightness drop that counts as contact.
    """
    f = np.array(frame).astype(float)
    b = np.array(bg).astype(float)
    return float((b - f).mean()) > threshold
