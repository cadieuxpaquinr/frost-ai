"""Evidence for carrying an automatic SKU onto an unidentified observation."""

from enum import Enum, auto

import numpy as np


class Support(Enum):
    SUPPORTED = auto()
    CONTRADICTED = auto()
    INSUFFICIENT = auto()


def similarity(a, b):
    """Return None for missing evidence. Orthogonal descriptors score zero."""
    if not a or not b or len(a) != len(b):
        return None
    x, y = np.asarray(a, float), np.asarray(b, float)
    norm = np.linalg.norm(x) * np.linalg.norm(y)
    if not norm or not np.isfinite(norm):
        return None
    return float((x @ y) / norm)


def sku_support(sku, observation, score, threshold):
    evidence = observation.get("evidence", {})
    if any(code != sku for code in evidence.get("barcode", [])):
        return Support.CONTRADICTED
    if any(
        candidate["code"] == sku and candidate.get("conflict")
        for candidate in evidence.get("candidates", [])
    ):
        return Support.CONTRADICTED
    if score is None:
        return Support.INSUFFICIENT
    return Support.SUPPORTED if score >= threshold else Support.CONTRADICTED
