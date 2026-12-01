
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

    if settings.real_staging:

        from app.features.predictions.automatic_scope import (
            selected_branch
        )

        if (
            selected_branch(prediction) is None
            or verified_payment.cf_payment_id != "DEMO_PAYMENT"
        ):
            db.commit()
            return REPORT_PENDING

    elif production_release_blocked(settings):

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
            or (
                result.get("preview_only") is True
                and not (
                    settings.payment_simulated
                    and result.get("version") == "unified-student-demo-v2"
                    and result.get("simulated_checkout_only") is True
                    and result.get("production_approved") is False
                    and result.get("payment_allowed") is False
                    and verified_payment.cf_payment_id == "DEMO_PAYMENT"
                    and (
                        settings.real_staging
                        or __import__("os").getenv(
                            "EDUGUIDE_ENABLE_UNIFIED_STUDENT_DEMO"
                        ) == "1"
                    )
                )
            )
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
