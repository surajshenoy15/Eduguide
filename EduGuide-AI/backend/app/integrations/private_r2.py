
import os
import sys
import re
import json
import uuid
import hashlib
import tempfile

from pathlib import Path
from urllib.parse import urlsplit

import boto3

from botocore.config import Config
from botocore.exceptions import ClientError
from app.core.config import get_settings

SECRET_FILE = Path("/tmp/eduguide-r2-v605.json")

FIELDS = (
    "endpoint",
    "access_key_id",
    "secret_access_key",
    "bucket"
)


def validate_config(cfg):

    assert all(
        isinstance(cfg.get(key), str)
        and cfg[key].strip()
        for key in FIELDS
    )

    parsed = urlsplit(cfg["endpoint"])

    assert parsed.scheme == "https"

    assert re.fullmatch(
        r"[a-f0-9]{32}(?:\.(?:eu|fedramp))?"
        r"\.r2\.cloudflarestorage\.com",
        parsed.hostname or ""
    )

    assert parsed.port in (None, 443)
    assert parsed.path in ("", "/")
    assert not parsed.username
    assert not parsed.password
    assert not parsed.query
    assert not parsed.fragment

    assert re.fullmatch(
        r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]",
        cfg["bucket"]
    )

    return cfg


def configuration():

    settings = get_settings()

    cfg = {
        "endpoint": settings.r2_endpoint,
        "access_key_id": settings.r2_access_key_id,
        "secret_access_key":
            settings.r2_secret_access_key,
        "bucket": settings.r2_bucket
    }

    if any(cfg.values()):
        return validate_config(cfg)

    if (
        settings.real_staging
        and SECRET_FILE.exists()
    ):

        return validate_config(
            json.loads(
                SECRET_FILE.read_text(
                    encoding="utf-8"
                )
            )
        )

    return None


def make_client(cfg):

    return boto3.client(
        "s3",

        endpoint_url=cfg["endpoint"].rstrip("/"),

        aws_access_key_id=cfg["access_key_id"],

        aws_secret_access_key=
            cfg["secret_access_key"],

        region_name="auto",

        config=Config(
            signature_version="s3v4",

            connect_timeout=5,
            read_timeout=15,

            retries={"max_attempts": 1},

            s3={"addressing_style": "path"},

            request_checksum_calculation=
                "when_required",

            response_checksum_validation=
                "when_required"
        )
    )


def client():

    cfg = configuration()

    return make_client(cfg) if cfg else None


def bucket_name():

    cfg = configuration()

    return cfg["bucket"] if cfg else ""


def probe(cfg):

    c = make_client(cfg)

    key = (
        "diagnostics/r2-connectivity/"
        + uuid.uuid4().hex
    )

    raw = os.urandom(64)

    expected = hashlib.sha256(raw).hexdigest()

    uploaded = False

    try:

        c.put_object(
            Bucket=cfg["bucket"],
            Key=key,
            Body=raw,
            ContentType="application/octet-stream",
            CacheControl="private, no-store",
            IfNoneMatch="*",
            Metadata={"sha256": expected}
        )

        uploaded = True

        print("R2_WRITE: PASS", flush=True)

        result = c.get_object(
            Bucket=cfg["bucket"],
            Key=key
        )

        try:

            actual = result["Body"].read(65)

        finally:

            result["Body"].close()

        assert actual == raw

        assert (
            result["Metadata"]["sha256"]
            == expected
        )

        print("R2_READ: PASS", flush=True)

        print(
            "R2_CHECKSUM_VERIFICATION: PASS",
            flush=True
        )

        # Confirm stored objects cannot be
        # silently overwritten by the same key.

        try:

            c.put_object(
                Bucket=cfg["bucket"],
                Key=key,
                Body=b"overwrite-test",
                IfNoneMatch="*"
            )

        except ClientError as exc:

            assert (
                exc.response["ResponseMetadata"]
                ["HTTPStatusCode"] == 412
            )

        else:

            raise RuntimeError(
                "Conditional write was not rejected"
            )

        print("R2_IMMUTABLE_WRITE_TEST: PASS")

    finally:

        try:

            if uploaded:

                c.delete_object(
                    Bucket=cfg["bucket"],
                    Key=key
                )

                print("R2_PROBE_CLEANUP: PASS")

        finally:

            c.close()


def configure():

    settings = get_settings()

    assert settings.real_staging

    parsed = urlsplit(settings.database_url)

    assert parsed.hostname == "eduguide-candidate-db"
    assert parsed.path == "/candidate_admission_test"

    # Read credentials only from standard input.

    cfg = validate_config(json.load(sys.stdin))

    previous = configuration()

    if previous:

        assert previous["bucket"] == cfg["bucket"], (
            "Changing an active bucket requires migration"
        )

        assert (
            previous["endpoint"].rstrip("/")
            == cfg["endpoint"].rstrip("/")
        ), "Changing an active endpoint requires migration"

    # Save nothing unless real storage tests pass.

    probe(cfg)

    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=SECRET_FILE.parent,
        prefix="eduguide-r2-",
        delete=False
    ) as stream:

        os.chmod(stream.name, 0o600)

        json.dump(cfg, stream)

        temporary = stream.name

    os.replace(temporary, SECRET_FILE)

    print("PRIVATE_R2_CONFIGURATION: ACTIVE")
    print("CREDENTIALS_PRINTED: NO")


if __name__ == "__main__":

    try:

        configure()

    except Exception as exc:

        # Do not print request headers, credential
        # values or full signed request URLs.

        print(
            "R2_CONFIGURATION_FAILED:",
            type(exc).__name__,
            file=sys.stderr
        )

        if isinstance(exc, ClientError):

            print(
                "R2_ERROR_CODE:",
                exc.response.get("Error", {}).get("Code"),
                file=sys.stderr
            )

        sys.exit(1)
