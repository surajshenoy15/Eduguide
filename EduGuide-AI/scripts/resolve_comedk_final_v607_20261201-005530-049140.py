import sys
import json
import hashlib
import subprocess

from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
api, mode = sys.argv[3:5]

path = root / (
    "backend/app/features/admissions/automatic_identity.py"
)

backup = out / "automatic_identity.before.py"
manifest = out / "manifest.json"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

if mode == "rollback":

    expected = json.loads(
        manifest.read_text(encoding="utf-8")
    )

    assert sha(path.read_bytes()) == expected["after"]
    assert sha(backup.read_bytes()) == expected["before"]

    path.write_bytes(backup.read_bytes())

    print("ROLLBACK: PASS")
    sys.exit(0)

# Protect the isolated staging environment.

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

before = path.read_bytes()

source = before.decode("utf-8-sig")

def replace(old, new):

    global source

    assert source.count(old) == 1, old

    source = source.replace(old, new, 1)

if "v607-archived-campus-layout-v1" not in source:

    replace(
        'VALIDATION_REVISION = "v604-same-year-layout-v1"',
        'VALIDATION_REVISION = "v607-archived-campus-layout-v1"'
    )

    replace(
        "    known_source_scope=False\n",
        """    known_source_scope=False,
    known_document_sha256=None
"""
    )

    replace(
        "            known_source_scope=source_scope_match\n",
        """            known_source_scope=source_scope_match,
            known_document_sha256=digest
"""
    )

    anchor = "        layout_names = {"

    rule = '''        # V607: specific archived COMEDK campus label.
        # Never generalize this exception to other documents.

        archived_name = (
            "KLE TECHNOLOGICAL UNIVERSITY, BELAGAVI CAMPUS. "
            "FORMERLY KNOWN AS KLE DR. M.S. SHESHGIRI "
            "COLLEGE OF ENGINEERING AND TECHNOLOGY-UDYAMBAG,"
        )

        if (
            exam == "COMEDK"
            and year == 2026
            and latest_year == year
            and known_source_scope
            and known_document_sha256 ==
                "6032ed1c3f390806ec73c1f6522251f90b3ed8f5440f289d561150f897aad7b7"
            and code == "E065"
            and set(names) == {
                archived_name,
                archived_name + " BELAGAVI"
            }
            and name == archived_name + " BELAGAVI"
            and course in {
                "BM", "CA", "CH", "CS",
                "EC", "EE", "ME"
            }
        ):

            exact = [
                row for row in recent
                if norm(row["college"]) == name
                and norm(row["branch"]) == branch
                and norm(row.get("source_branch_code")) == course
                and set(row["recovered_course_codes"]) == {course}
            ]

            if len(exact) == 1:
                return "EXACT_IDENTITY_CANDIDATE", exact, names

        # Existing archived hyphen-spacing rule follows.

'''

    replace(anchor, rule + anchor)

    compile(source, str(path), "exec")

    after = source.encode("utf-8")

    backup.write_bytes(before)

    manifest.write_text(
        json.dumps({
            "before": sha(before),
            "after": sha(after)
        }, indent=2),
        encoding="utf-8"
    )

    path.write_bytes(after)

    print("ARCHIVED_CAMPUS_RULE_INSTALLED: PASS")

else:

    print("ARCHIVED_CAMPUS_RULE_ALREADY_INSTALLED")

print("CROSS_YEAR_APPROVAL: NOT_GRANTED")
print("HISTORICAL_RANKS_MODIFIED: NO")
