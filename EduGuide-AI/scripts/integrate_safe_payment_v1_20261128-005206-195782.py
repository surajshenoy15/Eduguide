import sys
import json
import hashlib
from pathlib import Path

root = Path(sys.argv[1])
out = Path(sys.argv[2])
mode = sys.argv[3]

manifest = out/"source-change-manifest.json"


def sha(raw):

    return hashlib.sha256(raw).hexdigest()


if mode == "rollback":

    entries = json.loads(
        manifest.read_text(encoding="utf-8")
    )

    for name, meta in entries.items():

        target = root/name

        assert sha(target.read_bytes()) == meta["after"], (
            "Source changed since patch", name
        )

    for name, meta in entries.items():

        raw = (out/"backups"/name).read_bytes()

        assert sha(raw) == meta["before"]

        (root/name).write_bytes(raw)

    print("SAFE_PAYMENT_SOURCE_ROLLBACK: PASS")

    sys.exit(0)


originals = {}
changes = {}


def read(name):

    originals[name] = (root/name).read_bytes()

    return originals[name].decode(
        "utf-8-sig"
    ).replace("\r\n","\n")


def replace(source, old, new):

    assert source.count(old) == 1, (
        "Source anchor mismatch", old
    )

    return source.replace(old,new)


# ==========================================
# 2. Commit payment before report generation
# ==========================================

name = "backend/app/features/payments/service.py"

old = read(name)

assert "def finalize_paid(" in old
assert "def retry_paid_report(" not in old

changes[name] = r'''
"""Durable payment settlement and retryable report generation."""

import logging

from fastapi import HTTPException
from sqlalchemy import select

from app.core.models import Payment, Prediction

from app.features.predictions.service import generate_result

from app.core.production_release import (
    production_release_blocked
)

from app.core.config import get_settings

settings = get_settings()

logger = logging.getLogger(__name__)

REPORT_PENDING = "paid_pending_report"


def locked_prediction(db, prediction_id):

    return db.scalar(
        select(Prediction)
        .where(Prediction.id == prediction_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )


def retry_paid_report(db, prediction_id):

    prediction = locked_prediction(
        db,prediction_id
    )

    if not prediction:

        raise HTTPException(404,"Prediction not found")

    verified_payment = db.scalar(
        select(Payment)
        .where(
            Payment.prediction_id == prediction.id,
            Payment.user_id == prediction.user_id,
            Payment.status == "PAID"
        )
        .limit(1)
    )

    if not verified_payment:

        raise HTTPException(
            409,"No confirmed payment exists"
        )

    # Purchased reports must never be recomputed
    # or silently overwritten.

    if prediction.status == "paid":

        db.commit()

        return "paid"

    if prediction.status != REPORT_PENDING:

        db.rollback()

        raise HTTPException(
            409,"Unexpected report state"
        )

    if production_release_blocked(settings):

        db.commit()

        return REPORT_PENDING

    try:

        result = generate_result(
            db,prediction
        )

        if (
            not isinstance(result,dict)
            or not result.get("recommendations")
            or result.get("coverage_status")
                == "PRODUCTION_RELEASE_BLOCKED"
            or result.get("preview_only") is True
            or (
                not settings.demo
                and result.get("is_demo") is True
            )
        ):

            db.rollback()

            return REPORT_PENDING

        prediction.result = result
        prediction.status = "paid"

        db.commit()

        return "paid"

    except Exception as exc:

        db.rollback()

        logger.warning(
            "Report generation deferred: %s",
            type(exc).__name__
        )

        return REPORT_PENDING


def finalize_paid(
    db,
    payment: Payment,
    external_payment_id: str | None = None
):

    # All settlement and checkout paths acquire
    # the prediction lock before the payment lock.

    payment_id = payment.id
    prediction_id = payment.prediction_id

    prediction = locked_prediction(
        db,prediction_id
    )

    if not prediction:

        raise HTTPException(
            400,"Unmatched prediction"
        )

    payment = db.scalar(
        select(Payment)
        .where(Payment.id == payment_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )

    if (
        not payment
        or payment.prediction_id != prediction.id
        or payment.user_id != prediction.user_id
        or payment.amount_paise <= 0
    ):

        raise HTTPException(
            400,"Unmatched payment"
        )

    if (
        external_payment_id is not None
        and len(external_payment_id) > 100
    ):

        raise HTTPException(
            400,"Invalid payment reference"
        )

    # The provider-facing route must verify the
    # exact stored order amount before calling us.
    # Never compare an old order to today's price.

    if payment.status != "PAID":

        payment.status = "PAID"

        payment.cf_payment_id = (
            external_payment_id
            or payment.cf_payment_id
        )

    if prediction.status != "paid":

        prediction.status = REPORT_PENDING

    # Financial settlement is durable from here,
    # regardless of any report-generation failure.

    db.commit()

    return retry_paid_report(
        db,prediction_id
    )
'''


# ==========================================
# 3. Protect against another checkout
# ==========================================

name = "backend/app/features/payments/routes.py"

source = read(name)

source = replace(
    source,
    "from .service import finalize_paid",
    """from .service import (
    finalize_paid,
    retry_paid_report,
    locked_prediction,
    REPORT_PENDING
)"""
)

source = replace(
    source,
    "    require_production_release(settings)\n",
    '''    require_production_release(settings)

    p = locked_prediction(db,p.id)

    if not p or p.user_id != user.id:

        raise HTTPException(404,"Prediction request not found")

    already_paid = db.scalar(
        select(Payment)
        .where(
            Payment.prediction_id == p.id,
            Payment.status == "PAID"
        )
        .limit(1)
    )

    if p.status in {"paid",REPORT_PENDING} or already_paid:

        raise HTTPException(
            409,
            "Payment already received. Open My Predictions to retrieve your report."
        )

'''
)

source = replace(
    source,
    """    if existing:
        existing.status='FAILED'""",
    '''    if existing:

        # A provider order may exist even if the
        # original network response was interrupted.

        raise HTTPException(
            409,
            "An existing checkout requires payment reconciliation. Do not pay again."
        )'''
)

source = replace(
    source,
    """        payment.status='FAILED'
        db.commit()""",
    '''        # A timeout does not establish that the
        # provider failed to create the order.

        db.rollback()'''
)

source = replace(
    source,
    """    finalize_paid(db,payment,'DEMO_PAYMENT')
    return payment_out(payment)""",
    """    finalize_paid(db,payment,'DEMO_PAYMENT')
    return {
        **payment_out(payment),
        "report_status":db.get(
            Prediction,payment.prediction_id
        ).status
    }"""
)

source = replace(
    source,
    """            finalize_paid(db,payment)
    return payment_out(payment)""",
    """            finalize_paid(db,payment)
    return {
        **payment_out(payment),
        "report_status":db.get(
            Prediction,payment.prediction_id
        ).status
    }"""
)

source = source.rstrip() + r'''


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
'''

changes[name] = source


# ==========================================
# 4. Correct paid-report access messages
# ==========================================

name = "backend/app/features/predictions/routes.py"

source = read(name)

source = replace(
    source,
    "    if p.status != 'paid':",
    """    if p.status == 'paid_pending_report':
        raise HTTPException(
            409,
            'Payment received. Report pending. Retry from My Predictions.'
        )
    if p.status != 'paid':"""
)

changes[name] = source

name = "backend/app/features/reports/routes.py"

source = read(name)

source = replace(
    source,
    "    if p.status!='paid': raise HTTPException(402,'Payment required')",
    """    if p.status == 'paid_pending_report':
        raise HTTPException(
            409,
            'Payment received. Report pending. No additional payment required.'
        )
    if p.status!='paid': raise HTTPException(402,'Payment required')"""
)

changes[name] = source


# ==========================================
# 5. Existing frontend checkout
# ==========================================

name = "frontend/src/pages/Checkout.jsx"

source = read(name)

source = replace(
    source,
    "await api('/payments/demo/confirm/'+order.order_id",
    "const result=await api('/payments/demo/confirm/'+order.order_id"
)

source = replace(
    source,
    "navigate('/report/'+id)}catch(e)",
    """navigate(result.report_status==='paid'?'/report/'+id:'/my-predictions')}catch(e)"""
)

source = replace(
    source,
    "navigate('/report/'+v.prediction_id,{replace:true})",
    """navigate(v.report_status==='paid'?'/report/'+v.prediction_id:'/my-predictions',{replace:true})"""
)

changes[name] = source


# ==========================================
# 6. Retry from existing My Predictions
# ==========================================

name = "frontend/src/pages/Reports.jsx"

source = read(name)

source = replace(
    source,
    "export function MyPredictions(){",
    "export function MyPredictions(){"
)

anchor = "Every purchased report, always within reach."

assert source.count(anchor) == 1

start = source.index("export function MyPredictions(){")

head = source[:start]
tail = source[start:]

tail = replace(
    tail,
    " return <><Header/>",
    r'''
 const [retrying,setRetrying]=useState(null)

 const retryReport=async(id)=>{
   if(retrying)return
   setRetrying(id)

   try{
     const result=await api(
       '/payments/retry-report/'+encodeURIComponent(id),
       {method:'POST',body:{}}
     )

     if(result.report_status==='paid'){
       notify.success('Your report is ready')
       navigate('/report/'+id)
     }else{
       notify.success('Payment saved. Report is still pending.')
       const refreshed=await api('/predictions')
       setItems(refreshed)
     }
   }catch(e){
     notify.error(e.message)
   }finally{
     setRetrying(null)
   }
 }

 return <><Header/>'''
)

tail = replace(
    tail,
    "x.status==='paid'?'Purchased':'Awaiting payment'",
    """x.status==='paid'?'Purchased':x.status==='paid_pending_report'?'Paid - report pending':'Awaiting payment'"""
)

tail = replace(
    tail,
    """:<Link className="btn btn-outline btn-sm" to={'/checkout/'+x.id}>Complete payment""",
    """:x.status==='paid_pending_report'?<Button loading={retrying===x.id} disabled={!!retrying} onClick={()=>retryReport(x.id)}>Retry report - no charge</Button>:<Link className="btn btn-outline btn-sm" to={'/checkout/'+x.id}>Complete payment"""
)

changes[name] = head+tail


# ==========================================
# 7. Validate and preserve all modifications
# ==========================================

for name,content in changes.items():

    if name.endswith(".py"):

        compile(content,name,"exec")

    assert (root/name).read_bytes() == originals[name]

    backup = out/"backups"/name

    backup.parent.mkdir(
        parents=True,exist_ok=True
    )

    backup.write_bytes(originals[name])

entries = {
    name:{
        "before":sha(originals[name]),
        "after":sha(content.encode("utf-8"))
    }
    for name,content in changes.items()
}

manifest.write_text(
    json.dumps(entries,indent=2),
    encoding="utf-8"
)

written = []

try:

    for name,content in changes.items():

        written.append(name)

        (root/name).write_bytes(
            content.encode("utf-8")
        )

except Exception:

    for name in written:

        (root/name).write_bytes(originals[name])

    raise

for name in changes:
    print("PATCHED:",name)

print("SAFE_PAYMENT_SOURCE_INTEGRATION: PASS")
print("DATABASE_SCHEMA_CHANGE: NONE")
print("PRICE_CONFIGURATION_CHANGE: NONE")
print("NEW_DASHBOARDS: NONE")
