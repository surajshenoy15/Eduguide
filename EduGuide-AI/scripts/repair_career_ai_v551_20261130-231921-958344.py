import sys
import json
import subprocess

from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
api, worker = sys.argv[3:5]

def inspect(name):
    return json.loads(subprocess.check_output(
        ["docker", "inspect", name],
        encoding="utf-8"
    ))[0]

def environment(info):
    return dict(
        value.split("=", 1)
        for value in info["Config"]["Env"]
        if "=" in value
    )

a, w = inspect(api), inspect(worker)
env = environment(a)

assert a["State"]["Running"]
assert w["State"]["Running"]

for key, expected in {
    "ENVIRONMENT": "staging",
    "AI_MODE": "local",
    "ADMISSION_MODE": "real",
    "CAREER_INTELLIGENCE_MODE": "live",
    "PAYMENT_MODE": "simulation",
    "EMAIL_MODE": "simulation",
    "ALLOW_SYNTHETIC_DATA": "false"
}.items():
    assert env.get(key) == expected, key

db = urlsplit(env["DATABASE_URL"])

assert db.hostname == "eduguide-candidate-db"
assert db.path == "/candidate_admission_test"

assert environment(w)["REDIS_URL"] == env["REDIS_URL"]

assert w["Config"]["Labels"].get(
    "com.eduguide.role"
) == "career-refresh-v51"

print("ISOLATED_RUNTIME: PASS", flush=True)

# ==========================================
# 1. Prepare targeted source improvement
# ==========================================

path = (
    root
    / "backend/app/features/career/career_roadmap.py"
)

original = path.read_bytes()

source = original.decode("utf-8-sig")

def replace(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)

candidate = replace(
    source,
    '                "format": "json",',
    '''                "format": {
                    "type": "object",
                    "properties": {
                        "order": {
                            "type": "array",
                            "items": {
                                "type": "integer",
                                "minimum": 0,
                                "maximum": len(skills)-1
                            },
                            "minItems": len(skills),
                            "maxItems": len(skills)
                        }
                    },
                    "required": ["order"],
                    "additionalProperties": False
                },'''
)

candidate = replace(
    candidate,
    '"num_predict": 100',
    '"num_predict": 256'
)

candidate = replace(
    candidate,
    '"num_ctx": 2048',
    '"num_ctx": 4096'
)

candidate = replace(
    candidate,
    '    result = json.loads(output)',
    '''    try:
        result = json.loads(output)
    except json.JSONDecodeError as exc:
        raise ValueError(
            "Local model returned invalid JSON; "
            "content length=" + str(len(output))
        ) from exc'''
)

compile(candidate, str(path), "exec")

(out / "candidate-source.py").write_text(
    candidate, encoding="utf-8"
)

print("STRUCTURED_OUTPUT_PATCH: READY", flush=True)

# ==========================================
# 2. Test candidate inside existing worker
# ==========================================

probe = r'''
import json
import time
import httpx

from urllib.parse import urlsplit

from app.core.config import get_settings
from app.features.career.pipeline import redis_client

settings = get_settings()

assert settings.real_staging

endpoint = settings.ollama_url.rstrip("/")
parsed = urlsplit(endpoint)

assert parsed.scheme in ("http", "https")
assert parsed.hostname
assert not parsed.username
assert not parsed.password
assert not parsed.query
assert not parsed.fragment

assert settings.qwen_model

print("CONFIGURED_MODEL:", settings.qwen_model)
print("OLLAMA_HOST:", parsed.hostname)

with httpx.Client(
    timeout=10,
    trust_env=False,
    follow_redirects=False
) as client:

    response = client.get(endpoint + "/api/version")
    response.raise_for_status()

    print(
        "OLLAMA_VERSION:",
        response.json().get("version")
    )

    response = client.get(endpoint + "/api/tags")
    response.raise_for_status()

    models = {
        row.get("name") or row.get("model")
        for row in response.json()["models"]
    }

assert settings.qwen_model in models, (
    "Configured model is not installed"
)

print("OLLAMA_CONNECTION: PASS")

scope = {
    "__name__": "app.features.career._roadmap_candidate",
    "__package__": "app.features.career"
}

exec(
    compile(candidate_source, "career_roadmap_candidate.py", "exec"),
    scope
)

client = redis_client()

lock = client.lock(
    scope["KEY"] + "inference-lock",
    timeout=600
)

acquired = False

try:

    acquired = lock.acquire(blocking=False)

    if not acquired:
        raise RuntimeError(
            "Another career inference is running"
        )

    pending = []

    for domain in scope["DOMAINS"]:

        market = scope["market_summary"](domain)
        skills = scope["candidates"](market)

        if len(skills) >= 2:

            pending.append((
                market["skill_sample_size"],
                domain,
                skills
            ))

    assert pending, "No eligible real skill evidence"

    pending.sort(key=lambda row: (-row[0], row[1]))

    sample_size, domain, skills = pending[0]

    print("TEST_DOMAIN:", domain)
    print("ACTUAL_SAMPLE_SIZE:", sample_size)
    print("EVIDENCE_SKILLS:", [
        row["name"] for row in skills
    ])

    started = time.perf_counter()

    try:

        order = scope["local_order"](domain, skills)

    except ValueError as exc:

        print(
            "AI_VALIDATION_ERROR:",
            str(exc)[:250]
        )

        raise

    except httpx.HTTPStatusError as exc:

        print(
            "OLLAMA_HTTP_STATUS:",
            exc.response.status_code
        )

        raise

    elapsed = time.perf_counter() - started

    assert scope["valid_order"](order, len(skills))

    signature = scope["fingerprint"](domain, skills)

    result = {
        "signature": signature,
        "order": order,
        "model": settings.qwen_model,
        "generated_at": scope["iso"]()
    }

    # Cache only the actual validated model output.

    client.setex(
        scope["KEY"] + signature,
        scope["AI_TTL"],
        json.dumps(result)
    )

    client.delete(
        scope["KEY"] + "retry:" + signature
    )

    print("ACTUAL_AI_ORDER:", order)
    print("INFERENCE_SECONDS:", round(elapsed, 3))

    verified = scope["roadmap"](domain)

    assert verified["roadmap_mode"] == "LOCAL_AI_VALIDATED"

    assert [
        step["skill"]
        for step in verified["learning_steps"]
    ] == [
        skills[index]["name"]
        for index in order
    ]

    assert verified["free_access"] is True
    assert verified["payment_required"] is False

    print("LOCAL_QWEN_INFERENCE: PASS")
    print("ACTUAL_ROADMAP_VALIDATION: PASS")

finally:

    if acquired:
        lock.release()

    client.close()
'''

test_source = "candidate_source = " + repr(candidate) + "\n" + probe

result = subprocess.run(
    ["docker", "exec", "-i", worker, "python", "-u", "-"],
    input=test_source,
    encoding="utf-8",
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT
)

(out / "ai-probe.txt").write_text(
    result.stdout,
    encoding="utf-8"
)

print(result.stdout, flush=True)

if result.returncode != 0:

    print("SOURCE_MODIFIED: NO")

    raise SystemExit(
        "AI probe failed. Existing fallback remains active."
    )

# ==========================================
# 3. Install only validated improvement
# ==========================================

assert path.read_bytes() == original, (
    "Career roadmap source changed during validation"
)

(out / "career_roadmap.before.py").write_bytes(original)

path.write_bytes(candidate.encode("utf-8"))

try:

    subprocess.run(
        ["docker", "restart", worker],
        check=True
    )

except Exception:

    path.write_bytes(original)

    subprocess.run(
        ["docker", "restart", worker],
        check=False
    )

    raise

print("QWEN_STRUCTURED_OUTPUT_INSTALLED: PASS")
print("CAREER_AI_V551: PASS")
print("ADMISSION_DATA_MODIFIED: NO")
print("DATABASE_MIGRATION: NO")
