#!/usr/bin/env python3
"""
SecuGen Hamster Pro 20 — fingerprint capture CLI.

Modes:
  --passive    macOS mode (no control transfers). Guides through unplug/replug.
  (default)    Linux full mode (init + 300x400 capture).

Examples:
    python capture.py --passive              # macOS passive mode
    python capture.py --count 3             # Linux, 3 captures
    python capture.py --out /tmp/fp.png     # Linux, single output path
    python capture.py --verbose             # debug logging
"""

import argparse
import logging
import subprocess
import sys
import time
from pathlib import Path


def run_passive():
    """
    macOS passive capture: uses power-on burst (no control transfers).
    Guides user through unplug/replug cycle.
    """
    import usb.core
    from secugen import SecuGenDevice, make_fingerprint_image

    print("=" * 55)
    print("  SecuGen Hamster Pro 20 — macOS Passive Capture")
    print("=" * 55)
    print()
    print("Note: macOS blocks vendor control transfers for this device.")
    print("Using power-on sensor burst (passive mode).")
    print()

    PEAK_THRESH = 20  # frame mean threshold for "real data"

    def read_burst(dev, duration=2.0):
        dev.open()
        img = dev.passive_capture(duration=duration)
        dev.close()
        return img

    # ── Step 1: Background ─────────────────────────────────
    print("Step 1/3  Background capture")
    dev = usb.core.find(idVendor=0x1162, idProduct=0x2360)
    bg = None

    if dev:
        print("  Scanner detected. Reading burst (2 s)…", flush=True)
        d = SecuGenDevice()
        d.open()
        bg = d.passive_capture()
        d.close()
        import numpy as np
        if bg and np.array(bg).mean() < PEAK_THRESH:
            print(f"  Low brightness ({bg.mean():.1f}). Scanner already awake — please unplug.")
            bg = None

    if bg is None:
        input("  Unplug scanner. Press Enter when unplugged → ")
        while usb.core.find(idVendor=0x1162, idProduct=0x2360):
            time.sleep(0.1)
        print("  Plug scanner back in WITHOUT touching the sensor…", flush=True)
        try:
            d = SecuGenDevice.wait_for_device(timeout=15)
            d.open()
            bg = d.passive_capture()
            d.close()
        except TimeoutError:
            print("ERROR: Scanner not detected."); sys.exit(1)

    if not bg:
        print("ERROR: No usable background frame."); sys.exit(1)
    import numpy as np
    print(f"  ✓ Background: mean={np.array(bg).mean():.1f}")
    bg.save("/tmp/sg_background.png")

    # ── Step 2: Finger capture ─────────────────────────────
    print()
    print("Step 2/3  Fingerprint capture")
    print("  UNPLUG scanner → place finger flat on sensor glass → plug back in")
    input("  Press Enter when you're about to replug (finger already on sensor): ")

    while usb.core.find(idVendor=0x1162, idProduct=0x2360):
        time.sleep(0.05)
    print("  Waiting for scanner (keep finger on sensor)…", flush=True)
    try:
        d = SecuGenDevice.wait_for_device(timeout=15)
        d.open()
        fp = d.passive_capture()
        d.close()
    except TimeoutError:
        print("ERROR: Scanner not detected."); sys.exit(1)

    if not fp:
        print("ERROR: No finger frame."); sys.exit(1)
    fp_mean = np.array(fp).mean()
    bg_mean = np.array(bg).mean()
    contrast = bg_mean - fp_mean
    print(f"  ✓ Finger frame: mean={fp_mean:.1f}  (contrast Δ={contrast:.1f})")
    fp.save("/tmp/sg_finger.png")

    if contrast < 10:
        print("  ⚠ Low contrast. Try placing finger more firmly.")

    # ── Step 3: Process ───────────────────────────────────
    print()
    print("Step 3/3  Processing ridge image…")
    result = make_fingerprint_image(bg, fp)
    out_path = "/tmp/fingerprint_passive.png"
    result.save(out_path, dpi=(250, 250))
    subprocess.Popen(["open", out_path])
    print(f"\n✓ Saved: {out_path}")


def run_full(args):
    """Linux full-protocol capture."""
    from secugen import SecuGenDevice
    from secugen.protocol import IMG_WIDTH, IMG_HEIGHT

    saved = 0
    out_dir = Path("/tmp")
    single_out = Path(args.out) if args.out else None

    print("Connecting to SecuGen Hamster Pro 20…", flush=True)

    try:
        dev = SecuGenDevice()
        dev.open()
        print("Initialising sensor (takes ~5 s)…", flush=True)
        dev.init_device()
        print(f"Ready. Output: {IMG_WIDTH}×{IMG_HEIGHT} PNG @ 500 DPI", flush=True)
        print("\n>>> Place your finger on the scanner. Ctrl-C to quit. <<<\n", flush=True)

        for image in dev.capture_loop():
            saved += 1
            out_path = single_out if (single_out and args.count <= 1) else out_dir / f"fingerprint_{saved:02d}.png"
            image.save(str(out_path), dpi=(500, 500))
            print(f"[{saved}] Saved → {out_path}", flush=True)
            subprocess.Popen(["open", str(out_path)])
            if args.count and saved >= args.count:
                break
            print("    Lift finger for next scan…\n", flush=True)

    except KeyboardInterrupt:
        print("\n\nStopped.", flush=True)
    except RuntimeError as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        sys.exit(1)
    finally:
        try:
            dev.close()
        except Exception:
            pass

    print(f"\nTotal captures: {saved}")


def main():
    parser = argparse.ArgumentParser(description="SecuGen Hamster Pro 20 fingerprint capture")
    parser.add_argument("--passive", action="store_true",
                        help="macOS passive mode (no control transfers, plug/unplug guided)")
    parser.add_argument("--count", "-n", type=int, default=0,
                        help="Number of captures (0 = unlimited, full mode only)")
    parser.add_argument("--out", "-o", type=str, default=None,
                        help="Output path (single capture, full mode only)")
    parser.add_argument("--timeout", "-t", type=float, default=30.0,
                        help="Wait timeout in seconds (full mode only)")
    parser.add_argument("--verbose", "-v", action="store_true",
                        help="Debug logging")
    args = parser.parse_args()

    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s  %(levelname)s  %(message)s",
                        datefmt="%H:%M:%S")

    if args.passive:
        run_passive()
    else:
        run_full(args)


if __name__ == "__main__":
    main()
