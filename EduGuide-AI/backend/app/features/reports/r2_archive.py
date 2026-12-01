
import json
import hashlib
import logging
import inspect

from pathlib import Path
from io import BytesIO

from botocore.exceptions import ClientError

from app.integrations.private_r2 import (
    configuration,
    make_client
)

logger = logging.getLogger(__name__)

MAX_BYTES = 32 * 1024 * 1024


def digest(raw):

    return hashlib.sha256(raw).hexdigest()


def load_pdf(c, bucket, key):

    result = c.get_object(
        Bucket=bucket,
        Key=key
    )

    try:

        raw = result["Body"].read(MAX_BYTES + 1)

    finally:

        result["Body"].close()

    if (
        len(raw) > MAX_BYTES
        or not raw.startswith(b"%PDF-")
        or result["Metadata"].get("sha256")
            != digest(raw)
    ):

        raise ValueError(
            "Stored PDF integrity check failed"
        )

    return BytesIO(raw)


def archive_report(prediction, render, renderer):

    # Existing route must authenticate ownership
    # and paid status before calling this function.

    if prediction.status != "paid":

        raise ValueError("Paid report required")

    generated = None
    c = None

    try:

        cfg = configuration()

        if not cfg:
            return render()

        renderer_file = inspect.getsourcefile(renderer)

        revision = digest(
            Path(renderer_file).read_bytes()
        )

        snapshot = {

            "prediction_id": prediction.id,
            "owner_id": prediction.user_id,

            "exam": prediction.exam,
            "rank": str(prediction.rank),
            "category": prediction.category,

            "location": getattr(
                prediction, "location", None
            ),

            "interests": getattr(
                prediction, "interests", None
            ),

            "result": prediction.result,

            "renderer_revision": revision
        }

        fingerprint = digest(
            json.dumps(
                snapshot,
                sort_keys=True,
                ensure_ascii=False,
                default=str
            ).encode("utf-8")
        )

        # No email, phone number, rank or other
        # student information appears in the key.

        identity = digest(
            str(prediction.id).encode()
        )

        key = (
            f"reports/v1/{identity}/"
            f"{fingerprint}.pdf"
        )

        c = make_client(cfg)

        bucket = cfg["bucket"]

        try:

            return load_pdf(c, bucket, key)

        except ClientError as exc:

            if exc.response.get(
                "Error", {}
            ).get("Code") not in (
                "NoSuchKey", "404", "NotFound"
            ):

                raise

        generated = render()

        if isinstance(generated, bytes):

            raw = generated

        else:

            generated.seek(0)
            raw = generated.read(MAX_BYTES + 1)
            generated.seek(0)

        assert raw.startswith(b"%PDF-")
        assert len(raw) <= MAX_BYTES

        try:

            c.put_object(
                Bucket=bucket,
                Key=key,
                Body=raw,
                ContentType="application/pdf",
                CacheControl="private, no-store",

                IfNoneMatch="*",

                Metadata={
                    "sha256": digest(raw),
                    "snapshot": fingerprint
                }
            )

        except ClientError as exc:

            if exc.response.get(
                "ResponseMetadata", {}
            ).get("HTTPStatusCode") != 412:

                raise

        return load_pdf(c, bucket, key)

    except Exception as exc:

        # Preserve access to paid reports when
        # optional cloud archival is unavailable.

        logger.warning(
            "Report cloud archive unavailable: %s",
            type(exc).__name__
        )

        if generated is None:
            return render()

        if isinstance(generated, bytes):
            return BytesIO(generated)

        generated.seek(0)

        return generated

    finally:

        if c is not None:
            c.close()
