
"""Verify a staged PDF against a recorded official source."""

import json
import time
import hashlib

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

BASE = Path(__file__).resolve().parent

MAX_BYTES = 32 * 1024 * 1024

ALLOWED = {
    "COMEDK": "www.comedk.org",
    "KCET": "cetonline.karnataka.gov.in"
}

def now():
    return datetime.now(timezone.utc).isoformat()

def find_reference(scope, document_hash):

    catalogue = json.loads(
        (BASE / "official_sources_v604.json").read_text(
            encoding="utf-8"
        )
    )

    matches = [
        row for row in catalogue
        if all(
            row[key] == scope[key]
            for key in ("exam", "year", "round", "quota")
        )
        and row["sha256"] == document_hash
    ]

    if len(matches) != 1:
        return None

    return matches[0]

def verify(scope, document_hash):

    reference = find_reference(scope, document_hash)

    result = {
        "status": "REFERENCE_NOT_AVAILABLE",
        "checked_at": now(),
        "official_url": None,
        "expected_sha256": document_hash,
        "observed_sha256": None,
        "bytes": 0,
        "source_authorized": False,
        "production_approved": False
    }

    if reference is None:
        return result

    url = reference["url"]
    parsed = urlsplit(url)

    if not (
        parsed.scheme == "https"
        and parsed.hostname == ALLOWED.get(scope["exam"])
        and parsed.port in (None, 443)
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
        and parsed.path.lower().endswith(".pdf")
    ):
        result["status"] = "SOURCE_URL_REJECTED"
        return result

    result["official_url"] = url

    started = time.monotonic()
    digest = hashlib.sha256()
    prefix = bytearray()
    count = 0

    try:
        with httpx.Client(
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=False,
            trust_env=False,
            headers={
                "User-Agent": "NammaCollege-Source-Verification/1.0",
                "Accept": "application/pdf",
                "Accept-Encoding": "identity"
            }
        ) as client:

            with client.stream("GET", url) as response:

                result["http_status"] = response.status_code

                if response.status_code != 200:
                    result["status"] = "OFFICIAL_SOURCE_HTTP_ERROR"
                    return result

                for block in response.iter_bytes(
                    chunk_size=65536
                ):

                    count += len(block)

                    if count > MAX_BYTES:
                        result["status"] = "DOCUMENT_TOO_LARGE"
                        return result

                    if time.monotonic() - started > 60:
                        result["status"] = "SOURCE_FETCH_TIMEOUT"
                        return result

                    if len(prefix) < 5:
                        prefix.extend(block[:5-len(prefix)])

                    digest.update(block)

    except httpx.HTTPError:

        result["status"] = "OFFICIAL_SOURCE_FETCH_FAILED"
        return result

    result["bytes"] = count
    result["observed_sha256"] = digest.hexdigest()

    if bytes(prefix) != b"%PDF-":
        result["status"] = "INVALID_OFFICIAL_PDF"
    elif digest.hexdigest() != document_hash:
        result["status"] = "OFFICIAL_DOCUMENT_HASH_MISMATCH"
    else:
        result["status"] = "OFFICIAL_PDF_HASH_MATCH"

    return result
