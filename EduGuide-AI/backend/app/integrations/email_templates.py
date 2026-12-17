"""Branded transactional emails sent through Brevo.

One layout for every email: plain black and white, tables only (works in Gmail, Outlook and Apple Mail),
a hidden preview line, and a footer that says why the email was sent."""
from html import escape
from urllib.parse import urlparse

from app.core.config import get_settings

INK, MUTED, LINE, SOFT = "#111111", "#5c5c5c", "#e6e6e6", "#f5f5f5"
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,Roboto,Arial,sans-serif"


def _site() -> str:
    return get_settings().frontend_url.rstrip("/")


def _layout(title: str, body_html: str, *, preview: str, reason: str) -> str:
    site = _site()
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light only"><title>{escape(title)}</title></head>
<body style="margin:0;padding:0;background:{SOFT};font-family:{FONT};color:{INK};-webkit-font-smoothing:antialiased">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{escape(preview)}&#8199;&#65279;&#847;&#8199;&#65279;&#847;&#8199;&#65279;&#847;</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{SOFT}"><tr><td align="center" style="padding:32px 14px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px">
<tr><td style="padding:0 4px 18px">
  <table role="presentation" cellpadding="0" cellspacing="0"><tr>
    <td style="width:30px;height:30px;background:{INK};border-radius:8px;color:#ffffff;font-size:14px;font-weight:800;text-align:center;vertical-align:middle">N</td>
    <td style="padding-left:10px;font-size:17px;font-weight:700;letter-spacing:-.01em;color:{INK}">Namma <span style="color:#8a8a8a">College</span></td>
  </tr></table>
</td></tr>
<tr><td style="background:#ffffff;border:1px solid {LINE};border-radius:16px;padding:32px 32px 28px">
  <h1 style="margin:0 0 12px;font-size:22px;line-height:1.3;font-weight:700;letter-spacing:-.01em;color:{INK}">{escape(title)}</h1>
  {body_html}
</td></tr>
<tr><td style="padding:20px 6px 0;font-size:12px;line-height:1.6;color:#7a7a7a">
  {escape(reason)}<br>
  Namma College gives estimates from past closing ranks, not guaranteed admission. Only KEA and COMEDK allot seats.<br>
  <a href="{site}/legal/terms" style="color:#7a7a7a;text-decoration:underline">Terms</a> &nbsp;·&nbsp;
  <a href="{site}/legal/privacy" style="color:#7a7a7a;text-decoration:underline">Privacy</a> &nbsp;·&nbsp;
  <a href="{site}" style="color:#7a7a7a;text-decoration:underline">{escape(urlparse(site).netloc or site)}</a>
</td></tr>
</table></td></tr></table></body></html>"""


def _p(text: str, *, size: int = 15, color: str = "#333333", margin: str = "0 0 16px") -> str:
    return f'<p style="margin:{margin};font-size:{size}px;line-height:1.6;color:{color}">{text}</p>'


def _button(url: str, label: str, *, ghost: bool = False) -> str:
    style = (f"background:#ffffff;color:{INK};border:1px solid {INK}" if ghost else f"background:{INK};color:#ffffff;border:1px solid {INK}")
    return (f'<a href="{escape(url, quote=True)}" style="display:inline-block;{style};text-decoration:none;font-weight:600;'
            f'font-size:14px;line-height:1;padding:13px 20px;border-radius:999px">{escape(label)}</a>')


def _label(text: str) -> str:
    return (f'<p style="margin:24px 0 8px;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;'
            f'color:{MUTED}">{escape(text)}</p>')


# ---------------------------------------------------------------- sign-in code

def otp_email(code: str) -> tuple[str, str, str]:
    code = str(code)
    spaced = " ".join(code)
    copy_url = f"{_site()}/code#{code}"          # the part after # never reaches any server
    subject = f"{code} is your Namma College sign-in code"
    html = _layout("Your sign-in code", f"""
{_p("Enter this code on Namma College to continue. It works once and expires in <b>5 minutes</b>.")}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:4px 0 18px"><tr>
<td align="center" style="background:{SOFT};border:1px solid {LINE};border-radius:14px;padding:22px 12px">
  <div style="font-family:'SF Mono',Menlo,Consolas,monospace;font-size:34px;font-weight:700;letter-spacing:8px;color:{INK};-webkit-user-select:all;user-select:all">{escape(spaced)}</div>
  <div style="margin-top:16px">{_button(copy_url, "Copy code")}</div>
</td></tr></table>
{_p("On a phone you can also press and hold the code to copy it.", size=13, color=MUTED)}
{_p("Didn't ask for this? You can ignore this email. Nobody can sign in without the code, and we will never ask you for it by phone or chat.", size=13, color=MUTED, margin="0")}""",
        preview=f"{code} is your code. It expires in 5 minutes.",
        reason="You received this because someone entered this email address to sign in to Namma College.")
    text = (f"Your Namma College sign-in code is {code}\n\nIt works once and expires in 5 minutes.\n"
            f"Copy it: {copy_url}\n\nDidn't ask for this? Ignore this email. We will never ask you for the code.")
    return subject, html, text


# ---------------------------------------------------------------- report ready

BAND_STYLE = {
    "Safer": ("#ffffff", INK, INK),
    "Target": (INK, "#e9e9e9", "#e9e9e9"),
    "Reach": (INK, "#ffffff", INK),
}


def _chip(band: str) -> str:
    fg, bg, border = BAND_STYLE.get(band, ("#3d3d3d", "#ebebeb", "#ebebeb"))
    return (f'<span style="display:inline-block;background:{bg};color:{fg};border:1px solid {border};font-size:11px;font-weight:700;'
            f'padding:3px 9px;border-radius:999px">{escape(band)}</span>')


def report_ready_email(report_url: str, prediction, top: list[dict] | None = None) -> tuple[str, str, str]:
    """Report delivery email; the PDF itself goes as an attachment."""
    exam = str(getattr(prediction, "exam", "") or "")
    rank = getattr(prediction, "rank", None)
    category = str(getattr(prediction, "category", "") or "")
    round_no = getattr(prediction, "round_no", None)
    facts = [(k, v) for k, v in (("Exam", exam), ("Rank", f"{int(rank):,}" if rank else ""),
                                 ("Category", category), ("Round", f"Round {round_no}" if round_no else "")) if v]
    profile = " · ".join(v if k != "Rank" else f"Rank {v}" for k, v in facts)
    facts_html = "".join(
        f'<td style="padding:12px 14px;border-right:1px solid {LINE}"><div style="font-size:11px;color:{MUTED}">{escape(k)}</div>'
        f'<div style="font-size:15px;font-weight:700;color:{INK};margin-top:2px">{escape(v)}</div></td>' for k, v in facts)

    picks = ""
    if top:
        rows = "".join(f"""
<tr>
<td style="padding:12px 0;border-top:1px solid {LINE};width:30px;vertical-align:top;font-size:14px;font-weight:700;color:{INK}">{o['priority']}</td>
<td style="padding:12px 10px 12px 0;border-top:1px solid {LINE};vertical-align:top">
<div style="font-size:14px;font-weight:600;color:{INK};line-height:1.4">{escape(o['college'])}</div>
<div style="font-size:12.5px;color:{MUTED};line-height:1.45;margin-top:2px">{escape(o['branch'])}{' · ' + escape(o['code']) if o.get('code') else ''}</div>
</td>
<td style="padding:12px 0;border-top:1px solid {LINE};vertical-align:top;text-align:right;white-space:nowrap">{_chip(o['band'])}</td>
</tr>""" for o in top[:3])
        picks = f"""{_label("Your first three choices")}
<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{rows}</table>
{_p("The full top 10, with space to write your own order, is in the attached PDF.", size=13, color=MUTED, margin="8px 0 0")}"""

    portal = "KEA option entry" if exam == "KCET" else "COMEDK choice filling" if exam == "COMEDK" else "official counselling"
    steps = "".join(
        f'<tr><td style="padding:5px 12px 5px 0;vertical-align:top;font-size:13px;font-weight:700;color:{INK}">{i}</td>'
        f'<td style="padding:5px 0;font-size:14px;line-height:1.55;color:#333333">{step}</td></tr>'
        for i, step in enumerate((
            "Open the PDF and check the order. Move colleges up or down to suit you.",
            "Keep at least two <b>Safer</b> colleges near the end of your list.",
            f"Enter your choices in that order on the {portal} portal before the deadline.",
        ), 1))

    subject = f"Your {exam} college report is ready" if exam else "Your Namma College report is ready"
    html = _layout("Your college report is ready", f"""
{_p("Here is your report, attached as a PDF. It lists the colleges your rank can reach, in a sensible order for option entry.")}
<table role="presentation" cellpadding="0" cellspacing="0" style="border:1px solid {LINE};border-radius:12px;border-collapse:separate;overflow:hidden"><tr>{facts_html}</tr></table>
{picks}
{_label("What to do next")}
<table role="presentation" cellpadding="0" cellspacing="0">{steps}</table>
<div style="margin:26px 0 10px">{_button(report_url, "Open my report")}</div>
{_p("You can open it again any time from <b>My reports</b>, signed in with this email.", size=13, color=MUTED, margin="0")}""",
        preview=f"{profile}. Your top choices and the full PDF are inside." if profile else "Your top choices and the full PDF are inside.",
        reason="You received this because you bought a college report on Namma College.")

    lines = [f"Your Namma College {exam} college report is attached as a PDF.", profile, ""]
    for o in (top or [])[:3]:
        lines.append(f"{o['priority']}. {o['college']} - {o['branch']} ({o['band']})")
    lines += ["", f"Open it online: {report_url}"]
    return subject, html, "\n".join(lines)


# ---------------------------------------------------------------- staff and refunds

def staff_invite_email(link: str, name: str | None, role: str, hours: int) -> tuple[str, str, str]:
    label = "a super admin" if role == "super_admin" else "an admin"
    subject = "Set up your Namma College staff account"
    html = _layout("Set up your staff account", f"""
{_p(f"Hello{' ' + escape(name) if name else ''}, you've been added to the Namma College console as <b>{label}</b>. Choose a password to sign in.")}
<div style="margin:6px 0 18px">{_button(link, "Choose a password")}</div>
{_p(f"The link works once and expires in {hours} hours. If you weren't expecting this, ignore this email.", size=13, color=MUTED, margin="0")}""",
        preview=f"You've been added as {label}. The link expires in {hours} hours.",
        reason="You received this because a Namma College super admin added you to the staff console.")
    return subject, html, f"You've been added to the Namma College console as {label}. Choose a password (works once, expires in {hours} hours): {link}"


def refund_email(amount_inr: float, order_id: str, method: str | None) -> tuple[str, str, str]:
    subject = f"Your refund of Rs {amount_inr:g} is on its way"
    where = f"the {method} account you paid from" if method else "the account you paid from"
    html = _layout("Your refund is on its way", f"""
{_p(f"We've refunded <b>Rs {amount_inr:g}</b> to {escape(where)}. Banks usually show it within <b>5 to 7 working days</b>.")}
<table role="presentation" cellpadding="0" cellspacing="0" style="background:{SOFT};border-radius:12px;width:100%"><tr>
<td style="padding:14px 16px;font-size:13px;color:{MUTED}">Order reference<div style="font-size:15px;font-weight:700;color:{INK};margin-top:2px;font-family:'SF Mono',Menlo,Consolas,monospace">{escape(order_id)}</div></td>
</tr></table>
{_p("Keep this reference if you need to ask your bank about the refund.", size=13, color=MUTED, margin="16px 0 0")}""",
        preview=f"Rs {amount_inr:g} back to your account in 5 to 7 working days.",
        reason="You received this because a payment you made on Namma College was refunded.")
    return subject, html, f"We've refunded Rs {amount_inr:g} to {where}. Banks usually show it within 5 to 7 working days. Order {order_id}."
