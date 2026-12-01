import sys
import json
import hashlib
from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])
mode = sys.argv[3]

manifest_path = out / "source-change-manifest.json"
backups = out / "backups"

def sha(data):
    return hashlib.sha256(data).hexdigest()

if mode == "rollback":
    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )

    for name, info in manifest.items():
        path = root / name

        actual = (
            sha(path.read_bytes())
            if path.exists() else None
        )

        if actual == info["before"]:
            continue

        assert actual == info["after"], (
            "Unexpected external change", name
        )

        path.write_bytes(
            (backups / name).read_bytes()
        )

    print("SOURCE_ROLLBACK: PASS")
    sys.exit(0)

changes = {}

def read(name):
    return (
        root / name
    ).read_text(encoding="utf-8-sig").replace("\r\n", "\n")

def replace(source, old, new):
    assert source.count(old) == 1, (
        "Unexpected source anchor", old[:150]
    )
    return source.replace(old, new)


# ==========================================
# 2. Category and round intelligence
# ==========================================

name = "backend/app/features/predictions/automatic_scope.py"
source = read(name)

assert "def branch_catalogue(db, exam, category):" in source
assert "def resolve_student(db, body):" in source

start = source.index(
    "def branch_catalogue(db, exam, category):"
)

source = source[:start] + r'''
def historical_category_codes(db, exam):

    if exam != "KCET":
        return []

    old = set()

    for quota in ("GENERAL", "HK"):
        old.update(
            allowed_categories("KCET", 2025, quota)
        )

    current = set(category_scopes(db, exam))

    return sorted(old - current)


def category_notice(db, exam, category):

    if normalize(category) in historical_category_codes(
        db, exam
    ):
        return (
            "This is a historical KCET category. "
            "Select the applicable category shown in your "
            "current official admission documents. "
            "Historical SC categories are not automatically "
            "mapped to S1, S2, S3 or S4."
        )

    return None


def branch_catalogue(db, exam, category, round_no):

    category = normalize(category)

    if round_no not in (1, 2, 3):
        raise ValueError("Select Round 1, 2 or 3")

    if category_notice(db, exam, category):
        return {}

    scopes = category_scopes(db, exam)

    if category not in scopes:
        raise ValueError(
            "Unsupported category for this examination"
        )

    latest_year, quota = scopes[category]

    target_year = latest_year + 1

    versions, excluded = load_versions(
        db,
        exam,
        target_year,
        0,
        quota,
        category
    )

    resolved, conflicts = resolve_versions(versions)

    # Select only the requested round.
    # Never substitute a different round.

    eligible_years = sorted(
        {
            year
            for (year, rnd) in resolved
            if rnd == round_no
            and year <= latest_year
        },
        reverse=True
    )

    if not eligible_years:
        return {}

    reference_year = eligible_years[0]

    # Do not fall back behind a conflicting
    # newer version of the requested round.

    if any(
        item["round"] == round_no
        and item["year"] >= reference_year
        for item in conflicts
    ):
        return {}

    evidence = resolved[(reference_year, round_no)]

    counts = Counter(
        key[2] for key in evidence["records"]
    )

    return {
        branch: {
            "branch": branch,
            "reference_year": reference_year,
            "latest_candidate_year": latest_year,
            "forecast_target_year": target_year,
            "round_no": round_no,
            "quota": quota,
            "programme_count": count
        }
        for branch, count in sorted(counts.items())
    }


def resolve_student(db, body):

    branch = normalize(body.branch)

    notice = category_notice(
        db, body.exam, body.category
    )

    if notice:
        raise ValueError(notice)

    options = branch_catalogue(
        db,
        body.exam,
        body.category,
        body.round_no
    )

    if branch not in options:
        raise ValueError(
            "No usable evidence for this exact branch, "
            "category and counselling round."
        )

    scope = options[branch]

    return SimpleNamespace(
        exam=body.exam,
        rank=body.rank,
        category=normalize(body.category),
        evidence_year=scope["reference_year"],
        round_no=body.round_no,
        quota=scope["quota"],
        location="Any",
        budget="Any",
        interests=[],
        result={
            "admission_input_version": INPUT_VERSION,
            "selected_branch": branch,
            "forecast_target_year":
                scope["forecast_target_year"],
            "latest_candidate_year":
                scope["latest_candidate_year"],
            "admission_scope_policy":
                "STUDENT_SELECTED_EXACT_ROUND"
        }
    )
'''

changes[name] = source


# ==========================================
# 3. Five-field admission API
# ==========================================

name = "backend/app/features/predictions/routes.py"
source = read(name)

source = replace(
    source,
    "    branch: str = Field(min_length=1, max_length=300)",
    """    branch: str = Field(min_length=1, max_length=300)
    round_no: Literal[1, 2, 3]"""
)

source = replace(
    source,
    """def simple_options(
    exam: Literal["KCET", "COMEDK"],
    category: str | None = None,
    db: Session = Depends(get_db)
):""",
    """def simple_options(
    exam: Literal["KCET", "COMEDK"],
    category: str | None = None,
    round_no: int = 1,
    db: Session = Depends(get_db)
):"""
)

source = replace(
    source,
    """    from .automatic_scope import (
        category_scopes,
        branch_catalogue
    )""",
    """    from .automatic_scope import (
        category_scopes,
        branch_catalogue,
        historical_category_codes,
        category_notice
    )"""
)

source = replace(
    source,
    """        categories = sorted(
            category_scopes(db, exam)
        )

        branches = []""",
    """        if round_no not in (1, 2, 3):
            raise ValueError("Select Round 1, 2 or 3")

        historical = historical_category_codes(db, exam)

        categories = sorted(
            set(category_scopes(db, exam))
            | set(historical)
        )

        if "GM" in categories:
            categories.remove("GM")
            categories.insert(0, "GM")

        branches = []"""
)

source = replace(
    source,
    """                        db, exam, category
                    ).items()""",
    """                        db, exam, category, round_no
                    ).items()"""
)

source = replace(
    source,
    """            "categories": categories,
            "branches": branches,""",
    """            "categories": categories,
            "historical_categories": historical,
            "rounds": [1, 2, 3],
            "selected_round": round_no,
            "category_notice": (
                category_notice(db, exam, category)
                if category else None
            ),
            "branches": branches,"""
)

source = replace(
    source,
    """    return student_coverage(db, selection)""",
    """    coverage = student_coverage(db, selection)

    coverage["reference_year"] = selection.evidence_year

    coverage["latest_candidate_year"] = (
        selection.result["latest_candidate_year"]
    )

    coverage["requested_round"] = selection.round_no

    return coverage"""
)

changes[name] = source


# ==========================================
# 4. Forecast the exact student-selected round
# ==========================================

name = "backend/app/features/predictions/student_intelligence.py"
source = read(name)

assert "get_settings().real_staging" in source

source = replace(
    source,
    "    target_year = reference_year + 1",
    """    metadata = getattr(prediction, "result", None) or {}

    target_year = int(
        metadata.get(
            "forecast_target_year",
            reference_year + 1
        )
    )

    if target_year <= reference_year:
        raise ValueError("Invalid forecast target year")"""
)

# Older purchased reports retain their original policy.
# New reports store the exact round selection policy.

source = replace(
    source,
    '''"admission_scope_policy":
                    "LATEST_USABLE_EXACT_BRANCH_ROUND"''',
    '''"admission_scope_policy": (
                    (prediction.result or {}).get(
                        "admission_scope_policy",
                        "LATEST_USABLE_EXACT_BRANCH_ROUND"
                    )
                )'''
)

changes[name] = source


# ==========================================
# 5. Professional student interface
# ==========================================

name = "frontend/src/pages/Predict.jsx"
source = read(name)

source = replace(
    source,
    """ category:'',
 branch:''
}""",
    """ category:'',
 branch:'',
 round_no:1
}"""
)

source = replace(
    source,
    " const [categories,setCategories]=useState([])",
    """ const [categories,setCategories]=useState([])
 const [historicalCategories,setHistoricalCategories]=useState([])
 const [categoryNotice,setCategoryNotice]=useState('')
 const [coverageInfo,setCoverageInfo]=useState(null)"""
)

source = replace(
    source,
    "    setCategories(value.categories||[])",
    """    setCategories(value.categories||[])
    setHistoricalCategories(value.historical_categories||[])"""
)

source = replace(
    source,
    """   '&category='+encodeURIComponent(form.category))""",
    """   '&category='+encodeURIComponent(form.category)+
   '&round_no='+form.round_no)"""
)

source = replace(
    source,
    """    if(active)setBranches(value.branches||[])""",
    """    if(active){
     setBranches(value.branches||[])
     setCategoryNotice(value.category_notice||'')
    }"""
)

source = replace(
    source,
    " },[form.exam,form.category,reload])",
    " },[form.exam,form.category,form.round_no,reload])"
)

source = replace(
    source,
    """ const update=(key,value)=>{
  setError('')""",
    """ const update=(key,value)=>{
  setError('')
  setCategoryNotice('')
  setCoverageInfo(null)"""
)

source = replace(
    source,
    """   if(key==='category'){
    return {...old,category:value,branch:''}
   }""",
    """   if(key==='category'){
    return {...old,category:value,branch:''}
   }
   if(key==='round_no'){
    return {...old,round_no:Number(value),branch:''}
   }"""
)

source = replace(
    source,
    """  category:form.category,
  branch:form.branch
 })""",
    """  category:form.category,
  branch:form.branch,
  round_no:form.round_no
 })"""
)

source = replace(
    source,
    "   setReview(true)",
    """   setCoverageInfo(coverage)
   setReview(true)"""
)

source = replace(
    source,
    "Four details. Personalized admission guidance.",
    "Personalized admission guidance for your counselling round."
)

source = replace(
    source,
    """           {category}
          </option>)}""",
    """           {category}
           {historicalCategories.includes(category)
            ?' (Historical)':''}
          </option>)}"""
)

# Insert the round selector before the branch selector.

source = replace(
    source,
    """      <div className="eg-admission-section">

       <label htmlFor="student-branch" """.rstrip(),
    """      <div className="eg-admission-section">
       <label id="round-label" className="eg-form-label">
        <BookOpen size={18}/> Counselling round
       </label>

       <div className="eg-round-grid"
        role="group" aria-labelledby="round-label">

        {[1,2,3].map(round=>
         <button
          type="button"
          key={round}
          aria-pressed={form.round_no===round}
          className={'eg-round-option '+(
           form.round_no===round?'selected':''
          )}
          onClick={()=>update('round_no',round)}
         >
          Round {round}
          {form.round_no===round&&<Check size={16}/>}
         </button>
        )}

       </div>
      </div>

      {categoryNotice&&
       <StatePanel
        title="Historical reservation category"
        description={categoryNotice}
       />}

      <div className="eg-admission-section">

       <label htmlFor="student-branch" """
    .rstrip()
)

source = replace(
    source,
    """       form.category&&!branches.length&&""",
    """       form.category&&!branches.length&&
       !categoryNotice&&"""
)

source = replace(
    source,
    """description="Usable evidence is not available for this exact category." """.rstrip(),
    """description="Usable evidence is not available for this exact category and counselling round." """
    .rstrip()
)

source = replace(
    source,
    """        ['Category',form.category],
        ['Engineering branch',form.branch]""",
    """        ['Category',form.category],
        ['Counselling round','Round '+form.round_no],
        ['Engineering branch',form.branch]"""
)

source = replace(
    source,
    """      <section className="consent-panel">""",
    """      {coverageInfo?.reference_year&&
       <div className="eg-admission-notice">
        <Info size={19}/>
        <p>
         Round {form.round_no} guidance uses historical
         evidence through {coverageInfo.reference_year}.
         {coverageInfo.reference_year<
          coverageInfo.latest_candidate_year
          ?' Newer finalized evidence is unavailable for this round.':' '}
         Forecasts are estimates, not official allotments.
        </p>
       </div>}

      <section className="consent-panel">"""
)

changes[name] = source


# ==========================================
# 6. Responsive round selector styling
# ==========================================

name = "frontend/src/styles/professional-v2.css"
source = read(name)

assert ".eg-round-grid" not in source

source += r'''

.eg-round-grid{
 display:grid;
 grid-template-columns:repeat(3,minmax(0,1fr));
 gap:12px;
}

.eg-round-option{
 min-height:48px;
 display:flex;
 align-items:center;
 justify-content:center;
 gap:8px;
 padding:12px;
 border:1px solid var(--eg-border);
 border-radius:10px;
 background:white;
 color:var(--eg-text);
 font-size:14px;
 font-weight:650;
 cursor:pointer;
}

.eg-round-option.selected{
 background:#eaf6ef;
 border-color:var(--eg-primary);
 color:var(--eg-primary-dark);
 box-shadow:0 0 0 1px var(--eg-primary);
}

.eg-round-option:hover{
 border-color:var(--eg-primary);
}

@media(max-width:600px){
 .eg-round-grid{gap:8px}
 .eg-round-option{
  font-size:12px;
  padding:10px 6px;
 }
}
'''

changes[name] = source


# ==========================================
# 7. Validate and install transactionally
# ==========================================

manifest = {}

for name, source in changes.items():

    if name.endswith(".py"):
        compile(source, name, "exec")

    path = root / name
    before = path.read_bytes()
    after = source.encode("utf-8")

    backup = backups / name
    backup.parent.mkdir(
        parents=True, exist_ok=True
    )
    backup.write_bytes(before)

    manifest[name] = {
        "before": sha(before),
        "after": sha(after)
    }

manifest_path.write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

for name, source in changes.items():

    (root / name).write_bytes(
        source.encode("utf-8")
    )

    print("UPDATED:", name)

print("ROUND_SELECTION_V41: INSTALLED")
print("HISTORICAL_CATEGORY_VISIBILITY: INSTALLED")
print("EXACT_ROUND_PREDICTION: INSTALLED")
print("DATABASE_MIGRATION_REQUIRED: NO")
