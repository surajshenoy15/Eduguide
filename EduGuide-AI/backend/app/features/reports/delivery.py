"""Report PDF selection, rendering and email delivery (download and email share one PDF)."""
import logging
import threading
import time
from app.core.activity import log_event
from collections import defaultdict, deque
from types import SimpleNamespace

from .r2_archive import archive_report

log = logging.getLogger("eduguide.reports")

EMAILS_PER_HOUR = 3
_sent: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()


def select_renderer(prediction):
    """Renderer for a paid prediction's stored result, or None for the legacy layout."""
    result = prediction.result or {}
    version = result.get("version")
    if version == "unified-student-demo-v2":
        if result.get("admission_input_version") == "simple-admission-v3":
            from .priority_report import render_priority_pdf
            return render_priority_pdf
        from .unified_pdf_v2 import render_unified_pdf
        return render_unified_pdf
    if version == "unified-student-demo-v1":
        from .unified_pdf import render_unified_pdf
        return render_unified_pdf
    return None


def report_pdf(prediction):
    """BytesIO of the report PDF (served from the R2 archive when configured)."""
    renderer = select_renderer(prediction)
    if renderer is None:
        raise ValueError("No PDF renderer for this report")
    return archive_report(prediction, lambda: renderer(prediction), renderer)


def report_filename(prediction):
    return f"NammaCollege-{prediction.exam}-priority-report-{str(prediction.id)[:8]}.pdf"


def _snapshot(prediction):
    """Detached copy so the PDF can render after the DB session closes."""
    return SimpleNamespace(**{
        key: getattr(prediction, key, None)
        for key in ("id", "user_id", "exam", "rank", "category", "round_no",
                    "location", "interests", "status", "result")
    })


def _check_rate(prediction_id):
    now = time.monotonic()
    with _lock:
        sent = _sent[prediction_id]
        while sent and now - sent[0] > 3600:
            sent.popleft()
        if len(sent) >= EMAILS_PER_HOUR:
            raise PermissionError("This report was emailed recently. Please check your inbox and spam folder.")
        sent.append(now)


def _deliver(snapshot, to_email):
    from app.core.config import get_settings
    from app.integrations.brevo import send_email
    from app.integrations.email_templates import report_ready_email
    from .priority_report import priority_plan

    settings = get_settings()
    pdf = report_pdf(snapshot).read()
    top = priority_plan(snapshot)["top"] if select_renderer(snapshot).__module__.endswith("priority_report") else []
    url = settings.frontend_url.rstrip("/") + f"/report/{snapshot.id}"
    subject, html, text = report_ready_email(url, snapshot, top)
    send_email(to_email, subject, html, text, tags=["report-pdf"],
               attachments=[(report_filename(snapshot), pdf)])
    log_event("report", "report_emailed", f"Report PDF emailed to {to_email}", actor_id=snapshot.user_id,
              actor_email=to_email, resource=str(snapshot.id), details={"pdf_bytes": len(pdf)})


def email_report(prediction, to_email, background=True):
    """Email the PDF to the student. Raises PermissionError when rate-limited."""
    _check_rate(str(prediction.id))
    snapshot = _snapshot(prediction)
    if not background:
        _deliver(snapshot, to_email)
        return

    def run():
        try:
            _deliver(snapshot, to_email)
        except Exception as exc:
            log.warning("report email failed: %s", type(exc).__name__)
            log_event("report", "report_email_failed", f"Could not email the report to {to_email}",
                      level="error", actor_id=snapshot.user_id, actor_email=to_email, resource=str(snapshot.id),
                      details={"error": type(exc).__name__, "message": str(exc)[:300]})

    threading.Thread(target=run, daemon=True).start()
