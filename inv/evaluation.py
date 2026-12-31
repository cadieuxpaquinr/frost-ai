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
        counts = session["expected"]
        if not isinstance(counts, dict) or not all(
            isinstance(code, str) and code.strip() for code in counts
        ):
            raise ValueError("expected must map quoted SKU codes to counts")
        return +Counter({code: count(value, code) for code, value in counts.items()})
    return None


def count(value, field):
    if type(value) is not int or value < 0:
        raise ValueError(f"{field} requires a nonnegative integer")
    return value


def reference(session):
    expected = expected_counts(session)
    fields = ("expected_unknown_units", "expected_pending_units")
    if expected is None and any(key in session for key in fields):
        raise ValueError("Supply expected or expected_photos with unit labels")
    return dict(expected=expected, **{k: count(session.get(k, 0), k) for k in fields})


def transitions(previous, current):
    """Compare net changes. None keeps unknowns distinct from every SKU."""

    def units(row, expected=False):
        values = Counter(row["expected" if expected else "counts"])
        values[None] = row["expected_unknown_units" if expected else "unknown_units"]
        return values

    def split(values):
        return dict(unknown_units=values.pop(None, 0), counts=dict(values))

    old, new = units(previous), units(current)
    start, end = units(previous, True), units(current, True)
    supported = old & start
    return dict(
        additions=split(new - old),
        expected_additions=split(end - start),
        removals=split(old - new),
        expected_removals=split(start - end),
        stale_retained=split((supported & new) - end),
        false_removals=split((supported & end) - new),
    )


def compare(
    data, expected, *, expected_unknown_units=0, expected_pending_units=0, previous=None
):
    items = data["inventory"]
    actual = Counter(
        x["sku"] for x in items if x["state"] == "present" and x.get("sku")
    )
    unknown = sum(
        x["state"] == "unknown_present"
        or (x["state"] == "present" and not x.get("sku"))
        for x in items
    )
    pending = sum(x["state"] == "pending_addition" for x in items)
    review = bool(data.get("needs_review") or any(x.get("needs_review") for x in items))
    corrected = any(x.get("identity") or x.get("manually_removed") for x in items)
    row = dict(
        status=data["status"],
        opening_status=data.get("opening_status"),
        counts=dict(actual),
        possibly_occluded=possibly_occluded(data),
        recently_removed=[
            x.get("sku") for x in items if x["state"] == "recently_removed"
        ],
        unknown_units=unknown,
        pending_units=pending,
        physical_units=actual.total() + unknown,
        needs_review=review,
        manual_correction=corrected,
    )
    if expected is not None:
        exact = (
            actual == expected
            and unknown == expected_unknown_units
            and pending == expected_pending_units
        )
        row.update(
            expected=dict(expected),
            matched=dict(actual & expected),
            extra=dict(actual - expected),
            missing=dict(expected - actual),
            expected_unknown_units=expected_unknown_units,
            unexpected_unknown_units=max(0, unknown - expected_unknown_units),
            missing_unknown_units=max(0, expected_unknown_units - unknown),
            expected_pending_units=expected_pending_units,
            expected_physical_units=expected.total() + expected_unknown_units,
            exact_inventory=exact,
            intervention_free_success=exact
            and data["status"] in ("empty", "occupied")
            and not (review or corrected or pending),
        )
        if previous is not None and "expected" in previous:
            row["transitions"] = transitions(previous, row)
    return row


def calibration_scores(outputs, sessions):
    """Score the five ordered AKS exports without assuming linked sessions."""
    if len(outputs) != 5 or len(sessions) != 5:
        raise ValueError("Calibration requires five outputs and five labels")
    results = []
    for (units, review, _changes), session in zip(outputs, sessions, strict=True):
        labels = reference(session)
        if labels["expected"] is None:
            raise ValueError("Missing calibration label")
        inventory = [
            dict(sku=sku, state=state, needs_review=flag) for sku, state, flag in units
        ]
        row = compare(
            dict(status=None, inventory=inventory, needs_review=review), **labels
        )
        # This export omits close status, corrections and occlusion evidence.
        for key in (
            "status",
            "opening_status",
            "manual_correction",
            "possibly_occluded",
            "intervention_free_success",
        ):
            del row[key]
        results.append(row)
    return results
