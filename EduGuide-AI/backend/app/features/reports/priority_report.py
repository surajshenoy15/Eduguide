"""College priority report: a ready-to-use top-10 option list for KCET / COMEDK.

`priority_plan()` turns a paid prediction's recommendations into chance bands
and a balanced top-10 list, ordered the way it should be entered on the
KEA option-entry / COMEDK choice-filling portal (most preferred first).
`render_priority_pdf()` draws it as a branded A4 PDF.
"""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
)

from app.features.legal.content import DISCLAIMER

# ---------- planning ----------

TARGET_BAND = Decimal("0.08")   # cutoff up to 8% above your rank = target
REACH_LIMIT = Decimal("-0.20")  # cutoff more than 20% better than your rank = unrealistic
QUOTA = {"Reach": 3, "Target": 4, "Safer": 3}
PER_COLLEGE = 2

BAND_NOTE = {
    "Reach": "Aim high",
    "Target": "Strong match",
    "Safer": "Backup",
}

SMALL_WORDS = {"OF", "AND", "FOR", "THE", "IN", "AT", "ON"}


def _decimal(value):
    try:
        return Decimal(str(value)) if value is not None else None
    except (InvalidOperation, ValueError):
        return None


KEEP_UPPER = {"IT", "AI", "ML", "AIML", "IOT", "VLSI", "CSE", "ECE", "EEE", "ISE", "B", "TECH"}


def title_case(text):
    words = []
    for i, word in enumerate(text.split()):
        lead = re.match(r"^[(\[-]*", word).group(0)
        tail = re.search(r"[)\],.:;]*$", word[len(lead):]).group(0)
        core = word[len(lead):len(word) - len(tail)]
        upper = core.upper()
        if "." in core or upper in KEEP_UPPER or (len(core) <= 3 and core.isalpha()
                                                 and not re.search(r"[AEIOU]", upper)):
            cased = upper
        elif i and upper in SMALL_WORDS:
            cased = core.lower()
        else:
            cased = core[:1].upper() + core[1:].lower()
        words.append(lead + cased + tail)
    return " ".join(words)


def nice_name(raw):
    """'EAST POINT COLLEGE OF ENGG, BANGALORE #12...' -> 'East Point College of Engg'."""
    text = re.split(r",|\s#|\(AUTONOMOUS|\(A\)", str(raw or ""), maxsplit=1)[0].strip()
    text = re.sub(r"\.(?=[A-Za-z]{3,})", ". ", text)
    text = re.sub(r"\s+(NO\.?|#)\s*\d.*$", "", text, flags=re.I)
    return title_case(text) or str(raw or "")


def split_campus(raw):
    """COMEDK labels like 'BMS INSTITUTE ...-YELAHANKA' -> ('Bms Institute ...', 'Yelahanka')."""
    name = nice_name(raw)
    parts = re.split(r"(?<=[A-Za-z])-(?=[A-Za-z])", name, maxsplit=1)
    if len(parts) == 2 and len(parts[1]) <= 40:
        return parts[0].strip(), title_case(parts[1].replace("-", " "))
    return name, ""


def nice_branch(raw):
    from app.features.predictions.branch_normalization import canonical_branch

    text = canonical_branch(raw) or str(raw or "")
    text = re.sub(r"\s*\(\s*", " (", text).replace("HONOURS - ", "Honours, ")
    return title_case(text).replace("AI and ML", "AI & ML")


def option_cutoff(item):
    """Reference cutoff for a programme: next-year estimate, else latest observed."""
    estimate = _decimal(item.get("experimental_estimate"))
    observed = _decimal(item.get("closing_rank"))
    return (estimate, "estimate") if estimate is not None else (observed, "observed")


def band_for(rank, cutoff):
    if cutoff is None:
        return None
    gap = (cutoff - rank) / max(rank, Decimal(1))
    if gap < REACH_LIMIT:
        return None
    if gap < 0:
        return "Reach"
    if gap < TARGET_BAND:
        return "Target"
    return "Safer"


def priority_plan(prediction):
    result = prediction.result or {}
    rank = Decimal(str(prediction.rank))
    options = []
    for item in result.get("recommendations") or []:
        cutoff, basis = option_cutoff(item)
        band = band_for(rank, cutoff)
        if band is None:
            continue
        options.append({
            "code": item.get("college_code") or "",
            "college": split_campus(item.get("college"))[0],
            "campus": split_campus(item.get("college"))[1],
            "city": item.get("city") or "",
            "branch": nice_branch(item.get("branch")),
            "last_cutoff": _decimal(item.get("closing_rank")),
            "last_year": item.get("year"),
            "estimate": _decimal(item.get("experimental_estimate")),
            "cutoff": cutoff,
            "basis": basis,
            "band": band,
            "years": item.get("historical_year_count") or 1,
        })

    by_band = {band: [o for o in options if o["band"] == band] for band in QUOTA}
    # Reach: the most attainable first. Target / Safer: the most sought-after first.
    by_band["Reach"].sort(key=lambda o: -o["cutoff"])
    by_band["Target"].sort(key=lambda o: o["cutoff"])
    by_band["Safer"].sort(key=lambda o: o["cutoff"])

    picked, per_college = [], {}

    def take(pool, count):
        for option in pool:
            if count <= 0:
                break
            key = option["code"] or option["college"]
            if option in picked or per_college.get(key, 0) >= PER_COLLEGE:
                continue
            picked.append(option)
            per_college[key] = per_college.get(key, 0) + 1
            count -= 1

    for band, count in QUOTA.items():
        take(by_band[band], count)
    for band in ("Target", "Safer", "Reach"):   # fill any shortfall
        take(by_band[band], 10 - len(picked))

    top = sorted(picked, key=lambda o: o["cutoff"])
    for number, option in enumerate(top, 1):
        option["priority"] = number

    rest = sorted((o for o in options if o not in top), key=lambda o: o["cutoff"])
    return {
        "top": top,
        "rest": rest,
        "counts": {band: len(by_band[band]) for band in QUOTA},
        "total": len(options),
    }


# ---------- rendering ----------

GREEN = colors.HexColor("#111111")
GREEN_DARK = colors.HexColor("#000000")
INK = colors.HexColor("#111111")
MUTED = colors.HexColor("#5c5c5c")
LINE = colors.HexColor("#d4d4d4")
SOFT = colors.HexColor("#f5f5f5")
# Black and white: the more solid the cell, the stronger the option. Prints well on any printer.
BAND_COLORS = {
    "Reach": (colors.HexColor("#111111"), colors.HexColor("#ffffff")),
    "Target": (colors.HexColor("#111111"), colors.HexColor("#e4e4e4")),
    "Safer": (colors.HexColor("#ffffff"), colors.HexColor("#1a1a1a")),
    "Long shot": (colors.HexColor("#5c5c5c"), colors.HexColor("#ffffff")),
}

S = {
    "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=INK, spaceAfter=4),
    "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=12.5, leading=16, textColor=INK,
                         spaceBefore=14, spaceAfter=6),
    "body": ParagraphStyle("body", fontName="Helvetica", fontSize=9.2, leading=13.2, textColor=INK),
    "muted": ParagraphStyle("muted", fontName="Helvetica", fontSize=8.2, leading=11.5, textColor=MUTED),
    "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=8.4, leading=10.6, textColor=INK,
                           alignment=TA_LEFT),
    "cellb": ParagraphStyle("cellb", fontName="Helvetica-Bold", fontSize=8.6, leading=10.8, textColor=INK),
    "cellm": ParagraphStyle("cellm", fontName="Helvetica", fontSize=7.4, leading=9.4, textColor=MUTED),
    "head": ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=7.6, leading=9.5,
                           textColor=colors.white),
    "label": ParagraphStyle("label", fontName="Helvetica", fontSize=7.4, leading=9.5, textColor=MUTED),
    "value": ParagraphStyle("value", fontName="Helvetica-Bold", fontSize=10, leading=12.5, textColor=INK),
    "bullet": ParagraphStyle("bullet", fontName="Helvetica", fontSize=9, leading=13, textColor=INK,
                             leftIndent=12, bulletIndent=2, spaceAfter=3),
}


def _p(text, style="cell"):
    return Paragraph(text, S[style])


def _rank(value):
    return f"{int(value):,}" if value is not None else "-"


def _badge(band):
    fg, _ = BAND_COLORS[band]
    return Paragraph(f'<font color="{fg.hexval().replace("0x", "#")}"><b>{band}</b></font>',
                     ParagraphStyle("badge", parent=S["cell"], alignment=1))


def _college_cell(o):
    meta = " · ".join(x for x in (o["code"], o.get("campus"), o["city"]) if x)
    return [_p(f"<b>{escape(o['college'])}</b>", "cell"), _p(escape(meta), "cellm")]


def _cutoff_cells(o):
    last = f"{_rank(o['last_cutoff'])}" + (f" ({o['last_year']})" if o["last_year"] else "")
    est = _rank(o["estimate"]) if o["estimate"] is not None else "n/a"
    return _p(last), _p(est if o["estimate"] is not None else '<font color="#5c5c5c">1 yr data</font>')


def _top_table(top, own_list=False):
    header = [_p(t, "head") for t in ("#", "College", "Branch", "Last cutoff", "Est. cutoff", "Chance", "Done" if own_list else "Your order")]
    rows = [header]
    for o in top:
        last, est = _cutoff_cells(o)
        rows.append([_p(f"<b>{o['priority']}</b>", "cellb"), _college_cell(o), _p(escape(o["branch"])),
                     last, est, _badge(o["band"]), ""])
    widths = [8 * mm, 54 * mm, 45 * mm, 21 * mm, 18 * mm, 17 * mm, 16 * mm]
    table = Table(rows, colWidths=widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), GREEN),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 1), (-1, -1), 0.5, LINE),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
    ]
    for i, o in enumerate(top, 1):
        style.append(("BACKGROUND", (5, i), (5, i), BAND_COLORS[o["band"]][1]))
        if i % 2 == 0:
            style.append(("BACKGROUND", (0, i), (4, i), SOFT))
        # an empty box to write the student's own order
        style.append(("BOX", (6, i), (6, i), 0.8, colors.HexColor("#8a8a8a")))
    table.setStyle(TableStyle(style))
    return table


def _rest_table(rest):
    header = [_p(t, "head") for t in ("College", "Branch", "Last cutoff", "Est. cutoff", "Chance")]
    rows = [header]
    for o in rest:
        last, est = _cutoff_cells(o)
        rows.append([_college_cell(o), _p(escape(o["branch"])), last, est, _badge(o["band"])])
    table = Table(rows, colWidths=[64 * mm, 56 * mm, 22 * mm, 19 * mm, 18 * mm], repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4a4a4a")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
    ]
    for i, o in enumerate(rest, 1):
        style.append(("BACKGROUND", (4, i), (4, i), BAND_COLORS[o["band"]][1]))
    table.setStyle(TableStyle(style))
    return table


def _profile(prediction, result):
    exam = prediction.exam
    location = result.get("location_filter", {}).get("preferred_location") or prediction.location or "Any"
    cells = [
        ("Exam", exam),
        ("Rank", f"{int(prediction.rank):,}"),
        ("Category", prediction.category),
        ("Round", f"Round {prediction.round_no}"),
        ("Branch focus", result.get("selected_branch_label") or nice_branch(result.get("selected_branch")) or "Any"),
        ("Location", "Anywhere in Karnataka" if location in ("Any", "", None) else location),
    ]
    data = [[[_p(label.upper(), "label"), _p(escape(str(value)), "value")] for label, value in cells[:3]],
            [[_p(label.upper(), "label"), _p(escape(str(value)), "value")] for label, value in cells[3:]]]
    table = Table(data, colWidths=[60 * mm] * 3)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), SOFT),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
    ]))
    return table


def _summary(plan):
    cells = []
    for band, text in (("Reach", "ambitious options"), ("Target", "close matches"), ("Safer", "backup options")):
        fg, bg = BAND_COLORS[band]
        cells.append(Paragraph(
            f'<font size="15" color="{fg.hexval().replace("0x", "#")}"><b>{plan["counts"][band]}</b></font>'
            f'<br/><font size="8" color="{fg.hexval().replace("0x", "#")}"><b>{band}</b> · {text}</font>', S["body"]))
    table = Table([cells], colWidths=[60 * mm] * 3)
    style = [("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
             ("LEFTPADDING", (0, 0), (-1, -1), 10), ("BOX", (0, 0), (-1, -1), 0.6, LINE),
             ("INNERGRID", (0, 0), (-1, -1), 0.6, LINE)]
    for i, band in enumerate(("Reach", "Target", "Safer")):
        style.append(("BACKGROUND", (i, 0), (i, 0), BAND_COLORS[band][1]))
    table.setStyle(TableStyle(style))
    return table


def portal_steps(exam, own_list=False):
    portal = "KEA option-entry portal" if exam == "KCET" else "COMEDK choice-filling portal"
    if own_list:
        return [
            f"Enter these on the {portal} in this order, 1 first, and tick <b>Done</b> as you go.",
            "You get the highest choice still open at your rank, so a stretch at the top never costs you a seat lower down. "
            "Keep at least two <b>Safer</b> choices in the list.",
            "Before you lock it, check the official seat matrix, fees and eligibility for your category.",
        ]
    return [
        f"Enter these options on the {portal} in the priority order shown (1 first). "
        "Seats are allotted from the highest-placed option you qualify for, so an ambitious "
        "option at the top never costs you a safer seat lower down.",
        "Want a different order? Write your own number in the <b>Your order</b> column, but keep at "
        "least two <b>Safer</b> options in your final list.",
        "Add more options below these ten if the portal allows: more valid options means fewer "
        "chances of ending a round without a seat.",
        "Before locking, check the official seat matrix, fees and eligibility for your category"
        + (" and the KEA course codes" if exam == "KCET" else "") + ".",
    ]


def describe_option(prediction, item) -> dict:
    """One recommendation as the student sees it, the same on screen, in the PDF and in chat."""
    cutoff, basis = option_cutoff(item)
    college, campus = split_campus(item.get("college"))
    return {
        "code": item.get("college_code") or "", "college": college, "campus": campus, "city": item.get("city") or "",
        "branch": nice_branch(item.get("branch")), "cutoff": cutoff, "basis": basis,
        "last_cutoff": _decimal(item.get("closing_rank")), "last_year": item.get("year"),
        "estimate": _decimal(item.get("experimental_estimate")),
        # The priority plan leaves long shots out; a student may still add one to their own list.
        "band": band_for(Decimal(str(prediction.rank)), cutoff) or "Long shot",
    }


def render_list_pdf(prediction, programme_ids):
    """The student's own list, in their order."""
    from app.features.predictions.shortlist import programme_catalogue

    catalogue = programme_catalogue(prediction)
    chosen = [{**describe_option(prediction, catalogue[i]), "priority": n} for n, i in enumerate(programme_ids, 1)]
    plan = {"top": chosen, "rest": [], "total": len(chosen),
            "counts": {band: sum(o["band"] == band for o in chosen) for band in QUOTA}}
    return render_priority_pdf(prediction, plan=plan, own_list=True)


def render_priority_pdf(prediction, plan=None, own_list=False):
    result = prediction.result or {}
    plan = plan or priority_plan(prediction)
    exam = prediction.exam
    target_year = result.get("target_year") or result.get("forecast_target_year") or ""
    generated = datetime.now().strftime("%d %b %Y")
    report_id = str(prediction.id)[:8].upper()

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
        topMargin=31 * mm, bottomMargin=22 * mm,
        title=f"Namma College {exam} College Priority Report", author="Namma College",
    )
    width, height = A4

    def frame(canvas, doc_):
        canvas.saveState()
        canvas.setFillColor(GREEN)
        canvas.rect(0, height - 24 * mm, width, 24 * mm, fill=1, stroke=0)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 15)
        canvas.drawString(15 * mm, height - 13 * mm, "Namma")
        canvas.setFillColor(colors.HexColor("#bdbdbd"))
        canvas.drawString(15 * mm + canvas.stringWidth("Namma ", "Helvetica-Bold", 15), height - 13 * mm, "College")
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica", 8.5)
        canvas.drawString(15 * mm, height - 19 * mm,
                          f"{exam} {'College List' if own_list else 'College Priority Report'} · {target_year} Round {prediction.round_no}".strip())
        canvas.drawRightString(width - 15 * mm, height - 13 * mm, f"Report {report_id}")
        canvas.drawRightString(width - 15 * mm, height - 19 * mm, f"Generated {generated}")
        canvas.setStrokeColor(LINE)
        canvas.line(15 * mm, 15 * mm, width - 15 * mm, 15 * mm)
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 7)
        canvas.drawString(15 * mm, 10.5 * mm, "Historical guidance only - not an official allotment. "
                                              "Verify with " + ("KEA" if exam == "KCET" else "COMEDK") + ".")
        canvas.drawRightString(width - 15 * mm, 10.5 * mm, f"Page {doc_.page}")
        canvas.restoreState()

    story = [
        _p(f"My {exam} college list" if own_list else f"Your {exam} college priority list", "h1"),
        _p(f"{plan['total']} {'choice' if plan['total'] == 1 else 'choices'}, in the order you arranged them." if own_list else
           "Ten options ranked in the order to enter them during counselling, balanced between "
           "ambitious, close-match and backup choices for your rank.", "muted"),
        Spacer(1, 8),
        _profile(prediction, result),
        Spacer(1, 8),
        *([] if own_list else [_summary(plan)]),
        _p("My choices, in order" if own_list else "Top 10 priority list", "h2"),
    ]

    if plan["top"]:
        story.append(_top_table(plan["top"], own_list))
        story.append(Spacer(1, 5))
        story.append(_p("<b>Reach</b>: closed slightly better than your rank, possible if cutoffs move. "
                        "<b>Target</b>: your rank is within about 8% of the cutoff. "
                        "<b>Safer</b>: cutoff comfortably beyond your rank. Est. cutoff is Namma College's "
                        "estimate from past years; <i>1 yr data</i> means only the last year was available."
                        + (" <b>Long shot</b>: closed well before your rank." if any(o["band"] == "Long shot" for o in plan["top"]) else ""),
                        "muted"))
    else:
        story.append(_p("No programmes matched this rank, category, branch and location. Try widening "
                        "the location or branch choice on Namma College.", "body"))

    story.append(KeepTogether([
        _p("How to use this list", "h2"),
        *[Paragraph(step, S["bullet"], bulletText="•") for step in portal_steps(exam, own_list)],
    ]))

    if plan["rest"]:
        story += [_p(f"More options for your rank ({len(plan['rest'])})", "h2"),
                  _p("Want a longer list? Merge these into your top ten by cutoff, lowest cutoff higher up. "
                     "An option placed below one you already qualify for can never be allotted.", "muted"),
                  Spacer(1, 5), _rest_table(plan["rest"])]

    story += [_p("Important", "h2"), _p(escape(DISCLAIMER), "muted")]
    if result.get("notice"):
        story += [Spacer(1, 4), _p(escape(result["notice"]), "muted")]

    doc.build(story, onFirstPage=frame, onLaterPages=frame)
    buffer.seek(0)
    return buffer
