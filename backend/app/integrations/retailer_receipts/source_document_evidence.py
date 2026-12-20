"""Receipt-bound original-document integrity; no database or parser authority.

New AH imports anchor the received PDF digest inside the raw JSON whose
hash is persisted in raw_receipts. Late captures use an immutable companion
record linked to that verified raw hash, never a rewrite of the old source.
Neither hash proves the retailer's identity, nor correctness of parsed facts.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

MAX_SOURCE_DOCUMENT_BYTES = 8 * 1024 * 1024


def read_bounded(path: Path, root: Path) -> bytes:
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("outside_storage")
    if not path.is_file() or path.stat().st_size > MAX_SOURCE_DOCUMENT_BYTES:
        raise ValueError("missing_or_oversized_source")
    with path.open("rb") as stream:
        data = stream.read(MAX_SOURCE_DOCUMENT_BYTES + 1)
    if len(data) > MAX_SOURCE_DOCUMENT_BYTES:
        raise ValueError("oversized_source")
    return data


def original_pdf_path(storage_path: Path) -> Path:
    return Path(str(storage_path) + ".source-preview.pdf")


def late_pdf_capture_path(storage_path: Path) -> Path:
    return Path(str(original_pdf_path(storage_path)) + ".capture.json")


def valid_sha256(value) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(
        c in "0123456789abcdef" for c in value)


def late_pdf_capture_bytes(raw_sha256: str, pdf_sha256: str) -> bytes:
    if not valid_sha256(raw_sha256) or not valid_sha256(pdf_sha256):
        raise ValueError("invalid_capture_digest")
    return json.dumps({"schema": 1, "raw_sha256": raw_sha256,
                       "pdf_sha256": pdf_sha256, "kind": "later_pdf_capture"},
                      sort_keys=True, separators=(",", ":")).encode("utf-8")


def expected_pdf_capture(storage_path, root, receipt, raw_sha256):
    """Return expected digest and provenance; never derive it from a stored PDF."""
    if "_ah_pdf_sha256" in receipt or receipt.get("_ah_pdf_fallback_source") == "authenticated_original_pdf_v1":
        expected = receipt.get("_ah_pdf_sha256")
        if not valid_sha256(expected):
            raise ValueError("invalid_pdf_digest")
        return expected, "verified_sha256"
    capture_path = late_pdf_capture_path(storage_path)
    if not capture_path.exists() and not capture_path.is_symlink():
        return None, "present_without_source_digest"
    if capture_path.is_symlink() or capture_path.stat().st_size > 1024:
        raise ValueError("invalid_capture_digest")
    raw = read_bounded(capture_path, root)
    capture = json.loads(raw)
    if (not isinstance(capture, dict) or set(capture) != {"schema", "kind", "raw_sha256", "pdf_sha256"}
            or capture.get("schema") != 1 or capture.get("kind") != "later_pdf_capture"
            or not valid_sha256(raw_sha256) or capture.get("raw_sha256") != raw_sha256
            or not valid_sha256(capture.get("pdf_sha256"))
            or raw != late_pdf_capture_bytes(raw_sha256, capture["pdf_sha256"])):
        raise ValueError("invalid_capture_digest")
    # This later capture record is not anchored in the original database
    # source hash itself. Keep this provenance visibly distinct.
    return capture["pdf_sha256"], "verified_later_capture"


def observe_original_pdf(storage_path, root, receipt, raw_sha256):
    """Return integrity status and bytes usable for a read-only comparison."""
    try:
        expected, provenance = expected_pdf_capture(storage_path, root, receipt, raw_sha256)
    except (ValueError, OSError, TypeError, KeyError):
        return "integrity_conflict", None
    pdf_path = original_pdf_path(storage_path)
    if not pdf_path.exists() and not pdf_path.is_symlink():
        return ("missing_expected_document" if expected else "missing"), None
    try:
        pdf = read_bounded(pdf_path, root)
    except (ValueError, OSError):
        return "unverified", None
    if not pdf.startswith(b"%PDF-") or not pdf.rstrip().endswith(b"%%EOF"):
        return "invalid", None
    if expected and hashlib.sha256(pdf).hexdigest() != expected:
        return "integrity_conflict", None
    return provenance, pdf
