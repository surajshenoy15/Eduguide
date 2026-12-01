import sys
import json
import gzip
import hashlib
import subprocess
import unicodedata

from pathlib import Path
from urllib.parse import urlsplit

root = Path(sys.argv[1])
out = Path(sys.argv[2])
mode = sys.argv[3]
api = sys.argv[4]

manifest_path = out / "source-change-manifest.json"
backups = out / "backups"

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def normalize(value):
    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )

if mode == "rollback":

    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )

    for name, item in manifest.items():

        path = root / name

        actual = (
            sha(path.read_bytes())
            if path.exists() else None
        )

        if actual == item["before"]:
            continue

        assert actual == item["after"], name

        if item["before"] is None:
            path.unlink()
        else:
            path.write_bytes(
                (backups / name).read_bytes()
            )

    print("BRANCH_NORMALIZATION_ROLLBACK: PASS")
    sys.exit(0)

# ==========================================
# 1. Existing staging environment safeguards
# ==========================================

info = json.loads(
    subprocess.check_output(
        ["docker", "inspect", api],
        text=True,
        encoding="utf-8"
    )
)[0]

env = dict(
    entry.split("=", 1)
    for entry in info["Config"]["Env"]
    if "=" in entry
)

for key, value in {
    "ENVIRONMENT": "staging",
    "ADMISSION_MODE": "real",
    "PAYMENT_MODE": "simulation",
    "EMAIL_MODE": "simulation",
    "ALLOW_SYNTHETIC_DATA": "false",
    "CASHFREE_CLIENT_ID": "",
    "CASHFREE_CLIENT_SECRET": "",
    "BREVO_API_KEY": ""
}.items():
    assert env.get(key) == value, key

db = urlsplit(env["DATABASE_URL"])

assert db.hostname == "eduguide-candidate-db"
assert db.username == "candidate_test"
assert db.path == "/candidate_admission_test"

bindings = info["HostConfig"]["PortBindings"]["8000/tcp"]

assert len(bindings) == 1
assert bindings[0]["HostIp"] == "127.0.0.1"

print("STAGING_SAFETY: PASS")

# ==========================================
# 2. Load the verified programme registry
# ==========================================

registry = (
    root / "data/verification"
    / "production-identity-v1-20261127-211043-356694"
    / "programme-registry.json.gz"
)

with gzip.open(registry, "rt", encoding="utf-8") as stream:
    source_registry = json.load(stream)

names = sorted({
    item["identity"]["branch"]
    for item in source_registry["programmes"]
})

assert len(names) == 494

# The curated alias table below references this exact
# sorted inventory, not arbitrary database row numbers.

inventory_hash = sha(
    json.dumps(
        names,
        ensure_ascii=False,
        separators=(",", ":")
    ).encode("utf-8")
)

assert inventory_hash == (
    "b191bc78e2b37f315ad106f0a65c4dc343"
    "c29a1863cabaaf83276210a157ec4a"
), "Programme registry differs from reviewed inventory"

print("RAW_BRANCH_INVENTORY:", len(names))

# ==========================================
# 3. Curated canonical branch groups
# ==========================================

groups = r"""
Aerospace Engineering|0,10,14,37
Aeronautical Engineering|1,11-13,38-39
Agricultural Engineering|2,15-17,40,188
Architecture|18
Artificial Intelligence|3,20,23
Artificial Intelligence and Data Science|4,19,21,41
Artificial Intelligence and Machine Learning|5,22,42
Automation and Robotics Engineering|6-7,24-25
Automobile Engineering|8,26-27
Automotive Engineering|9,28-29
Bachelor of Planning|30,140,214
Computer Science and Engineering (Honours)|31
Computer Science and Engineering (Honours - AI and ML)|32-33
Computer Science and Engineering (Honours - Data Science)|34-36
Biotechnology|43,191,193,218,220,222,225
Civil Engineering|44,231,280,283
Civil Engineering and Town Planning|45
Computer Science and Engineering (Artificial Intelligence)|46,150-151,239,247,266,302
Computer Engineering|47,242,293
Computer Science|48,243,295
Computer Science and Engineering (AI and Future Technologies)|49-50,312
Computer Science and Engineering (AI and ML)|51,114-115,238,248-249,255,264,301,320
Computer Science and Engineering (Cloud Computing)|52,56,181-182,313
Computer Science and Engineering (Cybersecurity)|53,63-65,256,269,304
Computer Science and Engineering (Data Science)|54,66-68,260-262,286,298,305
Computer Science and Engineering|55,254,299,324
Computer Science and Engineering (AI and Data Science)|57-59,257-259,300
Computer Science and Engineering (Blockchain)|60-62,268,303
Computer Science and Engineering (DevOps)|69-70,183,287
Computer Science and Engineering (IoT and Blockchain)|71,74,272
Computer Science and Engineering (IoT)|72-73,75,179-180,251,253,270,307,309
Computer Science and Information Technology|76,316
Computer Science and Technology|77,244,317,321
Computer Science and Technology (Big Data)|78-79,318
Computer Science and Technology (DevOps)|80-82,319
Electrical and Electronics Engineering|83,337,368,370
Electronics and Communication Engineering|84-85,346,349,373-377,379-380,382
Electronics and Computer Engineering|86,340,351,385,415
Energy Engineering|87,417
Information Science and Technology|88,436,439
Information Science and Engineering|89,426-427,435,437-438
Information Technology|90,440
Mathematics and Computing|91,455-456
Mechanical Engineering|92,169,449,459,463
Mechatronics Engineering|93,451,457-458,465-467
Petroleum Engineering|94,474
Robotics Engineering|95,97,480-481
Robotics and Automation|96,479,483,485
Computer Science (Information Security)|113
Robotics and Artificial Intelligence|138,478,482,484
Computer Science and Engineering (Honours - Cybersecurity)|141
Electronics and Communication Engineering (Honours)|142
Artificial Intelligence and Robotics|143
Civil Construction and Sustainability Engineering|144-145,281
Computer Science and Design|146,196,246,294,297
Computer Engineering (Software Product Development)|147-149
Computer Science and Artificial Intelligence|152,156
Computer Science and Engineering (Robotics)|153,174
Computer Science and Engineering (Data Analytics)|154,159
Computer Science and Engineering (Networks)|157,310
Computer Science and Business Systems|158,178,195,245,288,296
Computer Science and Medical Engineering|160
Electronics and Communication Engineering (VLSI and Embedded Systems)|161
Electrical Engineering and Computer Science|162-163,371
Electronics Engineering|164,408
Electronics Engineering (VLSI and Embedded Systems)|165,410
Embedded Systems and VLSI|166-167
Information Technology (Data Analytics)|168,203,421,443
Mechanical and Aerospace Engineering|170,460-461
Pharmaceutical Engineering|171,206-208
Mechanical and Smart Manufacturing|172,204-205,447-448,464
Information Technology (Augmented and Virtual Reality)|173,202,420,442
Biotechnology and Bioengineering|175-177
Computer Science and Engineering (Full Stack Development)|184,314
Electrical and Electronics Engineering (Electric Vehicle Technology)|185-186
VLSI|187,493
Bachelor of Design (Interior Design)|189-190
Biomedical Engineering|192,216-217,219,221,224
Biomedical and Robotic Engineering|194,223
Design Engineering|197,332
Electronics Engineering (VLSI Design and Technology)|198-201,359-362,409
Bachelor of Design|209
Bachelor of Design (Communication and Design)|210-211
Bachelor of Design (Fashion Design)|212
Bachelor of Design (Industrial Design)|213
Bachelor of Urban and Regional Planning|215
Ceramics and Cement Engineering|226
Chemical Engineering|227,278-279
Civil and Infrastructure Engineering|229
Civil Engineering with Computer Applications|230,233,284
Civil Engineering (Kannada Medium)|232,282
Civil Environmental Engineering|234-235,285
Communication Design|236-237
Computer and Communication Engineering|240-241,289-292,322
Computer Science and Engineering (IoT, Cybersecurity and Blockchain)|250,252,306,308
Construction Technology and Management|263,325
Computer Science and Systems Engineering|265
Computer Science and Engineering (Big Data)|267
Computer Science and Information Technology (Cybersecurity)|271
Computer Science and Engineering (IoT and Cybersecurity)|273
Computer Science and Robotics Engineering (AI and ML)|274
Cybersecurity|276,326
Ceramics|277
Computer Science and Engineering (SC)|311
Computer Science and Engineering (Software Product Engineering)|315
Computer and Information|323
Data Science|327,330-331
Design|328
Electronics and Communication Engineering (Industry Integrated)|334,338-339,378,381
Electronics and Communication Engineering (VLSI Design and Technology)|335,347,350,384,411-414
Electrical and Computer Engineering|336,369,372
Electronics and Computer Science|341,386
Electronics and Instrumentation Engineering|342-344,352-354,366,387-389,391-396
Electronics and Communication (Advanced Communication Technology)|345,348
Electronics and Telecommunication Engineering|355-358,367,398-407,490
Engineering Design|363
Environmental Engineering|364-365,418
Electronics and Communication Engineering (SC)|383
Electronics and Instrumentation Engineering (Instrumentation Technology)|390,397,416
Fashion Design|419
Industrial and Production Engineering|422,430-431
Industrial Design|423
Industrial Engineering and Management|424,429,432
Industrial IoT|425,433-434
Information Technology and Engineering|428,441
Integrated Masters in Planning|444
Lifestyle and Accessory Design|445
Marine Engineering|446,454
Mechanical Engineering (Kannada Medium)|450,462
Medical Electronics Engineering|452,468-469
Mining Engineering|453,470
Planning|471,475
Polymer Science and Technology|472,476
Production Engineering|473
Quantum Computing|477
Silk Technology|486-487
Smart Agritech|488
Textile Technology|489,491-492
"""

aliases = {}
labels = {}
reviewed = set()
audit_groups = []

acronyms = {
    "Computer Science and Engineering": "CSE",
    "Information Science and Engineering": "ISE",
    "Electronics and Communication Engineering": "ECE",
    "Electrical and Electronics Engineering": "EEE",
    "Artificial Intelligence and Machine Learning": "AI & ML",
    "Artificial Intelligence and Data Science": "AI & DS"
}

for line in groups.strip().splitlines():

    label, specification = line.split("|", 1)
    canonical = normalize(label)

    labels[canonical] = (
        label + " (" + acronyms[label] + ")"
        if label in acronyms else label
    )

    original_names = []

    for token in specification.split(","):

        parts = token.split("-")
        start = int(parts[0])
        end = int(parts[-1])

        for index in range(start, end + 1):

            assert index not in reviewed, index

            reviewed.add(index)

            original = names[index]
            original_names.append(original)

            key = normalize(original)

            assert (
                key not in aliases
                or aliases[key] == canonical
            ), (key, canonical)

            aliases[key] = canonical

    audit_groups.append({
        "canonical": canonical,
        "display_label": labels[canonical],
        "original_names": original_names
    })

unresolved = sorted(
    names[i]
    for i in range(len(names))
    if i not in reviewed
)

unresolved_keys = sorted({
    normalize(name) for name in unresolved
})

assert len(reviewed) == 451
assert len(labels) == 138
assert len(unresolved) == 43

assert not set(unresolved_keys).intersection(aliases)

catalogue = {
    "version": "branch-catalogue-v1",
    "inventory_sha256": inventory_hash,
    "aliases": aliases,
    "labels": labels,
    "unresolved": unresolved_keys
}

(out / "branch-normalization-audit.json").write_text(
    json.dumps(
        {
            "raw_names": len(names),
            "reviewed_names": len(reviewed),
            "canonical_groups": len(labels),
            "unresolved_names": unresolved,
            "groups": audit_groups
        },
        indent=2,
        ensure_ascii=False
    ),
    encoding="utf-8"
)

print("REVIEWED_BRANCH_NAMES:", len(reviewed))
print("CANONICAL_BRANCH_GROUPS:", len(labels))
print("UNRESOLVED_ABBREVIATIONS:", len(unresolved))

# ==========================================
# 4. Create reusable normalization module
# ==========================================

changes = {}

base = "backend/app/features/predictions/"

def read(name):
    return (root / name).read_text(
        encoding="utf-8-sig"
    ).replace("\r\n", "\n")

def replace(source, old, new):
    assert source.count(old) == 1, (
        "Unexpected source anchor", old[:150]
    )
    return source.replace(old, new)

def create(name, source):
    assert not (root / name).exists(), name
    changes[name] = source

create(
    base + "branch_aliases_v1.json",
    json.dumps(catalogue, indent=2, ensure_ascii=False)
)

create(
    base + "branch_normalization.py",
    r'''
"""Student-facing aliases, not official programme equivalence."""

import json
import unicodedata

from pathlib import Path

VERSION = "branch-catalogue-v1"

CATALOGUE = json.loads(
    Path(__file__).with_name(
        "branch_aliases_v1.json"
    ).read_text(encoding="utf-8")
)

assert CATALOGUE["version"] == VERSION


def normalize(value):

    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )


def canonical_branch(value):

    key = normalize(value)

    # New or unverified names remain independent.
    # No fuzzy matching or automatic specialization merging.

    return CATALOGUE["aliases"].get(key, key)


def branch_label(value):

    key = normalize(value)

    if key in CATALOGUE["labels"]:
        return CATALOGUE["labels"][key]

    if key in CATALOGUE["unresolved"]:
        return key + " (source abbreviation)"

    return key


def is_reviewed(value):

    return normalize(value) in CATALOGUE["aliases"]


def matches_branch(prediction, original, selected):

    metadata = getattr(prediction, "result", None) or {}

    if metadata.get("branch_catalogue_version") == VERSION:
        return canonical_branch(original) == selected

    # Keep old drafts and report selections compatible.
    return normalize(original) == selected
'''
)

# ==========================================
# 5. Normalize the real branch dropdown
# ==========================================

name = base + "automatic_scope.py"
source = read(name)

source = replace(
    source,
    'INPUT_VERSION = "simple-admission-v3"',
    '''from .branch_normalization import (
    VERSION as BRANCH_CATALOGUE_VERSION,
    canonical_branch
)

INPUT_VERSION = "simple-admission-v3"'''
)

source = replace(
    source,
    """    counts = Counter(
        key[2] for key in evidence["records"]
    )""",
    """    counts = Counter(
        canonical_branch(key[2])
        for key in evidence["records"]
    )"""
)

source = replace(
    source,
    '            "selected_branch": branch,',
    '''            "selected_branch": branch,
            "branch_catalogue_version":
                BRANCH_CATALOGUE_VERSION,'''
)

changes[name] = source

# ==========================================
# 6. Standardized API display labels
# ==========================================

name = base + "routes.py"
source = read(name)

source = replace(
    source,
    "class SimpleAdmissionInput(BaseModel):",
    """from .branch_normalization import branch_label


class SimpleAdmissionInput(BaseModel):"""
)

source = replace(
    source,
    '                    "label": name,',
    '                    "label": branch_label(name),'
)

changes[name] = source

# ==========================================
# 7. Apply normalization before ranking
# ==========================================

name = base + "student_intelligence.py"
source = read(name)

source = replace(
    source,
    "def calculate(db, prediction, *, include_career):",
    """from .branch_normalization import (
    VERSION as BRANCH_CATALOGUE_VERSION,
    canonical_branch,
    branch_label,
    matches_branch
)


def calculate(db, prediction, *, include_career):"""
)

old_filter = 'normalize(row["branch"]) == branch'

assert source.count(old_filter) == 2, (
    "Expected branch filter and verification anchors"
)

source = source.replace(
    old_filter,
    'matches_branch(prediction, row["branch"], branch)'
)

# Store normalized names in new report snapshots.
# Do not replace official raw programme identities.

source = replace(
    source,
    """    return report""",
    """    metadata = prediction.result or {}

    if (
        metadata.get("branch_catalogue_version")
        == BRANCH_CATALOGUE_VERSION
    ):

        report["branch_catalogue_version"] = (
            BRANCH_CATALOGUE_VERSION
        )

        report["selected_branch_label"] = branch_label(
            report["selected_branch"]
        )

        for row in report["recommendations"]:

            canonical = canonical_branch(row["branch"])

            row["canonical_branch"] = canonical
            row["canonical_branch_label"] = branch_label(
                canonical
            )

            assert canonical == report["selected_branch"]

    return report"""
)

changes[name] = source

# ==========================================
# 8. Show normalized branch in student UI
# ==========================================

name = "frontend/src/pages/Predict.jsx"
source = read(name)

source = replace(
    source,
    "['Engineering branch',form.branch]",
    """['Engineering branch',
          branches.find(item=>item.value===form.branch)?.label
          ||form.branch]"""
)

changes[name] = source

name = "frontend/src/pages/Reports.jsx"
source = read(name)

source = replace(
    source,
    "{x.branch}",
    "{x.canonical_branch_label||x.branch}"
)

source = replace(
    source,
    "{x.canonical_branch_label||x.branch}",
    """{x.canonical_branch_label||x.branch}
     {x.canonical_branch_label&&
      x.canonical_branch!==x.branch&&
      <small className="muted" style={{display:'block'}}>
       Source programme: {x.branch}
      </small>}"""
)

changes[name] = source

name = "frontend/src/pages/ShortlistCompare.jsx"
source = read(name)

source = replace(
    source,
    "p => p.branch || 'Not available'",
    "p => p.canonical_branch_label || p.branch || 'Not available'"
)

source = replace(
    source,
    "<small>{item.branch}",
    "<small>{item.canonical_branch_label||item.branch}"
)

source = source.replace(
    "${item.branch}",
    "${item.canonical_branch_label||item.branch}"
)

changes[name] = source

# ==========================================
# 9. Professional PDF branch labels
# ==========================================

name = "backend/app/features/reports/unified_pdf_real_v4.py"
source = read(name)

source = replace(
    source,
    '            paragraph(item["branch"]),',
    '''            paragraph(
                item.get(
                    "canonical_branch_label",
                    item["branch"]
                )
                + (
                    " | Source programme: "+item["branch"]
                    if item.get("canonical_branch")
                    and item["canonical_branch"] != item["branch"]
                    else ""
                )
            ),'''
)

changes[name] = source

# ==========================================
# 10. Validate and install transactionally
# ==========================================

manifest = {}

for name, source in changes.items():

    if name.endswith(".py"):
        compile(source, name, "exec")

    path = root / name

    before = (
        path.read_bytes()
        if path.exists() else None
    )

    after = source.encode("utf-8")

    if before is not None:

        backup = backups / name
        backup.parent.mkdir(
            parents=True, exist_ok=True
        )
        backup.write_bytes(before)

    manifest[name] = {
        "before": sha(before) if before is not None else None,
        "after": sha(after)
    }

manifest_path.write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

for name, source in changes.items():

    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)

    path.write_bytes(source.encode("utf-8"))

    print("UPDATED:", name)

print("CANONICAL_BRANCH_CATALOGUE: INSTALLED")
print("RAW_PROGRAMME_IDENTITIES_PRESERVED")
print("DATABASE_MIGRATION_REQUIRED: NO")
