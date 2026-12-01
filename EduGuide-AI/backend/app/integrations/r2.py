from pathlib import Path
import boto3
from botocore.config import Config
from app.core.config import get_settings

settings = get_settings()

# V605_PRIVATE_R2
from app.integrations.private_r2 import (
    client as private_client,
    bucket_name
)

def client():
    return private_client()


def store(data: bytes, key: str, content_type: str='application/octet-stream'):
    c = client()
    if c:
        # V606_DOCUMENT_INTEGRITY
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

            c.close()
    else:
        if not settings.candidate_runtime:
            raise RuntimeError('R2 credentials missing: private storage is required for production')
        p = Path('data/uploads')/key
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(data)
    return key

def signed_download(key: str):
    c=client()
    if not c:
        return None
    return c.generate_presigned_url('get_object',Params={'Bucket':bucket_name(),'Key':key},ExpiresIn=300)
