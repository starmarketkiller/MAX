"""Offline decoder of synthetic Freefall observe responses. No transport or effects."""
import json
from hashlib import sha256

def preview_fixture(blocks):
    if not isinstance(blocks, list) or len(blocks) != 2:
        raise ValueError("invalid fixture")
    meta, image = blocks
    if not isinstance(meta, dict) or not isinstance(image, dict):
        raise ValueError("invalid blocks")
    if meta.get("type") != "text" or image.get("type") != "image":
        raise ValueError("invalid block types")
    raw = meta.get("text")
    if not isinstance(raw, str) or len(raw) > 4096:
        raise ValueError("invalid metadata")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("mode") != "dry-run":
        raise ValueError("dry-run fixture required")
    if image.get("mimeType") != "image/jpeg":
        raise ValueError("unexpected image type")
    # Deliberately never decode, retain or return image data or arbitrary labels.
    return {"mode": "SYNTHETIC_PREVIEW", "executed": False,
            "metadata_sha256": sha256(raw.encode()).hexdigest(),
            "image_processed": False, "real_result": False}
