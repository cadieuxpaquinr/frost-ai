"""Reference labels belong to evaluation only. Never forward them to workers."""

from collections import Counter
from pathlib import Path
from inv.visibility import possibly_occluded


def barcode_label(path):
    import cv2, zxingcpp

    x = cv2.imread(str(path))
    if x is None:
        raise ValueError(f"Unreadable reference photo {path}")
    codes = {
        b.text.zfill(13)
        for b in zxingcpp.read_barcodes(x)
        if b.valid
        and b.text.isdigit()
        and len(b.text) in (8, 12, 13, 14)
        and b.format
        in (
            zxingcpp.BarcodeFormat.EAN8,
            zxingcpp.BarcodeFormat.EAN13,
            zxingcpp.BarcodeFormat.UPCA,
        )
    }
    if len(codes) != 1:
        raise ValueError(
            f"Expected one distinct retail barcode in {path}, got {len(codes)}"
        )
    return codes.pop()


def expected_counts(session):
    if "expected_photos" in session:
        if "expected" in session or not isinstance(session["expected_photos"], list):
            raise ValueError(
                "Use either an expected mapping or an expected_photos list"
            )
        return Counter(barcode_label(Path(path)) for path in session["expected_photos"])
    if "expected" in session:
        return Counter(session["expected"])
    return None


def compare(data, expected):
    actual = Counter(
        x["sku"] for x in data["inventory"] if x["state"] == "present" and x.get("sku")
    )
    row = dict(
        status=data["status"],
        opening_status=data.get("opening_status"),
        counts=dict(actual),
        possibly_occluded=possibly_occluded(data),
        recently_removed=[
            x.get("sku") for x in data["inventory"] if x["state"] == "recently_removed"
        ],
        unknown_units=sum(x["state"] == "unknown_present" for x in data["inventory"]),
    )
    if expected is not None:
        row.update(
            expected=dict(expected),
            matched=dict(actual & expected),
            extra=dict(actual - expected),
            missing=dict(expected - actual),
        )
    return row
