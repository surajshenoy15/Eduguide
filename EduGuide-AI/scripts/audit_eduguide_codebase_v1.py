import ast
import csv
import os
import re
import sys
import json

from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = Path(sys.argv[1]).resolve()

SKIP = {
    ".git", "node_modules", ".venv", "venv",
    "__pycache__", ".pytest_cache", ".mypy_cache",
    "dist", "build", "coverage", ".next",
    "data", "scripts", ".idea", ".vscode",
    "backups", "backup", "site-packages",
}

SOURCE_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx"
}

files = []
python_files = []
frontend_files = []
test_files = []

print("=" * 65)
print("EDUGUIDE AI - COMPLETE CODEBASE AUDIT")
print("=" * 65)

print("PROJECT_ROOT:", ROOT)

# ==================================================
# 1. DISCOVER PROJECT SOURCE CODE
# ==================================================

for directory, folders, names in os.walk(ROOT):

    folders[:] = [
        folder for folder in folders
        if folder.lower() not in SKIP
        and not folder.startswith(".")
    ]

    for name in names:

        path = Path(directory) / name

        if path.suffix.lower() not in SOURCE_EXTENSIONS:
            continue

        if (
            name.startswith(".")
            or ".backup" in name.lower()
            or ".bak" in name.lower()
        ):
            continue

        files.append(path)

        rel = path.relative_to(ROOT)
        lower = str(rel).lower()

        if (
            name.startswith("test_")
            or name.endswith("_test.py")
            or ".test." in name
            or ".spec." in name
            or "tests" in rel.parts
        ):
            test_files.append(path)

        if path.suffix == ".py":
            python_files.append(path)

        else:
            frontend_files.append(path)

print("\n========== SOURCE INVENTORY ==========")

print("TOTAL_SOURCE_FILES:", len(files))
print("PYTHON_FILES:", len(python_files))
print("FRONTEND_FILES:", len(frontend_files))
print("TEST_FILES:", len(test_files))

print("\nROOT_DIRECTORIES:")

for item in sorted(ROOT.iterdir()):
    if item.is_dir() and not item.name.startswith("."):
        print(" ", item.name)

print("\nPYTHON_SOURCE_TREE:")

for path in sorted(python_files):
    print(" ", path.relative_to(ROOT))

print("\nFRONTEND_SOURCE_TREE:")

for path in sorted(frontend_files):
    print(" ", path.relative_to(ROOT))


# ==================================================
# 2. BACKEND MODULE AND API ROUTE DISCOVERY
# ==================================================

routes = []
models = []
functions = []
tasks = []
syntax_errors = []
placeholders = []
table_references = []

TABLES = (
    "admission_cutoffs",
    "data_imports",
    "cutoffs",
)

FEATURES = {
    "prediction": (
        "predict", "recommend", "forecast",
        "probability", "feasibility",
    ),
    "authentication": (
        "auth", "otp", "login", "session",
    ),
    "payments": (
        "payment", "cashfree", "webhook",
        "checkout", "transaction",
    ),
    "reports": (
        "report", "pdf", "download",
    ),
    "admin": (
        "admin", "import", "publish",
    ),
    "mentors": (
        "mentor",
    ),
    "ai_chatbot": (
        "chat", "ollama", "qwen", "llm",
    ),
    "career_research": (
        "research", "trend", "career",
        "signal", "agent",
    ),
    "background_jobs": (
        "celery", "worker", "beat", "schedule",
    ),
    "college_comparison": (
        "compare", "favorite", "bookmark",
        "shortlist",
    ),
}

feature_files = defaultdict(set)


def dotted(node):

    if isinstance(node, ast.Name):
        return node.id

    if isinstance(node, ast.Attribute):
        return dotted(node.value) + "." + node.attr

    return ""


def relpath(path):
    return str(path.relative_to(ROOT))


for path in sorted(python_files):

    rel = relpath(path)

    try:

        source = path.read_text(
            encoding="utf-8-sig"
        )

        tree = ast.parse(source)

    except Exception as exc:

        syntax_errors.append({
            "file": rel,
            "error": type(exc).__name__,
        })

        continue

    identifiers = [rel.lower()]

    for node in ast.walk(tree):

        if isinstance(
            node,
            (ast.FunctionDef, ast.AsyncFunctionDef)
        ):

            identifiers.append(node.name.lower())

            for decorator in node.decorator_list:

                target = (
                    decorator.func
                    if isinstance(decorator, ast.Call)
                    else decorator
                )

                name = dotted(target)
                method = name.split(".")[-1].lower()

                if method in {
                    "get", "post", "put", "patch",
                    "delete", "websocket",
                }:

                    route = "<dynamic>"

                    if (
                        isinstance(decorator, ast.Call)
                        and decorator.args
                        and isinstance(
                            decorator.args[0],
                            ast.Constant
                        )
                        and isinstance(
                            decorator.args[0].value,
                            str
                        )
                        and decorator.args[0].value.startswith("/")
                    ):
                        route = decorator.args[0].value

                    routes.append({
                        "method": method.upper(),
                        "route": route,
                        "function": node.name,
                        "file": rel,
                        "line": node.lineno,
                    })

                if method in {
                    "task", "shared_task",
                    "periodic_task",
                }:

                    tasks.append({
                        "name": node.name,
                        "file": rel,
                        "line": node.lineno,
                    })

            if any(
                keyword in node.name.lower()
                for keyword in (
                    "predict", "forecast", "recommend",
                    "probability", "feasibility",
                    "research", "trend", "agent",
                    "publish", "rank",
                )
            ):

                functions.append({
                    "name": node.name,
                    "file": rel,
                    "line": node.lineno,
                    "end_line": getattr(
                        node, "end_lineno", node.lineno
                    ),
                })

            body = list(node.body)

            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                body = body[1:]

            if (
                len(body) == 1
                and (
                    isinstance(body[0], ast.Pass)
                    or (
                        isinstance(body[0], ast.Expr)
                        and isinstance(
                            body[0].value,
                            ast.Constant
                        )
                        and body[0].value.value is Ellipsis
                    )
                )
            ):

                placeholders.append({
                    "file": rel,
                    "function": node.name,
                    "line": node.lineno,
                    "type": "EMPTY_FUNCTION",
                })

        if isinstance(node, ast.ClassDef):

            identifiers.append(node.name.lower())

            for child in node.body:

                if not isinstance(child, ast.Assign):
                    continue

                if not any(
                    isinstance(target, ast.Name)
                    and target.id == "__tablename__"
                    for target in child.targets
                ):
                    continue

                if isinstance(
                    child.value, ast.Constant
                ):

                    models.append({
                        "class": node.name,
                        "table": child.value.value,
                        "file": rel,
                        "line": node.lineno,
                    })

        if isinstance(node, ast.Raise):

            exc = node.exc

            if isinstance(exc, ast.Call):
                exc = exc.func

            if dotted(exc).endswith(
                "NotImplementedError"
            ):

                placeholders.append({
                    "file": rel,
                    "line": node.lineno,
                    "type": "NOT_IMPLEMENTED",
                })

    for lineno, line in enumerate(
        source.splitlines(), 1
    ):

        for table in TABLES:

            if re.search(
                r"\b" + re.escape(table) + r"\b",
                line,
                re.IGNORECASE
            ):

                table_references.append({
                    "file": rel,
                    "line": lineno,
                    "table": table,
                })

        if re.search(
            r"#\s*(TODO|FIXME|HACK)\b",
            line,
            re.IGNORECASE
        ):

            placeholders.append({
                "file": rel,
                "line": lineno,
                "type": "TODO_FIXME",
            })

    searchable = " ".join(identifiers)

    for feature, keywords in FEATURES.items():

        if any(
            keyword in searchable
            for keyword in keywords
        ):
            feature_files[feature].add(rel)


print("\n========== API ENDPOINTS ==========")

for item in routes:

    print(
        item["method"],
        item["route"],
        "|", item["file"],
        "|", item["function"],
        "| LINE:", item["line"],
    )

print("API_ROUTE_COUNT:", len(routes))


print("\n========== DATABASE MODELS ==========")

for item in models:

    print(
        "TABLE:", item["table"],
        "| CLASS:", item["class"],
        "| FILE:", item["file"],
    )

print("DATABASE_MODEL_COUNT:", len(models))


print("\n========== PREDICTION AND RESEARCH FUNCTIONS ==========")

for item in functions:

    print(
        item["name"],
        "|", item["file"],
        "| LINES:",
        f"{item['line']}-{item['end_line']}",
    )


print("\n========== CUTOFF TABLE REFERENCES ==========")

for item in table_references:

    print(
        item["table"],
        "|", item["file"],
        "| LINE:", item["line"],
    )


print("\n========== CELERY AND BACKGROUND TASKS ==========")

for item in tasks:

    print(
        item["name"],
        "|", item["file"],
        "| LINE:", item["line"],
    )

print("BACKGROUND_TASK_COUNT:", len(tasks))


# ==================================================
# 3. FRONTEND FEATURE DISCOVERY
# ==================================================

print("\n========== FRONTEND FEATURE DISCOVERY ==========")

for path in sorted(frontend_files):

    rel = relpath(path)
    lower = rel.lower()

    for feature, keywords in FEATURES.items():

        if any(
            keyword in lower
            for keyword in keywords
        ):
            feature_files[feature].add(rel)

    if any(
        token in lower
        for token in (
            "page", "screen", "route",
            "admin", "app.jsx", "app.tsx",
        )
    ):
        print("PAGE_OR_ROUTE_FILE:", rel)


print("\n========== FEATURE IMPLEMENTATION CANDIDATES ==========")

for feature in FEATURES:

    matches = sorted(feature_files[feature])

    print(
        "\nFEATURE:", feature.upper(),
        "| MATCHING_FILES:", len(matches)
    )

    for filename in matches:
        print(" ", filename)


# ==================================================
# 4. TESTS AND UNFINISHED IMPLEMENTATIONS
# ==================================================

print("\n========== EXISTING TEST FILES ==========")

for path in sorted(test_files):
    print("TEST:", relpath(path))

print("\n========== INCOMPLETE CODE INDICATORS ==========")

for item in placeholders:

    print(
        item["type"],
        "|", item["file"],
        "| LINE:", item["line"],
        "| FUNCTION:", item.get("function", ""),
    )

print("INCOMPLETE_CODE_INDICATORS:", len(placeholders))
print("PYTHON_SYNTAX_ERRORS:", len(syntax_errors))

for item in syntax_errors:
    print("SYNTAX_ERROR:", item)


# ==================================================
# 5. KCET HISTORICAL CSV INVENTORY
# ==================================================

print("\n========== KCET HISTORICAL CSV INVENTORY ==========")

data_root = ROOT / "data"

kcet_sources = []
kcet_errors = []

required = {
    "exam", "year", "round",
    "college_code", "college",
    "branch_code", "branch",
    "category", "closing_rank",
}

for path in sorted(data_root.rglob("*.csv")):

    if "kcet" not in path.name.lower():
        continue

    try:

        with path.open(
            encoding="utf-8-sig",
            newline=""
        ) as handle:

            reader = csv.DictReader(handle)
            headers = set(reader.fieldnames or [])
            rows = list(reader)

        if not required.issubset(headers):

            print(
                "NONSTANDARD_KCET_CSV:",
                relpath(path),
                "| ROWS:", len(rows),
                "| MISSING_FIELDS:",
                sorted(required - headers),
            )

            continue

        categories = Counter()
        identities = Counter()
        keys = Counter()
        colleges = set()
        branches = set()

        invalid = 0

        for row in rows:

            try:

                if any(
                    not str(row.get(field) or "").strip()
                    for field in required
                ):
                    raise ValueError("Missing field")

                rank = int(
                    str(row["closing_rank"]).strip()
                )

                if rank <= 0:
                    raise ValueError("Invalid rank")

                category = row["category"].strip().upper()
                college = row["college_code"].strip().upper()
                branch = row["branch_code"].strip().upper()

                identity = (
                    row["exam"].strip().upper(),
                    row["year"].strip(),
                    row["round"].strip().upper(),
                )

                categories[category] += 1
                identities[identity] += 1

                colleges.add(college)
                branches.add(branch)

                keys[
                    identity + (
                        college, branch, category
                    )
                ] += 1

            except Exception:
                invalid += 1

        duplicate_keys = sum(
            count - 1
            for count in keys.values()
            if count > 1
        )

        item = {
            "path": relpath(path),
            "rows": len(rows),
            "invalid_rows": invalid,
            "duplicate_logical_keys": duplicate_keys,
            "unique_colleges": len(colleges),
            "unique_branches": len(branches),
            "categories": dict(categories),
            "identities": {
                "|".join(key): value
                for key, value in identities.items()
            },
        }

        kcet_sources.append(item)

        print("\nCSV:", item["path"])
        print("ROWS:", item["rows"])
        print("IDENTITIES:", item["identities"])
        print("COLLEGES:", item["unique_colleges"])
        print("BRANCHES:", item["unique_branches"])
        print("CATEGORIES:", item["categories"])
        print("INVALID_ROWS:", invalid)
        print("DUPLICATE_KEYS:", duplicate_keys)

    except Exception as exc:

        kcet_errors.append({
            "path": relpath(path),
            "error": type(exc).__name__,
        })

        print(
            "CSV_SCAN_ERROR:",
            relpath(path),
            type(exc).__name__,
        )


print("\n========== KCET PDF INVENTORY ==========")

kcet_pdfs = []

for path in sorted(data_root.rglob("*.pdf")):

    relative = relpath(path)

    if "kcet" not in relative.lower():
        continue

    kcet_pdfs.append(relative)

    print(
        "PDF:", relative,
        "| BYTES:", path.stat().st_size
    )


# ==================================================
# 6. INFRASTRUCTURE FILE INVENTORY
# ==================================================

print("\n========== INFRASTRUCTURE INVENTORY ==========")

infra = []

for filename in (
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
    "Dockerfile",
    ".env.example",
    ".env",
    "README.md",
    "pyproject.toml",
    "requirements.txt",
    "package.json",
    "alembic.ini",
):

    path = ROOT / filename

    if path.is_file():

        infra.append(filename)

        print("PRESENT:", filename)

# Do not display environment files or secret values.

print("ENVIRONMENT_CONTENT_DISCLOSED: NO")


# ==================================================
# 7. SAVE CONSOLIDATED AUDIT
# ==================================================

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

output = (
    ROOT / "data" / "verification" /
    f"eduguide-codebase-audit-v1-{stamp}.json"
)

summary = {
    "source_files": [relpath(p) for p in files],
    "python_source_count": len(python_files),
    "frontend_source_count": len(frontend_files),
    "routes": routes,
    "models": models,
    "prediction_and_research_functions": functions,
    "table_references": table_references,
    "background_tasks": tasks,
    "feature_candidates": {
        key: sorted(feature_files[key])
        for key in FEATURES
    },
    "tests": [relpath(p) for p in test_files],
    "placeholders": placeholders,
    "syntax_errors": syntax_errors,
    "kcet_sources": kcet_sources,
    "kcet_pdfs": kcet_pdfs,
    "kcet_errors": kcet_errors,
    "infrastructure": infra,
    "database_connection": "NONE",
    "database_writes": 0,
    "application_source_modified": False,
    "publication": "NONE",
    "audit_type": "STATIC_DISCOVERY",
}

with output.open("x", encoding="utf-8") as handle:

    json.dump(
        summary,
        handle,
        indent=2,
        ensure_ascii=False
    )

print("\n========== FINAL PROJECT AUDIT SUMMARY ==========")

print("PYTHON_FILES:", len(python_files))
print("FRONTEND_FILES:", len(frontend_files))
print("API_ENDPOINTS:", len(routes))
print("DATABASE_MODELS:", len(models))
print("BACKGROUND_TASKS:", len(tasks))
print("TEST_FILES:", len(test_files))
print("INCOMPLETE_INDICATORS:", len(placeholders))
print("PYTHON_SYNTAX_ERRORS:", len(syntax_errors))

print("KCET_CSV_CANDIDATES:", len(kcet_sources))

print(
    "KCET_CANDIDATE_ROWS_UNDEDUPLICATED:",
    sum(item["rows"] for item in kcet_sources)
)

print("KCET_PDFS:", len(kcet_pdfs))
print("KCET_SCAN_ERRORS:", len(kcet_errors))

print("APPLICATION_SOURCE_MODIFIED: NO")
print("DATABASE_CONNECTION: NONE")
print("DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")

print("AUDIT_JSON:", output)
print("CODEBASE_INVENTORY: COMPLETE")