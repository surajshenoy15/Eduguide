import sys
import json
import hashlib
import subprocess

from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
api, mode = sys.argv[3:5]

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

manifest = out / "manifest.json"

if mode == "rollback":

    entries = json.loads(manifest.read_text())

    for name, entry in entries.items():

        path = root / name

        assert sha(path.read_bytes()) in (
            entry["before"], entry["after"]
        )

    for name, entry in entries.items():

        (root / name).write_bytes(
            (out / "backups" / name).read_bytes()
        )

    print("SOURCE_ROLLBACK: PASS")
    sys.exit(0)

# ==========================================
# 1. Protect isolated application runtime
# ==========================================

info = json.loads(
    subprocess.check_output(
        ["docker", "inspect", api],
        encoding="utf-8"
    )
)[0]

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
# 2. Immutable admission evidence storage
# ==========================================

name = "backend/app/integrations/r2.py"

source = (root / name).read_text(
    encoding="utf-8-sig"
)

assert "# V605_PRIVATE_R2" in source

if "# V606_DOCUMENT_INTEGRITY" not in source:

    old = (
        "        c.put_object(Bucket=bucket_name(),"
        "Key=key,Body=data,ContentType=content_type)"
    )

    assert source.count(old) == 1

    new = '''        # V606_DOCUMENT_INTEGRITY
        try:

            if key.startswith("imports/cutoff-pdf/"):

                import hashlib

                from botocore.exceptions import ClientError

                expected = hashlib.sha256(data).hexdigest()

                try:

                    c.put_object(
                        Bucket=bucket_name(),
                        Key=key,
                        Body=data,
                        ContentType=content_type,
                        CacheControl="private, no-store",
                        IfNoneMatch="*",
                        Metadata={"sha256": expected}
                    )

                except ClientError as exc:

                    if exc.response.get(
                        "ResponseMetadata", {}
                    ).get("HTTPStatusCode") != 412:
                        raise

                    existing = c.get_object(
                        Bucket=bucket_name(),
                        Key=key
                    )

                    try:
                        actual = existing["Body"].read(
                            len(data) + 1
                        )
                    finally:
                        existing["Body"].close()

                    if actual != data:
                        raise RuntimeError(
                            "Immutable document conflict"
                        )

            else:

                c.put_object(
                    Bucket=bucket_name(),
                    Key=key,
                    Body=data,
                    ContentType=content_type
                )

        finally:

            c.close()'''

    source = source.replace(old, new, 1)

changes[name] = source

# ==========================================
# 3. Archive extracted CSV and validation
# ==========================================

name = "backend/app/features/admissions/pdf_routes.py"

source = (root / name).read_text(
    encoding="utf-8-sig"
)

assert "IDENTITY_RELEASE_AUTHORIZATION_REQUIRED" in source

if "# V606_ARCHIVE_EVIDENCE" not in source:

    anchor = '''        except Exception:

            raise HTTPException(
                503, "Private document storage unavailable"
            )'''

    assert source.count(anchor) == 1

    archive = '''            # V606_ARCHIVE_EVIDENCE

            import csv
            import io

            fields = sorted({
                key for row in rows for key in row
            })

            csv_buffer = io.StringIO(newline="")

            writer = csv.DictWriter(
                csv_buffer,
                fieldnames=fields
            )

            writer.writeheader()
            writer.writerows(rows)

            evidence_keys.append(
                store(
                    csv_buffer.getvalue().encode("utf-8"),
                    prefix + "/extracted-cutoffs.csv",
                    "text/csv"
                )
            )

            evidence_payload = {

                "version": "r2-document-storage-v606",

                "source_sha256": digest,

                "source_id": source_id,

                "import_id": import_id,

                "validation": summary,

                "record_count": len(rows),

                "evidence_keys": list(evidence_keys),

                "production_approved": False
            }

            evidence_keys.append(
                store(
                    json.dumps(
                        evidence_payload,
                        ensure_ascii=False,
                        allow_nan=False
                    ).encode("utf-8"),

                    prefix + "/validation.json",

                    "application/json"
                )
            )

'''

    source = source.replace(
        anchor,
        archive + anchor,
        1
    )

changes[name] = source

# ==========================================
# 4. Backup and install source changes
# ==========================================

records = {}

for name, source in changes.items():

    compile(source, name, "exec")

    path = root / name

    before = path.read_bytes()
    after = source.encode("utf-8")

    backup = out / "backups" / name

    backup.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    backup.write_bytes(before)

    records[name] = {
        "before": sha(before),
        "after": sha(after)
    }

manifest.write_text(
    json.dumps(records, indent=2),
    encoding="utf-8"
)

for name, source in changes.items():

    (root / name).write_bytes(
        source.encode("utf-8")
    )

    print("UPDATED:", name)

print("R2_DOCUMENT_ARCHIVING_SOURCE: PASS")
print("ADMISSION_PUBLICATION: NOT_AUTHORIZED")
