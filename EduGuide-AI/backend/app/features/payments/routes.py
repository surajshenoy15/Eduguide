import json
import uuid
from app.core.activity import log_event
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field
from app.core.config import get_settings
from app.core.database import get_db
from app.core.models import Payment, Prediction, User
from app.core.security import current_user
from app.core.otp_store import throttle
from app.core.pricing import price_paise
from app.integrations import cashfree
from .trail import capture_gateway_details, record
from .refunds import apply_provider_refund
from .service import (
    finalize_paid,
    retry_paid_report,
    locked_prediction,
    REPORT_PENDING
)
from app.features.predictions.service import has_verified_coverage
from app.features.legal.routes import assert_checkout_consent
from app.core.production_release import require_production_release
from app.features.predictions.scoped_engine import (
    has_explicit_scope, scoped_coverage
)

router=APIRouter(prefix='/payments',tags=['Payments'])
settings=get_settings()

def payment_out(p:Payment):
    return {'order_id':p.order_id,'prediction_id':p.prediction_id,'status':p.status,'amount_inr':p.amount_paise/100}

class OrderInput(BaseModel):
    # Nothing else is accepted: the price always comes from the server.
    model_config = {'extra': 'forbid'}
    prediction_id: str = Field(max_length=40)
    phone: str = Field(default='', max_length=15)


def require_checkout_available(user: User):
    if settings.payment_simulated and not settings.local_site:
        allowed = (
            settings.demo
            and bool(settings.hosted_test_payment_email.strip())
            and user.email.lower() ==
            settings.hosted_test_payment_email.strip().lower()
        )

        if not allowed:
            raise HTTPException(
                503,
                'Payments are not set up on this site yet.'
            )

@router.post('/create-order')
def create_order(body:OrderInput,db:Session=Depends(get_db),user:User=Depends(current_user)):
    require_checkout_available(user)
    if not throttle('order:'+user.id,20,600):
        raise HTTPException(429,'Too many checkout attempts. Try again in 10 minutes.')
    pred_id=body.prediction_id
    payer_phone = body.phone
    if not settings.payment_simulated and (len(payer_phone)!=10 or not payer_phone.isdigit()):
        raise HTTPException(422,'A valid 10-digit mobile number is required for Cashfree checkout')
    p=db.get(Prediction,pred_id)
    if not p or p.user_id!=user.id:
        raise HTTPException(404,'Prediction request not found')
    if p.status=='paid':
        raise HTTPException(409,'This report is already paid. Open My reports.')
    if settings.real_staging:

        from app.features.predictions.automatic_scope import (
            selected_branch
        )

        if selected_branch(p) is None:
            raise HTTPException(
                409, "Use the current admission request form"
            )

    else:
        require_production_release(settings)

    p = locked_prediction(db,p.id)

    if not p or p.user_id != user.id:

        raise HTTPException(404,"Prediction request not found")

    already_paid = db.scalar(
        select(Payment)
        .where(
            Payment.prediction_id == p.id,
            Payment.status.in_(("PAID", "REFUNDED"))
        )
        .limit(1)
    )

    if p.status == "refunded" or (already_paid and already_paid.status == "REFUNDED"):
        raise HTTPException(409, "This report was refunded. Start a new one to buy again.")

    if p.status in {"paid",REPORT_PENDING} or already_paid:

        raise HTTPException(
            409,
            "Payment already received. Open My reports to retrieve your report."
        )

    if has_explicit_scope(p):
        from app.features.predictions.student_intelligence import (
            student_coverage
        )

        coverage = student_coverage(db,p)
        if not coverage["can_continue"]:
            raise HTTPException(
                409, "No usable coverage for the selected year, round, quota and category."
            )
    assert_checkout_consent(db,p,user)
    if not settings.test_payments and not has_verified_coverage(db,p.exam,p.category):
        raise HTTPException(409,'No independently reviewed historical records match this exam and category. Payment is unavailable.')
    existing=db.scalar(select(Payment).where(Payment.prediction_id==p.id,Payment.status=='PENDING').order_by(Payment.created_at.desc()))
    amount_paise = price_paise(db)
    if existing and existing.amount_paise != amount_paise:
        # The price changed since this checkout was opened. Close the old order so the student pays
        # today's price, and only once.
        if not settings.payment_simulated:
            try:
                cashfree.terminate_order(existing.order_id)
            except Exception:
                raise HTTPException(409, "Your earlier checkout is still open. Wait a few minutes and try again.")
        existing.status = 'CLOSED'
        record(db, existing, 'order_closed', source='system', user=user, status='CLOSED',
               message=f'Price changed from Rs {existing.amount_paise/100:g} to Rs {amount_paise/100:g} before payment')
        db.commit()
        existing = None
    if existing and settings.payment_simulated:
        return {**payment_out(existing),'demo':True}
    if existing and not settings.payment_simulated and existing.payment_session_id:
        return {**payment_out(existing),'payment_session_id':existing.payment_session_id,
                'cashfree_mode':settings.cashfree_environment,'demo':False}
    if existing:

        # A provider order may exist even if the
        # original network response was interrupted.

        raise HTTPException(
            409,
            "An existing checkout requires payment reconciliation. Do not pay again."
        )
    order_id='egu_'+uuid.uuid4().hex[:24]
    payment=Payment(prediction_id=p.id,user_id=user.id,order_id=order_id,amount_paise=amount_paise,payer_phone=payer_phone or None)
    db.add(payment);db.flush()
    record(db, payment, 'order_created', source='student', user=user, status='PENDING',
           message=f'Checkout opened for Rs {amount_paise/100:g}',
           data={'exam': p.exam, 'rank': str(p.rank), 'category': p.category, 'round': p.round_no,
                 'gateway': 'simulated' if settings.payment_simulated else f'cashfree-{settings.cashfree_environment}'})
    db.commit()
    log_event('payment', 'order_created', f'Checkout started: {order_id} for Rs {payment.amount_paise/100:g}',
              user=user, resource=order_id, details={'prediction_id': p.id, 'amount_inr': payment.amount_paise/100,
                                                     'simulated': settings.payment_simulated})
    if settings.payment_simulated:
        return {**payment_out(payment),'demo':True}
    try:
        remote=cashfree.create_order(order_id,user.email,amount_paise,payer_phone)
        session=remote.get('payment_session_id')
        if not session:
            raise ValueError('Missing session ID from Cashfree')
    except Exception:
        # A timeout does not establish that the
        # provider failed to create the order.

        db.rollback()
        record(db, payment, 'checkout_failed', source='cashfree', user=user, message='Cashfree did not open a checkout')
        db.commit()
        log_event('payment', 'checkout_failed', f'Cashfree could not create order {order_id}', level='error',
                  user=user, resource=order_id)
        raise HTTPException(502,'Unable to start checkout. Please try again.')
    payment.payment_session_id=session
    payment.gateway={'cf_order_id':remote.get('cf_order_id'),'order_expiry_time':remote.get('order_expiry_time')}
    record(db, payment, 'checkout_ready', source='cashfree', user=user, status=remote.get('order_status'),
           message='Cashfree opened the payment page', data={'cf_order_id': remote.get('cf_order_id')})
    db.commit()
    return {**payment_out(payment),'payment_session_id':session,'cashfree_mode':settings.cashfree_environment,'demo':False}

@router.post('/demo/confirm/{order_id}')
def confirm_demo(order_id:str,db:Session=Depends(get_db),user:User=Depends(current_user)):
    require_checkout_available(user)
    if not settings.payment_simulated:
        raise HTTPException(404,'Not available')
    payment=db.scalar(select(Payment).where(Payment.order_id==order_id,Payment.user_id==user.id))
    if not payment:
        raise HTTPException(404,'Order not found')
    if settings.real_staging:

        from app.features.predictions.automatic_scope import (
            selected_branch
        )

        prediction = db.get(
            Prediction, payment.prediction_id
        )

        if not prediction or selected_branch(prediction) is None:
            raise HTTPException(
                409, "Invalid staging admission request"
            )

    finalize_paid(db,payment,'DEMO_PAYMENT')
    return {
        **payment_out(payment),
        "report_status":db.get(
            Prediction,payment.prediction_id
        ).status
    }

@router.post('/verify/{order_id}')
def verify_order(order_id:str,db:Session=Depends(get_db),user:User=Depends(current_user)):
    if not throttle('verify-order:'+user.id,60,600):
        raise HTTPException(429,'Too many checks. Try again in a few minutes.')
    payment=db.scalar(select(Payment).where(Payment.order_id==order_id,Payment.user_id==user.id))
    if not payment:
        raise HTTPException(404,'Order not found')
    if payment.status!='PAID' and not settings.payment_simulated:
        try: remote=cashfree.get_order(order_id)
        except Exception: raise HTTPException(502,'Payment provider unavailable. Please retry.')
        if remote.get('order_status')=='PAID' and remote.get('order_currency')=='INR' and round(float(remote.get('order_amount',0))*100)==payment.amount_paise:
            finalize_paid(db,payment)
            capture_gateway_details(db,payment)
        else:
            record(db, payment, 'status_checked', source='student', user=user, status=remote.get('order_status'),
                   message='Student returned from checkout; payment not confirmed yet')
            db.commit()
    return {
        **payment_out(payment),
        "report_status":db.get(
            Prediction,payment.prediction_id
        ).status
    }

@router.post('/webhook')
async def cashfree_webhook(request:Request, db:Session=Depends(get_db)):
    if settings.payment_simulated:
        raise HTTPException(404,'Webhook disabled in local demo mode')
    raw=await request.body()
    if not cashfree.valid_webhook(raw,request.headers.get('x-webhook-timestamp',''),request.headers.get('x-webhook-signature','')):
        raise HTTPException(401,'Invalid webhook signature')
    try: event=json.loads(raw)
    except ValueError: raise HTTPException(400,'Malformed webhook')
    data=event.get('data') or {}
    if event.get('type')=='REFUND_STATUS_WEBHOOK':
        apply_provider_refund(db,data.get('refund') or {},source='cashfree')
        return {'acknowledged':True}
    order=data.get('order') or {}
    payment_data=data.get('payment') or {}
    order_id=order.get('order_id')
    payment=db.scalar(select(Payment).where(Payment.order_id==order_id))
    if not payment:
        return {'acknowledged':True}
    if event.get('type')!='PAYMENT_SUCCESS_WEBHOOK':
        if event.get('type') in ('PAYMENT_FAILED_WEBHOOK','PAYMENT_USER_DROPPED_WEBHOOK'):
            failed=event['type']=='PAYMENT_FAILED_WEBHOOK'
            reason=(data.get('error_details') or {}).get('error_description') or payment_data.get('payment_message') or ''
            record(db, payment, 'payment_failed' if failed else 'payment_abandoned', source='cashfree',
                   status=payment_data.get('payment_status'), message=(reason or ('Payment failed' if failed else 'Student left the payment page'))[:300],
                   data=payment_data)
            db.commit()
        return {'acknowledged':True}
    if (payment_data.get('payment_status')=='SUCCESS' and order.get('order_currency')=='INR'
          and round(float(order.get('order_amount',0))*100)==payment.amount_paise):
        finalize_paid(db,payment,str(payment_data.get('cf_payment_id','')))
        capture_gateway_details(db,payment,payment_data)
    return {'acknowledged':True}


@router.post("/retry-report/{prediction_id}")
def retry_report(
    prediction_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_user)
):

    if user.role != "student":

        raise HTTPException(403,"Student account required")

    prediction = db.get(
        Prediction,prediction_id
    )

    if (
        not prediction
        or prediction.user_id != user.id
    ):

        raise HTTPException(404,"Prediction not found")

    status = retry_paid_report(
        db,prediction_id
    )

    return {
        "prediction_id":prediction_id,
        "report_status":status,
        "payment_required":False
    }
