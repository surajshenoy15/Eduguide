import sys
import ast
import re
import json
import hashlib
import subprocess

from pathlib import Path
from urllib.parse import urlsplit

root, out = map(Path, sys.argv[1:3])
mode, api = sys.argv[3:5]

manifest = out / "manifest.json"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

if mode == "rollback":

    records = json.loads(
        manifest.read_text(encoding="utf-8")
    )

    for name, info in records.items():

        path = root / name

        digest = sha(path.read_bytes())

        if digest == info["before"]:
            continue

        assert digest == info["after"], name

        path.write_bytes(
            (out / "backups" / name).read_bytes()
        )

    print("ROLLBACK: PASS")
    sys.exit(0)

# Verify existing isolated application.

info = json.loads(
    subprocess.check_output(
        ["docker", "inspect", api],
        text=True,
        encoding="utf-8"
    )
)[0]

env = dict(
    row.split("=", 1)
    for row in info["Config"]["Env"]
    if "=" in row
)

for key, expected in {
    "ENVIRONMENT": "staging",
    "ADMISSION_MODE": "real",
    "PAYMENT_MODE": "simulation",
    "EMAIL_MODE": "simulation",
    "ALLOW_SYNTHETIC_DATA": "false"
}.items():
    assert env.get(key) == expected, key

db = urlsplit(env["DATABASE_URL"])

assert db.hostname == "eduguide-candidate-db"
assert db.path == "/candidate_admission_test"

assert info["State"]["Running"]

print("ISOLATED_RUNTIME: PASS")

changes = {}

def read(name):

    return (root / name).read_text(
        encoding="utf-8-sig"
    ).replace("\r\n", "\n")

def save(name, source):

    if source != read(name):
        changes[name] = source

def replace(source, old, new):

    assert source.count(old) == 1, (
        "Unexpected source anchor", old
    )

    return source.replace(old, new)


# 1. Remove student mentor routes and imports.

name = "frontend/src/main.jsx"
source = read(name)

source = re.sub(
    r"(?m)^import (Mentors|MentorDashboard)"
    r"\s+from\s+[^\n]+\n",
    "",
    source
)

for route in (
    '<Route path="/mentors" element={<Mentors/>}/>',
    '<Route path="/mentor/dashboard" element={<MentorDashboard/>}/>'
):
    source = source.replace(route, "")

assert not re.search(
    r"MentorDashboard|<Mentors\b",
    source
)

save(name, source)


# 2. Remove navigation and footer links.

name = "frontend/src/components/UI.jsx"
source = read(name)

source = re.sub(
    r'<(NavLink|Link)\s+to="/mentors"'
    r'(?: onClick=\{\(\)=>setOpen\(false\)\})?'
    r'>Mentors</\1>',
    "",
    source
)

assert '"/mentors"' not in source

save(name, source)


# 3. Remove admin mentor management.

name = "frontend/src/pages/Admin.jsx"
source = read(name)

source = re.sub(
    r"(?m)^import AdminMentors from [^\n]+\n",
    "",
    source
)

source = source.replace(
    "['mentors','Mentors',Users],",
    ""
)

source = source.replace(
    "['audit','mentors']",
    "['audit']"
)

source = source.replace(
    "{active==='mentors'&&<AdminMentors/>}",
    ""
)

assert not re.search(
    r"\bmentor[s]?\b|AdminMentors",
    source,
    re.I
)

save(name, source)


# 4. Remove backend route registrations.

name = "backend/app/main.py"
source = read(name)

source = re.sub(
    r"(?m)^from app\.features\.mentors\.routes"
    r"\s+import\s+\([\s\S]*?\)\s*\n",
    "\n",
    source
)

for identifier in (
    "mentors_router",
    "mentor_requests_router",
    "admin_mentors_router",
    "admin_mentor_requests_router"
):

    source = re.sub(
        r",\s*" + identifier + r"\b",
        "",
        source
    )

assert not re.search(
    r"mentor.*router|features\.mentors",
    source
)

save(name, source)


# 5. Update the public how-to-use guide.

name = "backend/app/features/guide/routes.py"
source = read(name)

source = "\n".join(
    line
    for line in source.split("\n")
    if "Explore verified mentors" not in line
)

source = source.replace(
    "Choose interests, preferred city and approximate budget. "
    "Where fees are not verified, budget is not used as a hard filter.",
    "Select your preferred engineering branch and counselling round."
)

assert "Explore verified mentors" not in source

save(name, source)


# 6. Disable scheduled mentor notifications.

name = "backend/app/workers/celery_app.py"
source = read(name)

source = re.sub(
    r",\s*['\"]mentor-outbox-two-minutes['\"]"
    r"\s*:\s*\{[^{}]*\}",
    "",
    source
)

assert "flush_mentor_notifications" not in source

save(name, source)


# 7. Make previously queued mentor tasks harmless.

name = "backend/app/workers/tasks.py"
source = read(name)

tree = ast.parse(source)

functions = [
    node for node in tree.body
    if isinstance(node, ast.FunctionDef)
    and node.name == "flush_mentor_notifications"
]

assert len(functions) == 1

node = functions[0]

lines = source.splitlines(keepends=True)

lines[node.body[0].lineno - 1:node.end_lineno] = [
    '    """Retired feature: do not send mentor notifications."""\n',
    '    return {"status": "FEATURE_RETIRED", "sent": 0}\n'
]

source = "".join(lines)

save(name, source)


# 8. Validate before installing any changes.

records = {}

for name, source in changes.items():

    if name.endswith(".py"):
        compile(source, name, "exec")

    path = root / name

    before = path.read_bytes()
    after = source.encode("utf-8")

    backup = out / "backups" / name

    backup.parent.mkdir(
        parents=True, exist_ok=True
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

print("MENTOR_FEATURE_RETIRED: SOURCE_PASS")
print("HISTORICAL_DATABASE_RECORDS: PRESERVED")
print("DATABASE_MIGRATION_REQUIRED: NO")
