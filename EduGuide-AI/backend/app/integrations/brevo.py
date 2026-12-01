import httpx
from app.core.config import get_settings

settings = get_settings()

def send_email(to: str, subject: str, html: str):
    if settings.email_simulated:
        print(f'[DEMO EMAIL] recipient={to} subject={subject}')
        return {'demo': True}
    if not settings.brevo_api_key:
        raise RuntimeError('Brevo API key not configured')
    with httpx.Client(timeout=12) as client:
        response = client.post('https://api.brevo.com/v3/smtp/email', headers={'api-key':settings.brevo_api_key,'accept':'application/json'}, json={'sender':{'email':settings.brevo_sender_email,'name':settings.brevo_sender_name},'to':[{'email':to}],'subject':subject,'htmlContent':html})
        response.raise_for_status()
        return response.json()
