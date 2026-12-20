import cv2, zxingcpp


def run(d, c):
    codes = []
    for t in d["tracks"]:
        hits = set()
        for v in t["views"]:
            for r in zxingcpp.read_barcodes(cv2.imread(v["crop"])):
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
