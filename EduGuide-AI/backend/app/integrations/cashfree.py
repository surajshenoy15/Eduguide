import base64
import hmac
import hashlib
import httpx
from app.core.config import get_settings

settings=get_settings()

def base_url():
    return 'https://api.cashfree.com/pg' if settings.cashfree_environment=='production' else 'https://sandbox.cashfree.com/pg'

def headers():
    return {'x-client-id':settings.cashfree_client_id,'x-client-secret':settings.cashfree_client_secret,'x-api-version':settings.cashfree_api_version,'Content-Type':'application/json'}

def create_order(order_id:str,user_email:str,amount_paise:int,phone:str):
    payload={'order_id':order_id,'order_amount':round(amount_paise/100,2),'order_currency':'INR',
             'customer_details':{'customer_id':order_id,'customer_email':user_email,'customer_phone':phone},
             'order_meta':{'return_url':f'{settings.frontend_url}/payment-return?order_id={{order_id}}',
                           'notify_url':f'{settings.public_api_url}/api/v1/payments/webhook'}}
    with httpx.Client(timeout=20) as client:
        response=client.post(base_url()+'/orders',json=payload,headers=headers())
        response.raise_for_status()
        return response.json()

def get_order(order_id:str):
    with httpx.Client(timeout=20) as client:
        response=client.get(base_url()+'/orders/'+order_id,headers=headers())
        response.raise_for_status()
        return response.json()

def valid_webhook(raw:bytes,timestamp:str,signature:str):
    if not timestamp or not signature or not settings.cashfree_client_secret:
        return False
    try:
        digest=hmac.new(settings.cashfree_client_secret.encode(),timestamp.encode()+raw,hashlib.sha256).digest()
        return hmac.compare_digest(base64.b64encode(digest).decode(),signature)
    except Exception:
        return False
