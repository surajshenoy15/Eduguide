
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
        "unified-student-demo-v2"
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
        title="Namma College - Personalized Admission Report"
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
            "Namma College",
            styles["Title"]
        ),
        paragraph(
            "Real historical admission evidence - release review pending",
            heading
        ),
        paragraph(
            "Exam: "+prediction.exam+
            " | Rank: "+str(prediction.rank)+
            " | Category: "+prediction.category+
            " | Quota: "+prediction.quota
        ),
        paragraph(
            "Preferred branch: "+result["selected_branch"]
        ),
        paragraph(
            (
                "Historical comparison through: "+
                str(result["reference_year"])+
                " Round "+str(result["target_round"])
            )
            if result.get("historical_only")
            else (
                "Forecast target: "+
                str(result["target_year"])+
                " Round "+str(result["target_round"])
            )
        ),
        paragraph(result["notice"]),
        paragraph(result["methodology"]),
        Spacer(1,15)
    ])

    for index,item in enumerate(
        result["recommendations"],1
    ):

        estimate = item["experimental_estimate"]


        lines = [
            paragraph(
                str(index)+". "+item["college"],
                heading
            ),
            paragraph(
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
            ),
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
                    else (
                        "Unavailable for historical category"
                        if result.get("historical_only")
                        else "Insufficient comparable history"
                    )
                )
            ),
            paragraph(
                "Forecast method: "+
                item["method"].replace("_"," ")
            ),
            paragraph(item["interest_note"]),
            paragraph(
                "Placements and current vacancies: "
                "Not independently verified."
            )
        ]

        seats = item.get("seat_evidence")

        if seats:
            lines.append(
                paragraph(
                    "Historical seat intake: "+
                    str(seats["total_seats"])+
                    " (published "+str(seats["year"])+
                    "; not current vacancies)"
                )
            )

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
