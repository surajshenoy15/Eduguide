"""Branded transactional emails sent through Brevo."""
from html import escape


def _layout(title: str, body_html: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head><body style="margin:0;background:#f4f4f4;font-family:Inter,Segoe UI,Arial,sans-serif;color:#111111">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f4;padding:32px 12px">
<tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border:1px solid #dcdcdc;border-radius:16px;overflow:hidden">
<tr><td style="background:#111111;padding:20px 28px;color:#ffffff;font-size:20px;font-weight:800;letter-spacing:-.02em">EduGuide <span style="color:#bdbdbd">AI</span></td></tr>
<tr><td style="padding:28px">
<h1 style="margin:0 0 14px;font-size:22px;line-height:1.3">{escape(title)}</h1>
{body_html}
</td></tr>
<tr><td style="padding:18px 28px;border-top:1px solid #ebebeb;color:#6b6b6b;font-size:12px;line-height:1.6">
EduGuide provides historical admission guidance, not guaranteed admission or official seat allotment.
Always verify with KEA / COMEDK.</td></tr>
</table></td></tr></table></body></html>"""


def otp_email(code: str) -> tuple[str, str, str]:
    subject = f"{code} is your EduGuide verification code"
    html = _layout("Verify your email", f"""
<p style="margin:0 0 18px;font-size:15px;line-height:1.6;color:#3d3d3d">Use this code to continue on EduGuide. It expires in 5 minutes.</p>
<div style="font-size:32px;font-weight:800;letter-spacing:10px;text-align:center;background:#f0f0f0;color:#111111;border-radius:12px;padding:18px 0;margin:0 0 18px">{escape(code)}</div>
<p style="margin:0;font-size:13px;color:#6b6b6b">If you didn't request this code, you can safely ignore this email.</p>""")
    text = f"Your EduGuide verification code is {code}. It expires in 5 minutes. If you didn't request it, ignore this email."
    return subject, html, text


BAND_STYLE = {
    "Reach": ("#111111", "#ffffff;border:1px solid #111111"),
    "Target": ("#111111", "#e4e4e4"),
    "Safer": ("#ffffff", "#1a1a1a"),
}


def _chip(band: str) -> str:
    fg, bg = BAND_STYLE.get(band, ("#3d3d3d", "#ebebeb"))
    return (f'<span style="display:inline-block;background:{bg};color:{fg};font-size:11px;font-weight:700;'
            f'padding:3px 9px;border-radius:999px">{escape(band)}</span>')


def report_ready_email(report_url: str, prediction, top: list[dict] | None = None) -> tuple[str, str, str]:
    """Report delivery email; the PDF itself goes as an attachment."""
    exam = str(getattr(prediction, "exam", "") or "")
    rank = getattr(prediction, "rank", None)
    category = str(getattr(prediction, "category", "") or "")
    round_no = getattr(prediction, "round_no", None)
    profile = " · ".join(x for x in (
        exam, f"Rank {int(rank):,}" if rank else "", category, f"Round {round_no}" if round_no else ""
    ) if x)

    picks = ""
    if top:
        rows = "".join(f"""
<tr>
<td style="padding:11px 0;border-bottom:1px solid #ebebeb;width:28px;vertical-align:top;font-size:14px;font-weight:800;color:#111111">{o['priority']}</td>
<td style="padding:11px 8px 11px 0;border-bottom:1px solid #ebebeb;vertical-align:top">
<div style="font-size:14px;font-weight:700;color:#111111;line-height:1.35">{escape(o['college'])}</div>
<div style="font-size:12px;color:#5c5c5c;line-height:1.45;margin-top:2px">{escape(o['branch'])}{' · ' + escape(o['code']) if o.get('code') else ''}</div>
</td>
<td style="padding:11px 0;border-bottom:1px solid #ebebeb;vertical-align:top;text-align:right;white-space:nowrap">{_chip(o['band'])}</td>
</tr>""" for o in top[:3])
        picks = f"""
<p style="margin:22px 0 4px;font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#5c5c5c">Your first three priorities</p>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{rows}</table>
<p style="margin:10px 0 0;font-size:12px;color:#6b6b6b">The full top-10 list, with a column to write your own order, is in the attached PDF.</p>"""

    steps = "".join(
        f'<tr><td style="padding:4px 10px 4px 0;vertical-align:top;color:#111111;font-weight:800;font-size:13px">{i}.</td>'
        f'<td style="padding:4px 0;font-size:13px;line-height:1.55;color:#3d3d3d">{step}</td></tr>'
        for i, step in enumerate((
            "Open the attached PDF and review your top-10 priority list.",
            "Reorder it if you like, keeping at least two <b>Safer</b> options.",
            f"Enter the options in that order on the {'KEA option-entry' if exam == 'KCET' else 'COMEDK choice-filling'} portal before the deadline.",
        ), 1))

    subject = f"Your {exam} college priority report is ready" if exam else "Your EduGuide college report is ready"
    html = _layout("Your college priority report is ready", f"""
<p style="margin:0 0 6px;font-size:15px;line-height:1.6;color:#3d3d3d">Your personalised report is attached as a PDF.
It ranks ten colleges in the order to enter them during counselling.</p>
<p style="margin:0;font-size:13px;color:#5c5c5c"><b style="color:#111111">{escape(profile)}</b></p>
{picks}
<p style="margin:24px 0 8px;font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#5c5c5c">Next steps</p>
<table role="presentation" cellpadding="0" cellspacing="0">{steps}</table>
<p style="margin:24px 0 10px"><a href="{escape(report_url, quote=True)}" style="display:inline-block;background:#111111;color:#ffffff;text-decoration:none;font-weight:700;font-size:14px;padding:13px 22px;border-radius:10px">View report online</a></p>
<p style="margin:0;font-size:12px;color:#6b6b6b">You can reopen it free from <b>My reports</b> after signing in with this email.</p>""")

    lines = [f"Your EduGuide {exam} college priority report is attached as a PDF.", profile, ""]
    for o in (top or [])[:3]:
        lines.append(f"{o['priority']}. {o['college']} - {o['branch']} ({o['band']})")
    lines += ["", f"View it online: {report_url}"]
    return subject, html, "\n".join(lines)


def _button(url: str, label: str) -> str:
    return (f'<p style="margin:22px 0 14px"><a href="{escape(url, quote=True)}" style="display:inline-block;background:#111111;color:#ffffff;'
            f'text-decoration:none;font-weight:700;font-size:14px;padding:13px 22px;border-radius:10px">{escape(label)}</a></p>')


def staff_invite_email(link: str, name: str | None, role: str, hours: int) -> tuple[str, str, str]:
    label = "a super admin" if role == "super_admin" else "an admin"
    subject = "Set up your EduGuide staff account"
    html = _layout("Set up your staff account", f"""
<p style="margin:0 0 10px;font-size:15px;line-height:1.6;color:#3d3d3d">Hello{' ' + escape(name) if name else ''}, you've been added to the EduGuide console as {label}.
Choose a password to sign in.</p>{_button(link, "Choose a password")}
<p style="margin:0;font-size:13px;color:#6b6b6b">The link works once and expires in {hours} hours. If you weren't expecting this, ignore this email.</p>""")
    return subject, html, f"You've been added to the EduGuide console as {label}. Choose a password (works once, expires in {hours} hours): {link}"


def refund_email(amount_inr: float, order_id: str, method: str | None) -> tuple[str, str, str]:
    subject = f"Your refund of Rs {amount_inr:g} is on its way"
    where = f"the {method} account you paid from" if method else "the account you paid from"
    html = _layout("Your refund is on its way", f"""
<p style="margin:0 0 14px;font-size:15px;line-height:1.6;color:#3d3d3d">We've refunded <b>Rs {amount_inr:g}</b> to {escape(where)}.
Banks usually show it within 5 to 7 working days.</p>
<p style="margin:0;font-size:13px;color:#6b6b6b">Order {escape(order_id)}</p>""")
    return subject, html, f"We've refunded Rs {amount_inr:g} to {where}. Banks usually show it within 5 to 7 working days. Order {order_id}."
