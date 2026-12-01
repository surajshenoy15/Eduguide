import sys
from pathlib import Path

previous = Path(sys.argv[1])
destination = Path(sys.argv[2])

source = previous.read_text(
    encoding="utf-8-sig"
).replace("\r\n", "\n")

anchor = "assert get_settings().demo"

assert source.count(anchor) == 1

trial = r'''

# ==========================================
# Experimental cross-year identity matcher.
# Existing database identifiers are untouched.
# ==========================================

import unicodedata
import re

import app.features.predictions.dynamic_forecast as dynamic

crosswalk_path = Path(
    "/fixtures/comedk-identity-crosswalk-v4-"
    "20261126-181121-675152.json"
)

raw = crosswalk_path.read_bytes()

assert hashlib.sha256(raw).hexdigest() == (
    "90d0ec202c95599c5dc50d29159c128f"
    "5edaaf57328f9d576793cb9952caf4d0"
)

crosswalk = json.loads(
    raw.decode("utf-8-sig")
)

assert crosswalk["summary"]["approved_aliases"] == 0


def lexical(value):

    value = unicodedata.normalize(
        "NFC", str(value or "")
    ).casefold()

    value = value.replace("&", " and ")

    return "".join(
        ch for ch in value if ch.isalnum()
    )


college_aliases = {}

ambiguous_aliases = set()

for item in crosswalk["college_candidates"]:

    key = (
        item["college_code"].upper(),
        lexical(item["original_name"])
    )

    canonical = lexical(
        item["candidate_identity"]
    )

    if not all(key) or not canonical:
        continue

    if key in college_aliases:

        if college_aliases[key] != canonical:

            ambiguous_aliases.add(key)

    college_aliases[key] = canonical

for key in ambiguous_aliases:

    college_aliases.pop(key, None)


def candidate_identity(row):

    exam = str(
        row["exam"]
    ).upper().strip()

    code = str(
        row["college_code"]
    ).upper().strip()

    college = lexical(row["college"])

    branch = lexical(row["branch"])

    if exam == "COMEDK":

        college = college_aliases.get(
            (code, college),
            college
        )

    # Preserve the full branch name.
    # Do not merge different specializations.
    #
    # Code-format differences are ignored only
    # for this experimental matching key.
    # Official source codes remain unchanged.

    return (
        code,
        college,
        branch,
        ""
    )


original_identity = dynamic.identity

# Count ambiguous collisions while retaining
# the existing fail-closed duplicate policy.

original_insert = dynamic.insert_rank

collisions = Counter()


def checked_insert(records, key, rank):

    if key in records:

        collisions[key] += 1

    return original_insert(
        records, key, rank
    )


dynamic.identity = candidate_identity

dynamic.insert_rank = checked_insert


def sample(exam, code, college, branch, branch_code):

    return {
        "exam": exam,
        "college_code": code,
        "college": college,
        "branch": branch,
        "source_branch_code": branch_code
    }


a = sample(
    "COMEDK", "E001",
    "Acharya Institute of Technology, Bangalore",
    "Aeronautical Engineering",
    "B123456789ABC"
)

b = sample(
    "COMEDK", "E001",
    "Acharya Institute of Technology-Soladevanahalli, Bengaluru",
    "Aeronautical Engineering",
    "AE"
)

assert original_identity(a) != original_identity(b)

assert candidate_identity(a) == candidate_identity(b)

# Different institution codes must not merge.

assert candidate_identity(a) != candidate_identity({
    **a, "college_code": "E002"
})

# Different branch specializations must not merge.

assert candidate_identity(a) != candidate_identity({
    **a, "branch": "Aerospace Engineering"
})

assert candidate_identity({
    **a,
    "branch": "Computer Science and Engineering"
}) != candidate_identity({
    **a,
    "branch": "Computer Science and Engineering (AI and ML)"
})

# Missing or differing code formats must not
# alter exact full-name candidate matching.

assert candidate_identity({
    **a, "source_branch_code": None
}) == candidate_identity(a)

# Ambiguous matching must fail closed.

example = {}

key = candidate_identity(a)

checked_insert(
    example, key, Decimal("10000")
)

try:

    checked_insert(
        example, key, Decimal("20000")
    )

except ValueError:

    pass

else:

    raise AssertionError(
        "Duplicate programme was silently accepted"
    )

collisions.clear()

print("EXACT_LABEL_MATCHING_TESTS: PASS")
print("DIFFERENT_COLLEGE_CODE_ISOLATION: PASS")
print("DIFFERENT_SPECIALIZATION_ISOLATION: PASS")
print("AMBIGUOUS_PROGRAMME_REJECTION: PASS")

print("CANDIDATE_COLLEGE_ALIASES:", len(college_aliases))

'''

source = source.replace(
    anchor,
    anchor + "\n" + trial
)

marker = 'print("EVALUATION_JSON_BEGIN")'

assert source.count(marker) == 1

source = source.replace(
    marker,
    '''
result["identity_policy"] = (
    "EXPERIMENTAL_FULL_LABEL_AND_EXISTING_COLLEGE_ALIAS"
)

result["ambiguous_programme_collision_events"] = sum(
    collisions.values()
)

result["candidate_aliases"] = len(college_aliases)

result["source_identity_records_modified"] = False

result["cross_year_identity_approved"] = False

print(
    "AMBIGUOUS_COLLISION_EVENTS:",
    sum(collisions.values())
)

''' + marker
)

source = source.replace(
    'print("FORECAST_ACCURACY_EVALUATION_V1: PASS")',
    'print("FORECAST_IDENTITY_TRIAL_V2: PASS")'
)

compile(source, str(destination), "exec")

destination.write_text(
    source, encoding="utf-8"
)

print("IDENTITY_TRIAL_PREPARED: PASS")
