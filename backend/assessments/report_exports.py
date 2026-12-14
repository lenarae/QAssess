import csv
from datetime import timedelta
import re
from decimal import Decimal
from io import BytesIO, TextIOWrapper
from itertools import islice
from pathlib import Path
from xml.sax.saxutils import escape

from django.db import OperationalError, connection, transaction
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer

from .models import ReportExport
from config.operations import event
from .reporting import (
    ReportFilters, attempt_row, attempt_rows, category_metrics, exam_metrics, filtered_attempts,
    question_groups, question_metrics, versions_for,
)

TITLES = {
    "candidate": "Candidate performance", "exam": "Exam performance", "category": "Category summary",
    "question": "Question breakdown", "evaluation": "Evaluation status", "result": "Individual candidate result",
}
PDF_KINDS = {"result", "exam", "category"}
FORMATS = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
MAX_EXPORT_ATTEMPTS = 3
EXPORT_LEASE = timedelta(minutes=10)
METRICS = ("candidates", "started", "submitted", "expired", "finalized", "pending", "average", "highest",
           "lowest", "pass_rate", "fail_rate", "completion_rate")
COLUMNS = {
    "candidate": ("candidate", "employee_id", "email", "registered_category", "exam", "version", "category",
                  "mode", "started_at", "submitted_at", "status", "revision", "obtained_marks", "maximum_marks",
                  "percentage", "passed"),
    "evaluation": ("candidate", "employee_id", "exam", "version", "category", "mode", "started_at",
                   "submitted_at", "submission_reason", "status", "revision"),
    "exam": ("title", "category", "version", "mode", "invitations", *METRICS),
    "category": ("category", "registered", *METRICS),
    "question": ("exam", "version", "question_id", "text", "type", "category", "difficulty", "method", "responses",
                 "evaluated", "correct_rate", "average_awarded", "maximum_marks"),
    "result": ("question_id", "text", "type", "method", "marks", "maximum_marks", "evaluator", "comments"),
}
DECIMAL_COLUMNS = {
    "average", "highest", "lowest", "pass_rate", "fail_rate", "completion_rate",
    "obtained_marks", "maximum_marks", "percentage", "correct_rate", "average_awarded", "marks",
}


class ReportTooLarge(ValueError):
    pass


def batches(queryset, size=100):
    rows = queryset.iterator(chunk_size=size)
    while batch := list(islice(rows, size)):
        yield batch


def report_rows(kind, filters):
    attempts = filtered_attempts(filters)
    if kind == "category":
        yield from category_metrics(filters)
    elif kind == "exam":
        for batch in batches(versions_for(filters, attempts)):
            yield from exam_metrics(batch, filters, attempts)
    elif kind == "question":
        for batch in batches(question_groups(attempts)):
            yield from question_metrics(batch)
    else:
        if kind == "evaluation":
            attempts = attempts.filter(submitted_at__isnull=False)
        for attempt in attempt_rows(attempts).iterator(chunk_size=100):
            yield attempt_row(attempt)


def safe_text(value):
    if isinstance(value, str):
        value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)
        if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
            return "'" + value
    return value


def bounded(rows, limit):
    for index, row in enumerate(rows):
        if index >= limit:
            raise ReportTooLarge("This report exceeds its row limit. Narrow the filters and try again.")
        yield row


def label(key):
    return key.replace("_", " ").capitalize()


def write_file(file_format, kind, filters, rows, context=()):
    title = TITLES[kind]
    generated = timezone.localtime().strftime("%Y-%m-%d %H:%M:%S %Z")
    metadata = [("QAssess", title), ("Generated", generated), ("Applied filters", ", ".join(
        f"{label(key)}: {value}" for key, value in sorted(filters.items()) if value != ""
    ) or "All")] + list(context)
    columns = COLUMNS[kind]
    stream = BytesIO()
    if file_format == "csv":
        wrapper = TextIOWrapper(stream, encoding="utf-8-sig", newline="")
        try:
            writer = csv.writer(wrapper)
            writer.writerows(tuple(map(safe_text, row)) for row in metadata)
            writer.writerow([label(key) for key in columns])
            for row in bounded(rows, 25000):
                writer.writerow([safe_text(row.get(key)) for key in columns])
                if stream.tell() > 20 * 1024 * 1024:
                    raise ReportTooLarge("This report exceeds 20 MiB. Narrow the filters and try again.")
            wrapper.flush()
        finally:
            wrapper.detach()
    elif file_format == "xlsx":
        workbook = Workbook(write_only=True)
        sheet = workbook.create_sheet("Report")
        sheet.freeze_panes = f"A{len(metadata) + 2}"
        for index, key in enumerate(columns, start=1):
            width = 52 if key in ("text", "comments") else 28 if key in ("title", "exam", "candidate", "email") else 20
            sheet.column_dimensions[get_column_letter(index)].width = width
        for row in metadata:
            sheet.append([safe_text(item) for item in row])
        cells = []
        for key in columns:
            cell = WriteOnlyCell(sheet, value=label(key))
            cell.fill = PatternFill("solid", fgColor="102F55")
            cell.font = Font(color="FFFFFF", bold=True)
            cells.append(cell)
        sheet.append(cells)
        error = None
        try:
            for row in bounded(rows, 25000):
                sheet.append([
                    Decimal(row[key]) if key in DECIMAL_COLUMNS and row.get(key) is not None else safe_text(row.get(key))
                    for key in columns
                ])
        except ReportTooLarge as failure:
            error = failure
        workbook.save(stream)
        if error:
            raise error
    else:
        styles = getSampleStyleSheet()
        styles["Title"].textColor = colors.HexColor("#102F55")
        logo = Path(__file__).parent / "static" / "assessments" / "quadrant-logo.png"
        story = [Image(str(logo), width=38, height=38), Paragraph(f"QAssess - {escape(title)}", styles["Title"])]
        for key, value in metadata[1:]:
            story.append(Paragraph(f"<b>{escape(key)}</b> {escape(str(value))}", styles["BodyText"]))
        story.append(Spacer(1, 14))
        for number, row in enumerate(bounded(rows, 250), start=1):
            text = " | ".join(
                f"<b>{escape(label(key))}</b> {escape(str(row[key]))}" for key in columns if row.get(key) is not None
            )
            story.append(Paragraph(f"{number}. {text}", styles["BodyText"]))
            story.append(Spacer(1, 9))
        def footer(canvas, document):
            canvas.setFillColor(colors.HexColor("#102F55"))
            canvas.drawRightString(A4[0] - 44, 28, f"QAssess | {document.page}")
        SimpleDocTemplate(stream, pagesize=A4, title=f"QAssess - {title}", author="QAssess").build(
            story, onFirstPage=footer, onLaterPages=footer,
        )
    if stream.tell() > 20 * 1024 * 1024:
        raise ReportTooLarge("This report exceeds 20 MiB. Narrow the filters and try again.")
    return stream.getvalue()


def can_export(user):
    return user.is_active and user.is_staff and user.has_perms(["assessments.view_reporting", "assessments.export_reporting"])


def build_export(job):
    from .reporting_views import result_detail

    filters = ReportFilters(data=job.filters)
    filters.is_valid(raise_exception=True)
    data = filters.validated_data
    context = []
    if job.kind == "result":
        detail = result_detail(filtered_attempts(data), data["attempt"])
        row = detail["attempt"]
        context = [
            ("Candidate", f'{row["candidate"]} ({row["employee_id"]})'), ("Email", row["email"]),
            ("Assessment", f'{row["exam"]} | {row["category"]} | Version {row["version"]}'),
            ("Started", row["started_at"]), ("Submitted", row["submitted_at"]),
            ("Score", f'{row["obtained_marks"]} / {row["maximum_marks"]} ({row["percentage"]}%)'),
            ("Grading", f'{detail["result"]["automatic_marks"]} automatic + {detail["result"]["manual_marks"]} manual'),
            ("Passing threshold", f'{detail["result"]["passing_threshold"]}%'),
            ("Outcome", "Pass" if row["passed"] else "Fail"),
            ("Result revision", row["revision"]),
        ]
        rows = detail["questions"]
    else:
        rows = report_rows(job.kind, data)
    return write_file(job.file_format, job.kind, job.filters, rows, context)


@transaction.atomic
def claim_export():
    job = ReportExport.objects.select_for_update(skip_locked=True).filter(
        status="queued", attempts__lt=MAX_EXPORT_ATTEMPTS,
    ).order_by("created_at", "pk").first()
    if job:
        job.status = "running"
        job.attempts += 1
        job.save(update_fields=["status", "attempts", "updated_at"])
    return job


def recover_exports(now):
    stale = ReportExport.objects.filter(status="running", updated_at__lt=now - EXPORT_LEASE)
    failed = stale.filter(attempts__gte=MAX_EXPORT_ATTEMPTS).update(
        status="failed", error="Report generation was interrupted. Please request it again.", updated_at=now,
    )
    retried = stale.filter(attempts__lt=MAX_EXPORT_ATTEMPTS).update(status="queued", updated_at=now)
    if failed or retried:
        event("export_lease_expired", requeued=retried, failed=failed)
    return retried, failed


def update_claim(job, **fields):
    return ReportExport.objects.filter(pk=job.pk, status="running", updated_at=job.updated_at).update(
        updated_at=timezone.now(), **fields,
    )


def run_export(job):
    try:
        if not can_export(job.requested_by):
            raise PermissionError()
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                cursor.execute("SET LOCAL statement_timeout = '60s'")
            payload = build_export(job)
    except ReportTooLarge as error:
        update_claim(job, status="failed", error=str(error))
        event("export_failed", job=str(job.pk), cause="report_limit")
    except OperationalError:
        next_state = "queued" if job.attempts < MAX_EXPORT_ATTEMPTS else "failed"
        update_claim(job, status=next_state, error="" if next_state == "queued" else "Report storage became unavailable.")
        event("export_database_error", job=str(job.pk), outcome=next_state, attempt=job.attempts)
    except Exception as error:
        update_claim(job, status="failed", error="The report could not be generated for these filters.")
        event("export_failed", job=str(job.pk), cause=type(error).__name__)
    else:
        if update_claim(job, status="ready", payload=payload):
            event("export_ready", job=str(job.pk), size_bytes=len(payload))
