import cv2, zxingcpp
from inv.telemetry import serial


def run(d, c):
    codes = []
    groups = (
        ([path] for path in d["crops"])
        if "crops" in d
        else ([v["crop"] for v in tr["views"]] for tr in d["tracks"])
    )
    for paths in groups:
        hits = set()
        for path in paths:
            image = cv2.imread(path)
            for r in serial("barcode", image, zxingcpp.read_barcodes, image):
                if (
                    r.valid
                    and r.text.isdigit()
                    and len(r.text) in (8, 12, 13, 14)
                    and r.format
                    in (
                        zxingcpp.BarcodeFormat.EAN8,
                        zxingcpp.BarcodeFormat.EAN13,
                        zxingcpp.BarcodeFormat.UPCA,
                    )
                ):
                    hits.add(r.text.zfill(13))
        codes.append(sorted(hits))
    return dict(codes=codes)
