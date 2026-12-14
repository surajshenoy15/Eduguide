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

class CashfreeError(Exception):
    """Cashfree answered and said no. `message` is safe to show to staff."""
    def __init__(self, message, status):
        super().__init__(message)
        self.message, self.status = message, status

def _call(method:str,path:str,body:dict|None=None,idempotency_key:str|None=None):
    extra={'x-idempotency-key':idempotency_key} if idempotency_key else {}
    with httpx.Client(timeout=25) as client:
        response=client.request(method,base_url()+path,json=body,headers={**headers(),**extra})
    if 400<=response.status_code<500:
        try: message=response.json().get('message') or 'Cashfree refused the request'
        except ValueError: message='Cashfree refused the request'
        raise CashfreeError(str(message)[:300],response.status_code)
    response.raise_for_status()
    return response.json()

def order_payments(order_id:str):
    """Every attempt on an order: method, bank reference, status, time."""
    data=_call('GET',f'/orders/{order_id}/payments')
    return data if isinstance(data,list) else []

def terminate_order(order_id:str):
    return _call('PATCH',f'/orders/{order_id}',{'order_status':'TERMINATED'})

def create_refund(order_id:str,refund_id:str,amount_paise:int,note:str):
    """Refund to the original payment source. The refund id makes a repeat call safe."""
    return _call('POST',f'/orders/{order_id}/refunds',
                 {'refund_amount':round(amount_paise/100,2),'refund_id':refund_id,'refund_note':note[:100],'refund_speed':'STANDARD'},
                 idempotency_key=refund_id)

def get_refund(order_id:str,refund_id:str):
    return _call('GET',f'/orders/{order_id}/refunds/{refund_id}')

def valid_webhook(raw:bytes,timestamp:str,signature:str):
    if not timestamp or not signature or not settings.cashfree_client_secret:
        return False
    try:
        digest=hmac.new(settings.cashfree_client_secret.encode(),timestamp.encode()+raw,hashlib.sha256).digest()
        return hmac.compare_digest(base64.b64encode(digest).decode(),signature)
    except Exception:
        return False
