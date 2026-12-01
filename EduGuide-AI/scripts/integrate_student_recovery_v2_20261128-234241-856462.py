import sys
import json
import hashlib

from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])
mode = sys.argv[3]

manifest = out/"source-change-manifest.json"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


if mode == "rollback":

    entries = json.loads(
        manifest.read_text(encoding="utf-8")
    )

    for name, meta in entries.items():

        assert sha(
            (root/name).read_bytes()
        ) == meta["after"], name

        if meta["before"] is not None:

            assert sha(
                (out/"backups"/name).read_bytes()
            ) == meta["before"]

    for name, meta in entries.items():

        target = root/name

        if meta["before"] is None:

            target.unlink()

        else:

            target.write_bytes(
                (out/"backups"/name).read_bytes()
            )

    print("STUDENT_REPORT_SOURCE_ROLLBACK: PASS")
    sys.exit(0)


changes = {}
originals = {}


def read(name):

    originals[name] = (root/name).read_bytes()

    return originals[name].decode(
        "utf-8-sig"
    ).replace("\r\n","\n")


def replace(source, old, new):

    assert source.count(old) == 1, (
        "Unexpected source anchor",old
    )

    return source.replace(old,new)


def create(name, content):

    assert not (root/name).exists(), name

    changes[name] = content


# ==========================================
# 2. Unified student recommendation adapter
# ==========================================

create(
    "backend/app/features/predictions/student_intelligence.py",
    r'''
"""Explicitly demo-only student report intelligence."""

import os
import json
import hashlib

from datetime import datetime, timezone
from decimal import Decimal

from app.core.config import get_settings

from .dynamic_forecast import preview

from .college_intelligence import (
    current_enricher,
    make_enricher
)

from .scoped_engine import (
    has_explicit_scope,
    scoped_coverage
)

VERSION = "unified-student-demo-v1"


def enabled():

    return (
        get_settings().demo
        and os.getenv(
            "EDUGUIDE_ENABLE_UNIFIED_STUDENT_DEMO"
        ) == "1"
    )


def selected_budget(value):

    # Existing UI bands are interpreted as maximum
    # listed annual fees, not minimum expenditure.

    limits = {
        "Any": None,
        "Below \u20b91 lakh": 99999,
        "\u20b91\u20132 lakh": 200000,
        "\u20b92\u20133 lakh": 300000,
        "Above \u20b93 lakh": None
    }

    if value not in limits:

        raise ValueError("Unsupported annual budget")

    return limits[value]


def calculate(db, prediction, *, include_career):

    if not enabled():

        raise ValueError("Unified student demo disabled")

    if not has_explicit_scope(prediction):

        raise ValueError("Explicit admission scope required")

    reference_year = int(prediction.evidence_year)

    target_year = reference_year + 1

    target_round = int(prediction.round_no)

    annual_budget = selected_budget(
        prediction.budget
    )

    enricher = (
        current_enricher(annual_budget)
        if (
            include_career
            and reference_year == datetime.now(timezone.utc).year
        )
        else make_enricher(
            annual_budget=annual_budget
        )
    )

    student_rank = Decimal(str(prediction.rank))

    def student_order(item):

        latest = max(
            item["historical_observations"],
            key=lambda row: (row["year"], row["round"])
        )

        observed = Decimal(latest["closing_rank"])

        estimate = item["experimental_estimate"]

        # This value is only an ordering reference.
        # Historical ranks are never returned as
        # experimental forecasts.

        comparison = (
            Decimal(estimate)
            if estimate is not None
            else observed
        )

        return (
            0 if student_rank <= comparison else 1,
            -item["interest_score"],
            estimate is None,
            -item["historical_year_count"],
            abs(comparison - student_rank),
            item["college"],
            item["branch"],
            item["source_branch_code"] or ""
        )

    def student_enricher(items, exam, year, interests):

        eligible = [
            row for row in items
            if any(
                observation["year"] == reference_year
                and observation["round"] == target_round
                for observation in row["historical_observations"]
            )
        ]

        enriched, metadata = enricher(
            eligible,
            exam,
            year,
            interests
        )

        metadata = {
            **metadata,
            "reference_year_programmes": len(eligible),
            "excluded_older_only_programmes":
                len(items) - len(eligible),
            "eligible_student_programmes": len(enriched),
            "student_selection_policy":
                "REFERENCE_YEAR_ROUND_EVIDENCE_REQUIRED"
        }

        # Select the best student-specific candidates
        # before the shared engine's result limit.

        enriched.sort(key=student_order)

        return enriched[:40], metadata

    result = preview(
        db,
        prediction.exam,
        target_year,
        target_round,
        0,
        prediction.quota,
        prediction.category,
        40,
        location=prediction.location,
        rank=str(prediction.rank),
        interests=prediction.interests or [],
        intelligence_enricher=student_enricher
    )

    # Restore student-specific ordering after
    # the shared forecast engine sorts its output.

    result["results"].sort(key=student_order)

    assert result["production_approved"] is False

    assert result["payment_allowed"] is False

    return result


def student_coverage(db, prediction):

    if not enabled() or not has_explicit_scope(prediction):

        return scoped_coverage(db,prediction)

    try:

        forecast = calculate(
            db,prediction,
            include_career=False
        )

    except ValueError as exc:

        return {
            "coverage_status":"INVALID_DEMO_SELECTION",
            "can_continue":False,
            "matching_programmes":0,
            "is_demo":True,
            "production_approved":False,
            "payment_allowed":False,
            "notice":str(exc)
        }

    usable = [
        row
        for row in forecast["results"]
        if row["historical_observations"]
    ]

    return {
        "coverage_status":(
            "EXPERIMENTAL_CANDIDATE_AVAILABLE"
            if usable
            else "NO_MATCHING_CANDIDATE_EVIDENCE"
        ),
        "matching_programmes":len(usable),
        "can_continue":bool(usable),
        "is_demo":True,
        "production_approved":False,
        "payment_allowed":False,
        "simulated_checkout_only":True,
        "target_year":forecast["target_year"],
        "target_round":forecast["target_round"],
        "location_filter":forecast["location_filter"],
        "budget_filter_applied":
            forecast["budget_filter_applied"],
        "excluded_unknown_fee":
            forecast["excluded_unknown_fee"],
        "excluded_above_budget":
            forecast["excluded_above_budget"]
    }


def build_student_report(db, prediction):

    forecast = calculate(
        db,prediction,
        include_career=True
    )

    rank = Decimal(str(prediction.rank))

    recommendations = []

    for item in forecast["results"]:

        history = sorted(
            item["historical_observations"],
            key=lambda x:(x["year"],x["round"]),
            reverse=True
        )

        if not history:

            continue

        recent = history[0]

        closing_rank = Decimal(
            recent["closing_rank"]
        )

        fit = (
            "historically_within"
            if rank <= closing_rank
            else "near_historical_cutoff"
            if rank <= closing_rank*Decimal("1.15")
            else "historically_above"
        )

        # Never substitute an estimated rank for
        # an observed historical closing rank.

        display_rank = (
            int(closing_rank)
            if closing_rank == int(closing_rank)
            else float(closing_rank)
        )

        identity = [
            prediction.exam,
            prediction.quota,
            item["college_code"],
            item["college"],
            item["branch"],
            item["source_branch_code"]
        ]

        programme_id = hashlib.sha256(
            json.dumps(
                identity,
                ensure_ascii=False,
                separators=(",",":")
            ).encode("utf-8")
        ).hexdigest()

        recommendations.append({
            **item,
            "internal_programme_id":programme_id,
            "category":prediction.category,
            "quota":prediction.quota,
            "branch_code":item["source_branch_code"],
            "closing_rank":display_rank,
            "closing_rank_exact":recent["closing_rank"],
            "year":recent["year"],
            "round":"Round "+str(recent["round"]),
            "fit":fit,
            "source_type":"EXPERIMENTAL_HISTORICAL_CANDIDATE",
            "source_url":None,
            "source_id":recent["sources"][0]["source"],
            "historical_source_references":recent["sources"],
            "history":[
                {
                    "year":row["year"],
                    "round":"Round "+str(row["round"]),
                    "closing_rank":row["closing_rank"],
                    "source_url":None,
                    "sources":row["sources"]
                }
                for row in history
            ],
            "forecast_target_year":forecast["target_year"],
            "forecast_target_round":forecast["target_round"],
            "admission_probability":None
        })

    identifiers = [
        row["internal_programme_id"]
        for row in recommendations
    ]

    assert len(identifiers) == len(set(identifiers))

    return {
        "version":VERSION,
        "is_demo":True,
        "candidate_data":True,
        "preview_only":True,
        "simulated_checkout_only":True,
        "production_approved":False,
        "payment_allowed":False,
        "generated_at":datetime.now(
            timezone.utc
        ).isoformat(),
        "reference_year":int(prediction.evidence_year),
        "student_selection_policy":
            forecast["student_selection_policy"],
        "reference_year_programmes":
            forecast["reference_year_programmes"],
        "excluded_older_only_programmes":
            forecast["excluded_older_only_programmes"],
        "eligible_student_programmes":
            forecast["eligible_student_programmes"],
        "target_year":forecast["target_year"],
        "target_round":forecast["target_round"],
        "as_of_round":0,
        "exam":prediction.exam,
        "category":prediction.category,
        "quota":prediction.quota,
        "coverage_status":(
            "EXPERIMENTAL_CANDIDATE_AVAILABLE"
            if recommendations else "NO_DATA"
        ),
        "source_years":sorted({
            row["year"]
            for item in recommendations
            for row in item["history"]
        },reverse=True),
        "location_filter":forecast["location_filter"],
        "budget_filter_applied":
            forecast["budget_filter_applied"],
        "annual_budget_inr":
            forecast["annual_budget_inr"],
        "career_evidence_status":
            forecast["career_evidence_status"],
        "conflicting_versions":
            forecast["conflicting_versions"],
        "excluded_sources":
            forecast["excluded_sources"],
        "recommendations":recommendations,
        "notice":(
            "DEVELOPMENT ONLY. Historical candidate data "
            "and experimental estimates are not approved "
            "for real admission decisions. No real payment "
            "is permitted. Admission is not guaranteed."
        ),
        "methodology":(
            "Forecast target is the following admission year "
            "for the selected round. Recommendations require "
            "evidence from the selected reference year and round. "
            "Where comparable forecast history is insufficient, "
            "observed closing ranks are used only for historical "
            "comparison. Historical observations "
            "are kept separate from estimates. No target-year "
            "rounds are assumed available. Location uses "
            "cutoff source labels, not verified addresses. "
            "Budget comparisons use available historical "
            "listed fees. Placement and current vacancy "
            "figures remain unknown. Career evidence is "
            "source metadata available at report generation, "
            "not evidence of future employment outcomes."
        )
    }
'''
)


# ==========================================
# 3. Existing prediction and checkout APIs
# ==========================================

name = "backend/app/features/predictions/service.py"

source = read(name)

source = replace(
    source,
    "    if has_explicit_scope(prediction):",
    """    from .student_intelligence import (
        enabled, build_student_report
    )

    if enabled() and has_explicit_scope(prediction):

        return build_student_report(db,prediction)

    if has_explicit_scope(prediction):"""
)

changes[name] = source


name = "backend/app/features/predictions/routes.py"

source = read(name)

source = replace(
    source,
    "    return scoped_coverage(db, body)",
    """    from .student_intelligence import student_coverage

    return student_coverage(db,body)"""
)

changes[name] = source


name = "backend/app/features/payments/routes.py"

source = read(name)

source = replace(
    source,
    "        coverage = scoped_coverage(db, p)",
    """        from app.features.predictions.student_intelligence import (
            student_coverage
        )

        coverage = student_coverage(db,p)"""
)

changes[name] = source


# Permit experimental reports only after an
# explicitly simulated local payment.

name = "backend/app/features/payments/service.py"

source = read(name)

source = replace(
    source,
    '            or result.get("preview_only") is True',
    '''            or (
                result.get("preview_only") is True
                and not (
                    settings.demo
                    and result.get("version") == "unified-student-demo-v1"
                    and result.get("simulated_checkout_only") is True
                    and result.get("production_approved") is False
                    and result.get("payment_allowed") is False
                    and verified_payment.cf_payment_id == "DEMO_PAYMENT"
                    and __import__(
                        "os"
                    ).getenv(
                        "EDUGUIDE_ENABLE_UNIFIED_STUDENT_DEMO"
                    ) == "1"
                )
            )'''
)

changes[name] = source


# ==========================================
# 4. Personalized PDF report renderer
# ==========================================

create(
    "backend/app/features/reports/unified_pdf.py",
    r'''
"""Render an immutable development report snapshot."""

from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import (
    getSampleStyleSheet,
    ParagraphStyle
)
from reportlab.lib import colors

from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    KeepTogether
)


def render_unified_pdf(prediction):

    result = prediction.result

    assert result["version"] == (
        "unified-student-demo-v1"
    )

    assert result["production_approved"] is False

    buffer = BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=42,
        leftMargin=42,
        topMargin=48,
        bottomMargin=52,
        title="EduGuide AI - Experimental Student Report"
    )

    styles = getSampleStyleSheet()

    heading = ParagraphStyle(
        "ProgrammeHeading",
        parent=styles["Heading3"],
        textColor=colors.HexColor("#0a6a45"),
        spaceAfter=7
    )

    body = ParagraphStyle(
        "ProgrammeBody",
        parent=styles["BodyText"],
        fontSize=10,
        leading=14,
        spaceAfter=5,
        splitLongWords=True
    )

    small = ParagraphStyle(
        "Evidence",
        parent=body,
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#43574e")
    )

    story = []


    def paragraph(value, style=body):

        return Paragraph(
            escape(str(value)),style
        )


    story.extend([
        paragraph(
            "EduGuide AI",
            styles["Title"]
        ),
        paragraph(
            "DEVELOPMENT ONLY - Experimental admission guidance",
            heading
        ),
        paragraph(
            "Exam: "+prediction.exam+
            " | Rank: "+str(prediction.rank)+
            " | Category: "+prediction.category+
            " | Quota: "+prediction.quota
        ),
        paragraph(
            "Location: "+prediction.location+
            " | Budget: "+prediction.budget
        ),
        paragraph(
            "Interests: "+
            (
                ", ".join(prediction.interests)
                if prediction.interests
                else "Open to exploring"
            )
        ),
        paragraph(
            "Forecast target: "+
            str(result["target_year"])+
            " Round "+str(result["target_round"])
        ),
        paragraph(result["notice"]),
        paragraph(result["methodology"]),
        Spacer(1,15)
    ])

    for index,item in enumerate(
        result["recommendations"],1
    ):

        estimate = item["experimental_estimate"]

        fee = item.get("fee_evidence")

        lines = [
            paragraph(
                str(index)+". "+item["college"],
                heading
            ),
            paragraph(item["branch"]),
            paragraph(
                "Historical closing rank: "+
                item["closing_rank_exact"]+
                " ("+str(item["year"])+
                " "+item["round"]+")"
            ),
            paragraph(
                "Historical fit: "+
                item["fit"].replace("_"," ")
            ),
            paragraph(
                "Experimental forecast: "+
                (
                    estimate
                    if estimate is not None
                    else "Insufficient comparable history"
                )
            ),
            paragraph(
                "Forecast method: "+
                item["method"].replace("_"," ")
            ),
            paragraph(item["interest_note"]),
            paragraph(
                "Listed annual fee: "+
                (
                    "INR "+str(fee["listed_annual_fee_inr"])+
                    " (published "+str(fee["year"])+
                    "; additional charges possible)"
                    if fee
                    else "Not available"
                )
            ),
            paragraph(
                "Placements and current vacancies: "
                "Not independently verified."
            )
        ]

        story.append(
            KeepTogether(lines)
        )

        for reference in item["historical_source_references"]:

            story.append(
                paragraph(
                    "Historical source: "+
                    reference["source"]+
                    " | "+reference["digest_type"]+
                    ": "+reference["digest"],
                    small
                )
            )

        if fee:

            story.append(
                paragraph(
                    "Fee source: "+fee["source_url"]+
                    " | Page "+str(fee["source_page"]),
                    small
                )
            )

        for evidence in item.get("career_evidence",[]):

            story.extend([
                paragraph(
                    "Career evidence: "+evidence["title"],
                    small
                ),
                paragraph(
                    evidence["provider"]+
                    " | "+evidence["source_date"]+
                    " | "+evidence["source_url"],
                    small
                )
            ])

        story.append(Spacer(1,14))


    def footer(canvas,document):

        canvas.setFont("Helvetica",8)

        canvas.setFillColor(
            colors.HexColor("#43574e")
        )

        canvas.drawString(
            42,32,
            "Experimental report - admission is not guaranteed."
        )

        canvas.drawRightString(
            A4[0]-42,32,
            str(document.page)
        )


    doc.build(
        story,
        onFirstPage=footer,
        onLaterPages=footer
    )

    buffer.seek(0)

    return buffer
'''
)


name = "backend/app/features/reports/routes.py"

source = read(name)

source = replace(
    source,
    "    buf=BytesIO();c=Canvas(buf,pagesize=A4)",
    '''    if (p.result or {}).get("version") == "unified-student-demo-v1":

        from .unified_pdf import render_unified_pdf

        return StreamingResponse(
            render_unified_pdf(p),
            media_type="application/pdf",
            headers={
                "Content-Disposition":
                    f'attachment; filename="eduguide-{prediction_id[:8]}.pdf"',
                "Cache-Control":"private, no-store"
            }
        )

    buf=BytesIO();c=Canvas(buf,pagesize=A4)'''
)

changes[name] = source


# ==========================================
# 5. Extend existing student report interface
# ==========================================

name = "frontend/src/pages/Reports.jsx"

source = read(name)

source = replace(
    source,
    "{result.is_demo&&",
    "{result.is_demo&&!result.candidate_data&&"
)

source = replace(
    source,
    ' <div className="report-metrics">',
    r'''
 {result.candidate_data&&<div className="demo-banner">
   <Info size={18}/>
   <div>
     <strong>Development-only experimental report.</strong>
     <p>Historical candidate records are real-source data
     but are not production-approved. No real payment is permitted.</p>
     <p>Forecast target: {result.target_year} Round {result.target_round}.
     Estimates are not official closing ranks.</p>
   </div>
 </div>}
 <div className="report-metrics">'''
)

source = replace(
    source,
    "key={x.college_code+'-'+x.branch_code}",
    "key={x.programme_id||x.college_code+'-'+x.branch_code}"
)

source = replace(
    source,
    '<div className="college-explain">{x.interest_note}</div>',
    r'''
    <div className="college-explain">{x.interest_note}</div>

    {result.candidate_data&&<div
      style={{marginTop:10,fontSize:13,lineHeight:1.6}}>

      <p><strong>Experimental cutoff estimate:</strong>{' '}
        {x.experimental_estimate==null
          ?'Insufficient comparable history'
          :Number(x.experimental_estimate).toLocaleString('en-IN')}
        {x.experimental_estimate!=null&&
          ` (${x.forecast_target_year}, Round ${x.forecast_target_round})`}
      </p>

      <p><strong>Annual fee reference:</strong>{' '}
        {x.fee_evidence
          ?`INR ${Number(x.fee_evidence.listed_annual_fee_inr).toLocaleString('en-IN')} (${x.fee_evidence.year})`
          :'Not available'}
      </p>

      {x.fee_evidence&&<a
        href={x.fee_evidence.source_url}
        target="_blank"
        rel="noopener noreferrer">
        Published fee source
      </a>}

      <p>Placement figures and current vacancies: not verified.</p>

      {(x.career_evidence||[]).length>0&&
        <details>
          <summary>Related career evidence</summary>
          {(x.career_evidence||[]).map(e=>
            <div key={e.source_url} style={{marginTop:8}}>
              <a href={e.source_url} target="_blank"
                rel="noopener noreferrer">{e.title}</a>
              <p>{e.provider} - {e.source_date}</p>
            </div>
          )}
        </details>
      }

    </div>}'''
)

source = replace(
    source,
    "{tab==='careers'&&<CareerInsights report={report}/>}",
    r'''
 {tab==='careers'&&(result.candidate_data
   ?<section className="method-card">
     <h2>Your saved career evidence</h2>
     <p>Source-linked information captured when this
     report was generated. It is not a career-growth forecast.</p>
     {Array.from(new Map(
       items.flatMap(x=>x.career_evidence||[])
       .map(x=>[x.source_url,x])
     ).values()).map(e=>
       <article key={e.source_url}
         style={{padding:'12px 0',borderBottom:'1px solid #ddd'}}>
         <h3><a href={e.source_url} target="_blank"
           rel="noopener noreferrer">{e.title}</a></h3>
         <p>{e.provider} - {e.source_date}</p>
         <small>{e.domains.join(', ')}</small>
       </article>
     )}
     {!items.some(x=>x.career_evidence?.length)&&
       <p>No fresh matching career evidence was available
       when this report was generated.</p>}
   </section>
   :<CareerInsights report={report}/>)}
'''
)

changes[name] = source


# ==========================================
# 6. Validate sources, backups and manifest
# ==========================================

for name, content in changes.items():

    if name.endswith(".py"):
        compile(content,name,"exec")

    if name in originals:

        assert (root/name).read_bytes() == originals[name]

        backup = out/"backups"/name

        backup.parent.mkdir(
            parents=True,exist_ok=True
        )

        backup.write_bytes(originals[name])

entries = {
    name:{
        "before":(
            sha(originals[name])
            if name in originals else None
        ),
        "after":sha(content.encode("utf-8"))
    }
    for name,content in changes.items()
}

manifest.write_text(
    json.dumps(entries,indent=2),
    encoding="utf-8"
)

written = []

try:

    for name,content in changes.items():

        written.append(name)

        (root/name).write_bytes(
            content.encode("utf-8")
        )

except Exception:

    for name in written:

        if name in originals:

            (root/name).write_bytes(originals[name])

        else:

            (root/name).unlink(missing_ok=True)

    raise

for name in changes:
    print("PATCHED:",name)

print("UNIFIED_STUDENT_REPORT_SOURCE: PASS")
print("REAL_PAYMENT_ENABLED: NO")
print("NEW_DASHBOARDS: NONE")
print("DATABASE_MIGRATION: NONE")
