import ast
import sys
import json
import hashlib
import difflib
import shutil
from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
INSTALLER = Path(sys.argv[3])

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def normalized(raw):
    return raw.decode("utf-8-sig").replace("\r\n", "\n")

tree = ast.parse(
    INSTALLER.read_text(encoding="utf-8-sig")
)

# Recover the intended source modifications without
# executing the earlier non-resumable installer.

operations = []

for node in tree.body:

    if not isinstance(node, ast.Expr):
        continue

    call = node.value

    if not isinstance(call, ast.Call):
        continue

    if not isinstance(call.func, ast.Name):
        continue

    if call.func.id not in {"create", "append", "replace"}:
        continue

    args = []

    for arg in call.args:

        if isinstance(arg, ast.Name) and arg.id == "engine":

            args.append(
                "backend/app/features/predictions/scoped_engine.py"
            )

        else:
            args.append(ast.literal_eval(arg))

    operations.append((call.func.id, args))

assert len(operations) == 5, operations

changes = {}
originals = {}
statuses = {}
conflicts = []

def conflict(name, current, expected):

    statuses[name] = "CONFLICT"

    diff = "".join(difflib.unified_diff(
        current.splitlines(keepends=True),
        expected.splitlines(keepends=True),
        fromfile="existing/" + name,
        tofile="expected/" + name
    ))

    conflicts.append({
        "file": name,
        "diff": diff
    })

    print("SOURCE_CONFLICT:", name)
    print("\n".join(diff.splitlines()[:100]))

for operation, args in operations:

    name = args[0]
    path = ROOT / name

    assert path.resolve().is_relative_to(ROOT.resolve())

    raw = path.read_bytes() if path.exists() else None

    originals[name] = raw

    current = normalized(raw) if raw is not None else ""

    if operation == "create":

        expected = args[1]

        if raw is None:

            changes[name] = expected
            statuses[name] = "CREATE"

        else:

            try:
                same = (
                    ast.dump(ast.parse(current))
                    == ast.dump(ast.parse(expected))
                )
            except SyntaxError:
                same = False

            if same:
                statuses[name] = "REUSE_EXISTING"
            else:
                conflict(name, current, expected)

    elif operation == "append":

        addition = args[1].strip()

        assert raw is not None, name

        if addition in current:

            statuses[name] = "REUSE_EXISTING"

        else:

            if name.endswith("models.py"):

                markers = [
                    "class CandidateAdmissionSource(",
                    "class CandidateAdmissionRecord("
                ]

            else:

                markers = [
                    "EDUGUIDE_CANDIDATE_ADMISSION_PREVIEW_V1",
                    "candidate_preview_router"
                ]

            if any(marker in current for marker in markers):

                conflict(name, current, current + args[1])

            else:

                changes[name] = current.rstrip() + "\n\n" + addition + "\n"

                statuses[name] = "APPEND"

    elif operation == "replace":

        old, new = args[1:]

        assert raw is not None, name

        if current.count(new) == 1:

            statuses[name] = "REUSE_EXISTING"

        elif current.count(old) == 1:

            changes[name] = current.replace(old, new)

            statuses[name] = "UPDATE"

        else:

            conflict(name, current, new)

    print("SOURCE_STATUS:", name, "|", statuses[name])

# Ensure the migration revision is not duplicated elsewhere.

versions = ROOT / "backend/alembic/versions"

revision_paths = []

for path in versions.glob("*.py"):

    parsed = ast.parse(
        path.read_text(encoding="utf-8-sig")
    )

    for node in parsed.body:

        if isinstance(node, ast.Assign):

            if any(
                isinstance(target, ast.Name)
                and target.id == "revision"
                for target in node.targets
            ):

                if (
                    isinstance(node.value, ast.Constant)
                    and node.value.value == "0009_candidate_admission"
                ):
                    revision_paths.append(
                        path.relative_to(ROOT).as_posix()
                    )

expected_revision = (
    "backend/alembic/versions/0009_candidate_admission.py"
)

if any(path != expected_revision for path in revision_paths):

    conflicts.append({
        "duplicate_revision_paths": revision_paths
    })

(OUT / "source-inspection.json").write_text(
    json.dumps({
        "statuses": statuses,
        "conflicts": conflicts,
        "installer_sha256": sha(INSTALLER.read_bytes())
    }, indent=2),
    encoding="utf-8"
)

if conflicts:

    print("SOURCE_CONFLICTS:", len(conflicts))
    print("SOURCE_FILES_MODIFIED: 0")
    print("RECOVERY_STATUS: CONFLICT_REVIEW_REQUIRED")

    raise SystemExit(2)

for name, content in changes.items():

    compile(content, name, "exec")

    raw = originals[name]

    if raw is not None:

        backup = OUT / "backups" / name

        backup.parent.mkdir(
            parents=True, exist_ok=True
        )

        shutil.copy2(ROOT / name, backup)

written = []

try:

    for name, content in changes.items():

        path = ROOT / name
        raw = originals[name]

        if raw is None:
            assert not path.exists()
        else:
            assert path.read_bytes() == raw

        written.append(name)

        path.write_text(
            content, encoding="utf-8"
        )

except Exception:

    for name in written:

        path = ROOT / name
        raw = originals[name]

        if raw is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(raw)

    raise

manifest = {}

for name, status in statuses.items():

    raw = originals[name]

    manifest[name] = {
        "status": status,
        "before": sha(raw) if raw is not None else None,
        "after": sha((ROOT / name).read_bytes())
    }

(OUT / "source-change-manifest.json").write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

print("EXISTING_FILES_REUSED:", sum(
    status == "REUSE_EXISTING"
    for status in statuses.values()
))

print("SOURCE_FILES_MODIFIED:", len(changes))
print("SOURCE_CONFLICTS: 0")
print("RESUMABLE_SOURCE_INSTALLATION: PASS")
print("LIVE_DATABASE_MIGRATION: NO")
