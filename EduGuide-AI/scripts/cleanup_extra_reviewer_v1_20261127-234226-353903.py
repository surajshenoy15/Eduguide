import sys
import json
import shutil
import hashlib
from pathlib import Path

root = Path(sys.argv[1])
previous = Path(sys.argv[2])
out = Path(sys.argv[3])

manifest = json.loads(
    (previous / "source-change-manifest.json").read_text(
        encoding="utf-8-sig"
    )
)

restore = {
    "frontend/src/main.jsx",
    "frontend/src/pages/Admin.jsx"
}

remove = {
    "frontend/src/pages/AdminCandidateReview.jsx",
    "backend/app/review_workspace.py"
}

assert set(manifest) == restore | remove

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

operations = []
originals = {}

# Validate everything before modifying any files.

for name in sorted(restore | remove):

    path = root / name
    entry = manifest[name]

    current = path.read_bytes() if path.exists() else None
    originals[name] = current

    if name in restore:

        backup = previous / "backups" / name
        original = backup.read_bytes()

        assert sha(original) == entry["before"], (
            "Invalid backup", name
        )

        if current == original:
            print("ALREADY_RESTORED:", name)
            continue

        assert current is not None
        assert sha(current) == entry["after"], (
            "Source changed after installation; stopped safely",
            name
        )

        operations.append((name, original))

    else:

        assert entry["before"] is None

        if current is None:
            print("ALREADY_REMOVED:", name)
            continue

        assert sha(current) == entry["after"], (
            "Unexpected file modifications; stopped safely",
            name
        )

        operations.append((name, None))

# Preserve the current files before restoring anything.

for name, replacement in operations:

    backup = out / "rollback-backups" / name
    backup.parent.mkdir(parents=True, exist_ok=True)

    shutil.copy2(root / name, backup)

written = []

try:

    for name, replacement in operations:

        path = root / name

        assert path.read_bytes() == originals[name]

        written.append(name)

        if replacement is None:

            path.unlink()
            print("REMOVED:", name)

        else:

            path.write_bytes(replacement)
            print("RESTORED:", name)

except Exception:

    for name in written:
        (root / name).write_bytes(originals[name])

    raise

result = {
    "restored_files": sorted(restore),
    "removed_standalone_files": sorted(remove),
    "historical_data_modified": False,
    "database_modified": False,
    "prediction_engine_modified": False,
    "career_intelligence_modified": False,
    "production_safeguards_removed": False
}

(out / "cleanup-manifest.json").write_text(
    json.dumps(result, indent=2),
    encoding="utf-8"
)

print("EXTRA_REVIEWER_SOURCE_CLEANUP: PASS")
print("HISTORICAL_DATA_PRESERVED: YES")
print("ADMISSION_ENGINE_PRESERVED: YES")
print("CAREER_INTELLIGENCE_PRESERVED: YES")
print("DATABASE_CHANGES: NONE")
