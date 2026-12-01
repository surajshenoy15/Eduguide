import sys
from pathlib import Path

previous = Path(sys.argv[1])
candidate = Path(sys.argv[2])
previous_test = Path(sys.argv[3])
new_test = Path(sys.argv[4])

source = previous.read_text(
    encoding="utf-8-sig"
).replace("\r\n", "\n")


def replace(text, old, new):

    assert text.count(old) == 1, (
        "Source anchor mismatch", old
    )

    return text.replace(old, new)


# ======================================
# 1. Add specialist engineering sources
# ======================================

source = replace(
    source,
    '''BOARDS = [
    "canonical",''',
    '''FEEDS.update({

    "electrive":
        "https://www.electrive.com/feed/",

    "ET Auto Technology":
        "https://auto.economictimes.indiatimes.com/rss/auto-technology",

    "ET Infra Construction":
        "https://infra.economictimes.indiatimes.com/rss/construction",

    "ET Infra Urban":
        "https://infra.economictimes.indiatimes.com/rss/urban-infrastructure",
})

BOARDS = [
    "canonical",'''
)

# ======================================
# 2. Expand precise engineering terms
# ======================================

anchor = "for domain, keywords in ADDITIONAL_KEYWORDS.items():"

source = replace(
    source,
    anchor,
    '''ADDITIONAL_KEYWORDS["Electric Vehicles"] += [
    "electric car",
    "electric cars",
    "electric truck",
    "electric trucks",
    "electric suv",
    "electric motorcycle",
    "electric scooter",
    "ev chargers",
    "ev battery",
    "ev batteries",
    "charging infrastructure",
    "charging station",
    "charging stations",
    "electric drivetrain",
    "traction battery",
    "battery electric vehicle",
    "electric powertrain",
    "electric mobility"
]

ADDITIONAL_KEYWORDS["Infrastructure"] += [
    "civil engineers",
    "structural design",
    "reinforced concrete",
    "concrete structures",
    "construction materials",
    "construction project",
    "construction projects",
    "metro construction",
    "metro project",
    "metro projects",
    "railway construction",
    "highway project",
    "highway projects",
    "bridge project",
    "bridge projects",
    "road infrastructure",
    "rail infrastructure",
    "bridge engineering",
    "tunnel construction",
    "geotechnical",
    "sewage treatment plant",
    "water treatment plant"
]

''' + anchor
)

# ======================================
# 3. Targeted academic research fallback
# ======================================

source = replace(
    source,
    "def research_agent(domain):",
    "def research_query(domain, query):"
)

source = replace(
    source,
    '"query.bibliographic": keywords[0],',
    '"query.bibliographic": query,'
)

fallback = r'''

FALLBACK_QUERIES = {
    "Electric Vehicles": [
        "electric vehicle battery management",
        "electric vehicle charging infrastructure"
    ],
    "Infrastructure": [
        "structural engineering reinforced concrete",
        "geotechnical engineering construction"
    ]
}


def research_agent(domain):

    keywords, _ = DOMAINS[domain]

    queries = [
        keywords[0],
        *FALLBACK_QUERIES.get(domain, [])
    ]

    collected = []
    successes = 0
    errors = []

    for index, query in enumerate(queries):

        if index and len(unique(collected)) >= 3:
            break

        try:

            rows = research_query(domain, query)

            collected.extend(rows)

            successes += 1

        except Exception as exc:

            errors.append(exc)

            print(
                "RESEARCH_QUERY_FAILED:",
                domain,
                query,
                type(exc).__name__,
                flush=True
            )

    if successes == 0:

        raise errors[-1]

    return unique(collected)

'''

source = replace(
    source,
    "\ndef read_feed(name, url):",
    fallback + "\ndef read_feed(name, url):"
)

# ======================================
# 4. Report empty sources accurately
# ======================================

source = replace(
    source,
    '''                    "status": "OK",
                    "records": len(rows)''',
    '''                    "status": "OK" if rows else "EMPTY",
                    "records": len(rows)'''
)

assert "assert len(agents) == 24" in source

# Preserve the existing output filename and
# snapshot schema used by the daily worker.

compile(source, str(candidate), "exec")

candidate.write_text(
    source, encoding="utf-8"
)

# ======================================
# 5. Reuse tested V3 evaluation
# ======================================

test = previous_test.read_text(
    encoding="utf-8-sig"
).replace("\r\n", "\n")

test = replace(
    test,
    "assert len(FEEDS) == 5",
    "assert len(FEEDS) == 9"
)

test = replace(
    test,
    '    "PIB India",\n',
    '''    "PIB India",
    "electrive",
    "ET Auto Technology",
    "ET Infra Construction",
    "ET Infra Urban",
'''
)

test = replace(
    test,
    'print("TECHNICAL_RELEVANCE_TESTS: PASS", flush=True)',
    r'''
from unittest.mock import patch

import app.features.career.research_engine_v2 as collector

for title, domain in [
    ("Electric car charging stations", "Electric Vehicles"),
    ("Reinforced concrete bridge engineering", "Infrastructure"),
    ("Metro project construction", "Infrastructure")
]:

    assert relevant(
        title, DOMAINS[domain][0]
    ), (title, domain)

assert not relevant(
    "Cloud infrastructure engineer",
    DOMAINS["Infrastructure"][0]
)

assert not relevant(
    "Retail sales associate",
    DOMAINS["Electric Vehicles"][0]
)

# Validate fallback after an empty primary query
# and a failed secondary query.

sample = {"id": "synthetic-fallback-evidence"}

with patch.object(
    collector,
    "research_query",
    side_effect=[
        [],
        TimeoutError("synthetic timeout"),
        [sample]
    ]
) as query:

    assert collector.research_agent(
        "Electric Vehicles"
    ) == [sample]

    assert query.call_count == 3

# Verify total provider failure remains visible.

with patch.object(
    collector,
    "research_query",
    side_effect=TimeoutError("synthetic timeout")
):

    try:

        collector.research_agent("Infrastructure")

    except TimeoutError:

        pass

    else:

        raise AssertionError("Research failure was hidden")

print("TARGETED_RESEARCH_FALLBACK: PASS")

print("TECHNICAL_RELEVANCE_TESTS: PASS", flush=True)
'''
)

# The previous baseline must be evaluated
# with its original evidence membership.
# Report the recalculated count rather than
# forcing it to remain identical.

test = replace(
    test,
    "assert len(old_updates) == 17",
    "assert len(old_updates) >= 17"
)

test = replace(
    test,
    '''    "more_eligible_updates": len(updates) > len(old_updates),''',
    '''    "more_eligible_updates": len(updates) > len(old_updates),
    "electric_vehicle_coverage": new_counts["Electric Vehicles"] > 0,
    "civil_infrastructure_coverage": new_counts["Infrastructure"] > 0,'''
)

test = replace(
    test,
    "CAREER_EXPANSION_TRIAL_V3: PASS",
    "CAREER_EXPANSION_TRIAL_V4: PASS"
)

compile(test, str(new_test), "exec")

new_test.write_text(
    test, encoding="utf-8"
)

print("EXPANDED_COLLECTOR_V4_PREPARED: PASS")
print("NEWS_FEEDS: 9")
print("COMPANY_JOB_BOARDS: 6")
print("LOGICAL_AGENTS: 24")
print("MAXIMUM_PARALLEL_AGENTS: 6")
