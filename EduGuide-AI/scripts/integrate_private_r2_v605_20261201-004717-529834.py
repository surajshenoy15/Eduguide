import sys
import ast
import json
import hashlib
import subprocess

from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
api = sys.argv[3]

# ==========================================
# 1. Verify isolated staging environment
# ==========================================

info = json.loads(subprocess.check_output(
    ["docker", "inspect", api],
    encoding="utf-8"
))[0]

env = dict(
    entry.split("=", 1)
    for entry in info["Config"]["Env"]
    if "=" in entry
)

for key, expected in {
    "ENVIRONMENT": "staging",
    "ADMISSION_MODE": "real",
    "CAREER_INTELLIGENCE_MODE": "live",
    "PAYMENT_MODE": "simulation",
    "EMAIL_MODE": "simulation",
    "ALLOW_SYNTHETIC_DATA": "false"
}.items():
    assert env.get(key) == expected, key

db = urlsplit(env["DATABASE_URL"])

assert db.hostname == "eduguide-candidate-db"
assert db.username == "candidate_test"
assert db.path == "/candidate_admission_test"
assert info["State"]["Running"]

print("ISOLATED_RUNTIME: PASS")

changes = {}

# ==========================================
# 2. Private R2 connection service
# ==========================================

module = r'''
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
'''

changes[
    "backend/app/integrations/private_r2.py"
] = module

# ==========================================
# 3. Reuse existing document storage adapter
# ==========================================

name = "backend/app/integrations/r2.py"

source = (root / name).read_text(
    encoding="utf-8-sig"
)

marker = "# V605_PRIVATE_R2"

if marker not in source:

    tree = ast.parse(source)

    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "client"
    ]

    assert len(functions) == 1

    node = functions[0]

    lines = source.splitlines(keepends=True)

    source = (
        "".join(lines[:node.lineno-1])
        + '''# V605_PRIVATE_R2
from app.integrations.private_r2 import (
    client as private_client,
    bucket_name
)

def client():
    return private_client()

'''
        + "".join(lines[node.end_lineno:])
    )

    # Preserve existing store and fallback logic.

    source = source.replace(
        "settings.r2_bucket",
        "bucket_name()"
    )

    assert "def store(" in source
    assert "bucket_name()" in source

changes[name] = source

# ==========================================
# 4. Immutable private student reports
# ==========================================

changes[
    "backend/app/features/reports/r2_archive.py"
] = r'''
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
'''

# ==========================================
# 5. Connect existing paid report endpoint
# ==========================================

name = "backend/app/features/reports/routes.py"

source = (root / name).read_text(
    encoding="utf-8-sig"
)

if "from .r2_archive import archive_report" not in source:

    assert "p.user_id!=user.id" in source
    assert "p.status!='paid'" in source

    assert source.count(
        "render_unified_pdf(p),"
    ) == 1

    source = source.replace(
        "render_unified_pdf(p),",
        """archive_report(
                p,
                lambda: render_unified_pdf(p),
                render_unified_pdf
            ),"""
    )

    assert source.count(
        "StreamingResponse(buf,"
    ) == 1

    source = source.replace(
        "StreamingResponse(buf,",
        """StreamingResponse(
        archive_report(
            p, lambda: buf, pdf_report
        ),"""
    )

    source = (
        "from .r2_archive import archive_report\n"
        + source
    )

changes[name] = source

# ==========================================
# 6. Validate and preserve original files
# ==========================================

manifest = {}

for name, source in changes.items():

    compile(source, name, "exec")

    path = root / name

    before = (
        path.read_bytes()
        if path.exists() else None
    )

    after = source.encode("utf-8")

    if before is not None:

        backup = out / "backups" / name

        backup.parent.mkdir(
            parents=True, exist_ok=True
        )

        backup.write_bytes(before)

    manifest[name] = {

        "before": (
            hashlib.sha256(before).hexdigest()
            if before is not None else None
        ),

        "after": hashlib.sha256(after).hexdigest()
    }

(out / "manifest.json").write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

for name, source in changes.items():

    path = root / name

    path.parent.mkdir(
        parents=True, exist_ok=True
    )

    path.write_text(
        source, encoding="utf-8"
    )

    print("UPDATED:", name)

print("PRIVATE_R2_INTEGRATION_SOURCE: PASS")
print("EXISTING_REPORT_AUTHORIZATION: PRESERVED")
print("ADMISSION_PUBLICATION: NOT_AUTHORIZED")
