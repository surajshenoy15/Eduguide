import base64
import logging
import os
import re
import threading
from app.core.activity import log_event
from pathlib import Path

import httpx
from app.core.config import get_settings

settings = get_settings()
log = logging.getLogger("eduguide.email")


def _save_preview(subject, html, attachments):
    """Demo only: keep the last simulated emails on disk so they can be opened and checked."""
    folder = os.environ.get('EMAIL_PREVIEW_DIR')
    if not folder:
        return
    try:
        out = Path(folder)
        out.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r'[^a-z0-9]+', '-', subject.lower()).strip('-')[:60] or 'email'
        (out / f'{stem}.html').write_text(html, encoding='utf-8')
        for name, raw in attachments or []:
            (out / Path(name).name).write_bytes(raw)
    except OSError:
        pass


def send_email(to: str, subject: str, html: str, text: str | None = None, tags: list[str] | None = None,
               attachments: list[tuple[str, bytes]] | None = None):
    """Send a transactional email through Brevo (simulated in demo mode).

    attachments: (filename, bytes) pairs, e.g. the report PDF.
    """
    # Never store one-time codes in the activity log (OTP subjects contain them).
    logged_subject = re.sub(r'\b\d{4,8}\b', '••••••', subject)
    if settings.email_simulated:
        names = ', '.join(name for name, _ in attachments or []) or 'none'
        print(f'[DEMO EMAIL] recipient={to} subject={subject} attachments={names}')
        log_event('email', 'email_simulated', f'(simulated) {logged_subject}', actor_email=to,
                  details={'to': to, 'subject': logged_subject, 'tags': tags or [], 'attachments': names})
        _save_preview(subject, html, attachments)
        return {'demo': True}
    if not settings.brevo_api_key:
        raise RuntimeError('Brevo API key not configured')
    payload = {
        'sender': {'email': settings.brevo_sender_email, 'name': settings.brevo_sender_name},
        'to': [{'email': to}],
        'subject': subject,
        'htmlContent': html,
    }
    if text:
        payload['textContent'] = text
    if tags:
        payload['tags'] = tags
    if attachments:
        payload['attachment'] = [
            {'name': name, 'content': base64.b64encode(raw).decode('ascii')}
            for name, raw in attachments
        ]
    with httpx.Client(timeout=30 if attachments else 12) as client:
        response = client.post(
            'https://api.brevo.com/v3/smtp/email',
            headers={'api-key': settings.brevo_api_key, 'accept': 'application/json'},
            json=payload,
        )
        if response.status_code >= 400:
            # Brevo explains rejections (unverified sender, no credits, invalid key...) in the body.
            log.warning('Brevo rejected email (%s): %s', response.status_code, response.text[:300])
            log_event('email', 'email_failed', f'Brevo rejected "{logged_subject}" to {to}', level='error', actor_email=to,
                      details={'to': to, 'subject': logged_subject, 'tags': tags or [], 'status': response.status_code,
                               'brevo_response': response.text[:500]})
        response.raise_for_status()
        data = response.json()
        log_event('email', 'email_sent', logged_subject, actor_email=to,
                  details={'to': to, 'subject': logged_subject, 'tags': tags or [], 'message_id': data.get('messageId'),
                           'attachments': [name for name, _ in attachments or []]})
        return data


def send_email_background(to: str, subject: str, html: str, text: str | None = None, tags: list[str] | None = None):
    """Fire-and-forget email that never blocks or fails the request."""
    def run():
        try:
            send_email(to, subject, html, text, tags)
        except Exception as exc:
            log.warning('email delivery failed: %s', type(exc).__name__)
    threading.Thread(target=run, daemon=True).start()
