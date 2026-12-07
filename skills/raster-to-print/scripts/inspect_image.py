"""Inspect image dimensions, vector suitability, QR codes, and crop regions (cross-platform)."""

import argparse
import os
import cv2
import numpy as np
from PIL import Image


def assess_vector_suitability(img: Image.Image) -> tuple[bool, float]:
    """Check whether an image has enough flat/graphic regions for vector print conversion."""
    thumb = img.convert("RGB")
    thumb.thumbnail((256, 256))
    arr = np.array(thumb, dtype=np.int16)
    dx = np.max(np.abs(arr[:, 1:, :] - arr[:, :-1, :]), axis=2)
    dy = np.max(np.abs(arr[1:, :, :] - arr[:-1, :, :]), axis=2)
    flat_ratio = float((np.mean(dx <= 4) + np.mean(dy <= 4)) / 2.0)
    return flat_ratio >= 0.35, flat_ratio


def inspect(image_path: str, crop_dir: str | None) -> None:
    """Print image size, suitability check, QR payloads, and optional band crops."""
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(image_path) as img:
        w, h = img.size
        print(f"Dimensions: {w} x {h} ({img.format})")
        suitable, flat_ratio = assess_vector_suitability(img)
        if suitable:
            print(f"Vector Suitability: OK (flat-region ratio: {flat_ratio:.1%})")
        else:
            print(
                f"[Suitability WARNING] Image appears photographic / continuous-tone "
                f"(flat-region ratio: {flat_ratio:.1%} < 35%). Not suitable for raster-to-vector conversion."
            )
        if crop_dir:
            os.makedirs(crop_dir, exist_ok=True)
            band_h = max(1, h // 5)
            for i in range(5):
                y0 = i * band_h
                y1 = h if i == 4 else min(h, (i + 1) * band_h + 150)
                band = img.crop((0, y0, w, y1))
                band.thumbnail((1600, 1600))
                band.save(os.path.join(crop_dir, f"band_{i + 1}.png"))
            print(f"Saved 5 band crops to {crop_dir}")

    # Decode QR codes with OpenCV
    cv_img = cv2.imread(image_path)
    if cv_img is not None:
        detector = cv2.QRCodeDetector()
        ok, decoded, _points, _ = detector.detectAndDecodeMulti(cv_img)
        if ok and decoded:
            for idx, text in enumerate(decoded):
                if text:
                    print(f"QR[{idx}]: {text}")
        else:
            text, _pts, _ = detector.detectAndDecode(cv_img)
            if text:
                print(f"QR[0]: {text}")
            else:
                print("QR: none detected")


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect raster image and decode QR codes.")
    parser.add_argument("--image", required=True, help="Path to source image")
    parser.add_argument("--crop-dir", default=None, help="Optional directory to save band crops")
    args = parser.parse_args()
    inspect(args.image, args.crop_dir)


if __name__ == "__main__":
    main()
