from .r2_archive import archive_report
from app.core.activity import log_event
from io import BytesIO
from app.core.ranks import formatted_rank
from textwrap import wrap
from app.features.legal.content import DISCLAIMER
from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import StreamingResponse
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.pdfgen.canvas import Canvas
from pydantic import BaseModel,Field
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.models import User,Prediction
from app.core.security import current_user

from .delivery import email_report, report_filename, report_pdf, select_renderer

router=APIRouter(prefix='/reports',tags=['Reports'])


@router.post('/{prediction_id}/email')
def email_pdf_report(prediction_id:str,db:Session=Depends(get_db),user:User=Depends(current_user)):
    """Send the report PDF to the account's registered email."""
    from app.features.predictions.routes import paid_owned_report
    p=paid_owned_report(prediction_id,user,db)
    if not select_renderer(p): raise HTTPException(409,'This report cannot be emailed yet.')
    try:
        email_report(p, user.email, background=False)
    except PermissionError as exc:
        raise HTTPException(429,str(exc))
    except Exception:
        raise HTTPException(502,'We could not send the email right now. Please try again shortly.')
    return {'sent':True,'email':user.email}


class ListPdf(BaseModel):
    programme_ids: list[str] = Field(min_length=1, max_length=20)


@router.post('/{prediction_id}/list-pdf')
def my_list_pdf(prediction_id:str,body:ListPdf,db:Session=Depends(get_db),user:User=Depends(current_user)):
    """The student's own list, in their order, as a PDF."""
    from app.features.predictions.routes import paid_owned_report
    from app.features.predictions.shortlist import programme_catalogue, validate_programme_ids
    from .priority_report import render_list_pdf
    p=paid_owned_report(prediction_id,user,db)
    validate_programme_ids(body.programme_ids,programme_catalogue(p))
    pdf=render_list_pdf(p,body.programme_ids)
    log_event('report','list_pdf_downloaded',f'My list PDF with {len(body.programme_ids)} choices',user=user,resource=p.id)
    return StreamingResponse(pdf,media_type='application/pdf',headers={
        'Content-Disposition':f'attachment; filename="NammaCollege-{p.exam}-my-list.pdf"','Cache-Control':'private, no-store'})


def stamp_disclaimer(canvas, page_width):
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor('#d3e5da'))
    canvas.line(42, 58, page_width - 42, 58)
    canvas.setFont('Helvetica', 7)
    canvas.setFillColor(colors.HexColor('#4d6659'))
    canvas.drawString(42, 46, 'Namma College: historical guidance only; not an official admission or seat allotment decision.')
    canvas.drawString(42, 36, 'Verify eligibility, category, counselling rules and final seats with KEA / COMEDK.')
    canvas.restoreState()

@router.get('/{prediction_id}/pdf')
def pdf_report(prediction_id:str,db:Session=Depends(get_db),user:User=Depends(current_user)):
    from app.features.predictions.routes import paid_owned_report
    p=paid_owned_report(prediction_id,user,db)
    log_event('report', 'pdf_downloaded', f'PDF downloaded for {p.exam} report', user=user, resource=p.id)
    if select_renderer(p):
        return StreamingResponse(
            report_pdf(p),
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{report_filename(p)}"',
                "Cache-Control":"private, no-store"
            }
        )

    buf=BytesIO();c=Canvas(buf,pagesize=A4)
    w,h=A4
    c.setFillColor(colors.HexColor('#0a6a45'));c.rect(0,h-104,w,104,fill=1,stroke=0)
    c.setFillColor(colors.white);c.setFont('Helvetica-Bold',22);c.drawString(42,h-56,'Namma College | Your admission guide')
    c.setFont('Helvetica',10);c.drawString(42,h-77,'Historical cutoff explorer - not an admission guarantee')
    y=h-134;c.setFillColor(colors.HexColor('#15251e'));c.setFont('Helvetica-Bold',12)
    c.drawString(42,y,f'{p.exam}  |  Rank: {formatted_rank(p.rank)}  |  Category: {p.category}');y-=28
    r=p.result or {}
    if r.get('is_demo'):
        c.setFillColor(colors.HexColor('#b45309'));c.drawString(42,y,'DEMO DATA: NOT OFFICIAL COUNSELLING RECORDS');y-=26
    c.setFillColor(colors.HexColor('#15251e'));c.setFont('Helvetica-Bold',11)
    c.drawString(42,y,'College / Programme');c.drawString(405,y,'Historic cutoff');y-=12
    c.setStrokeColor(colors.HexColor('#d3e5da'));c.line(42,y,w-42,y);y-=20
    for i,item in enumerate(r.get('recommendations',[])[:24],1):
        if y<104:
            stamp_disclaimer(c,w);c.showPage();y=h-48
        c.setFillColor(colors.HexColor('#15251e'));c.setFont('Helvetica-Bold',9)
        c.drawString(42,y,f'{i}. {item["college"][:54]}');c.setFont('Helvetica',9)
        c.drawRightString(w-42,y,f'{formatted_rank(item["closing_rank"])} ({item["year"]})');y-=14
        c.drawString(59,y,f'{item["branch"][:75]} / {item["fit"].replace("_"," ")}');y-=24
    if not r.get('recommendations'):
        c.setFont('Helvetica',10);c.drawString(42,y,'No matching verified cutoffs were available.')
    stamp_disclaimer(c,w)
    c.showPage()
    c.setFont('Helvetica-Bold', 16)
    c.setFillColor(colors.HexColor('#0a6a45'))
    c.drawString(42,h-70,'Important Admission Disclaimer')
    c.setFillColor(colors.HexColor('#15251e'))
    text = c.beginText(42,h-100)
    text.setFont('Helvetica',10)
    text.setLeading(17)
    for line in wrap(DISCLAIMER, width=93):
        text.textLine(line)
    c.drawText(text)
    stamp_disclaimer(c,w)
    c.save();buf.seek(0)
    return StreamingResponse(
        archive_report(
            p, lambda: buf, pdf_report
        ),media_type='application/pdf',headers={'Content-Disposition':f'attachment; filename="eduguide-{prediction_id[:8]}.pdf"','Cache-Control':'private, no-store'})
