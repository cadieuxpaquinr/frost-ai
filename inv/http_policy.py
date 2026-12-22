"""Shared input rules for both browser listeners and release control."""

import json


def unique_fields(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("Repeated JSON field")
        data[key] = value
    return data


def read_object(stream, size, limit):
    if not 0 < size <= limit:
        raise ValueError("Invalid request size")
    raw = stream.read(size)
    if len(raw) != size:
        raise ValueError("Incomplete request")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
        if not isinstance(value, dict):
            raise ValueError
        # Also reject non-finite numbers and unpaired Unicode surrogates.
        json.dumps(value, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise ValueError("Invalid JSON object") from None
    return value


def content_length(headers, method):
    for field in (
        "Host",
        "Origin",
        "Content-Length",
        "Content-Type",
        "Authorization",
        "X-Frost-Key",
        "X-Frost-Filename",
        "Sec-Fetch-Site",
    ):
        if len(headers.get_all(field, [])) > 1:
            raise ValueError
    if not headers.get("Host") or "Transfer-Encoding" in headers:
        raise ValueError
    raw = headers.get("Content-Length", "0")
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 18:
        raise ValueError
    size = int(raw)
    if method in ("GET", "HEAD") and size:
        raise ValueError
    return size
