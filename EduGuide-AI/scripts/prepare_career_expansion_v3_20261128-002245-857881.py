import sys
from pathlib import Path

source = Path(sys.argv[1])
destination = Path(sys.argv[2])

text = source.read_text(
    encoding="utf-8-sig"
).replace("\r\n", "\n")


def replace(old, new):

    global text

    assert text.count(old) == 1, (
        "Unexpected existing source", old
    )

    text = text.replace(old, new)


# ======================================
# 1. Expand existing public sources
# ======================================

replace(
    'BOARDS = ["canonical", "cloudflare"]',
    '''
FEEDS.update({
    "PIB India":
        "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1",

    "Semiconductor Engineering":
        "https://semiengineering.com/feed/",

    "pv magazine India":
        "https://www.pv-magazine-india.com/feed/",
})

BOARDS = [
    "canonical",
    "cloudflare",
    "asteralabs",
    "graphcore",
    "skildai-careers",
    "instawork"
]

# Precise technical terminology.
# Do not use broad standalone terms such as
# "AI", "energy", "security" or "infrastructure".

ADDITIONAL_KEYWORDS = {
    "Artificial Intelligence": [
        "large language model",
        "large language models",
        "neural network",
        "neural networks",
        "machine learning engineer",
        "computer vision",
        "artificial intelligence engineer"
    ],

    "Cybersecurity": [
        "cyber security engineer",
        "security engineering",
        "penetration testing",
        "vulnerability research",
        "incident response",
        "network security",
        "ransomware",
        "cyber threat"
    ],

    "Semiconductors": [
        "semiconductors",
        "asic design",
        "soc design",
        "silicon design",
        "silicon physical design",
        "silicon logical design",
        "design verification",
        "chip fabrication",
        "wafer fabrication",
        "semiconductor manufacturing",
        "semiconductor fabrication",
        "chiplet",
        "chiplets"
    ],

    "Robotics": [
        "robots",
        "robot engineer",
        "robot operator",
        "robot learning",
        "robot manipulation",
        "humanoid robot",
        "humanoid robots",
        "robotics engineer",
        "robotics hardware",
        "robotic systems",
        "robotic manipulation"
    ],

    "Software Development": [
        "software developer",
        "software development",
        "backend engineer",
        "frontend engineer",
        "full stack engineer",
        "platform engineer",
        "site reliability engineer",
        "distributed systems"
    ],

    "Electric Vehicles": [
        "electric vehicles",
        "electric vehicle charging",
        "electric vehicle battery",
        "electric motor drive",
        "electric bus",
        "electric buses",
        "battery management system",
        "ev charging"
    ],

    "Renewable Energy": [
        "renewable power",
        "solar power",
        "solar pv",
        "solar photovoltaic",
        "photovoltaics",
        "solar project",
        "solar projects",
        "solar capacity",
        "wind power",
        "wind turbine",
        "wind turbines",
        "green hydrogen",
        "battery energy storage"
    ],

    "Infrastructure": [
        "civil engineer",
        "structural engineer",
        "geotechnical engineering",
        "transportation engineering",
        "railway infrastructure",
        "road construction",
        "highway construction",
        "bridge construction",
        "metro rail",
        "construction engineering",
        "construction technology",
        "urban infrastructure",
        "water infrastructure"
    ]
}

for domain, keywords in ADDITIONAL_KEYWORDS.items():

    original, branches = DOMAINS[domain]

    DOMAINS[domain] = (
        list(dict.fromkeys(original + keywords)),
        branches
    )
'''
)

# ======================================
# 2. Improve freshness and bounded runtime
# ======================================

replace(
    "SINCE = TODAY - timedelta(days=90)",
    "SINCE = TODAY - timedelta(days=30)"
)

replace(
    "request, timeout=25",
    "request, timeout=15"
)

replace(
    '"rows": 20,',
    '"rows": 40,'
)

replace(
    "ThreadPoolExecutor(max_workers=4)",
    "ThreadPoolExecutor(max_workers=6)"
)

# Validate actual source dates for news.
# Preserve LAST_UPDATED semantics for job records.

replace(
    '''        date = date_value(item.findtext("pubDate"))''',
    '''        date = date_value(item.findtext("pubDate"))

        if not date:

            date = date_value(
                item.findtext(
                    "{http://purl.org/dc/elements/1.1/}date"
                )
            )'''
)

# ======================================
# 3. Preserve 24 logical agents
# ======================================

assert "assert len(agents) == 24" in text

# Keep the same collector report format.
# The existing daily pipeline remains compatible.

compile(text, str(destination), "exec")

destination.write_text(
    text, encoding="utf-8"
)

print("EXPANDED_COLLECTOR_PREPARED: PASS")
print("NEWS_FEEDS: 5")
print("COMPANY_JOB_BOARDS: 6")
print("LOGICAL_AGENTS: 24")
