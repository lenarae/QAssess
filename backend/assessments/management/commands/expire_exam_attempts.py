from time import sleep

from django.core.management.base import BaseCommand
from django.db import OperationalError, ProgrammingError, close_old_connections, transaction
from django.utils import timezone

from assessments.delivery_attempts import finish_attempt
from assessments.evaluation_services import grade_attempt
from assessments.models import ExamAttempt, IntegritySnapshot
from config.operations import event, heartbeat


class Command(BaseCommand):
    help = "Submit due attempts using their last saved answers."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")

    def handle(self, *args, **options):
        while True:
            if options["watch"]:
                close_old_connections()
            try:
                heartbeat("attempt-expiry")
                expired = IntegritySnapshot.objects.filter(expires_at__lte=timezone.now()).values_list("pk", flat=True)[:500]
                IntegritySnapshot.objects.filter(pk__in=list(expired)).delete()
                while self.expire_batch() == 100:
                    heartbeat("attempt-expiry")
                while self.grade_batch() == 25:
                    heartbeat("attempt-expiry")
            except (OperationalError, ProgrammingError):
                if not options["watch"]:
                    raise
                event("worker_db_unavailable", worker="attempt-expiry")
            if not options["watch"]:
                return
            sleep(5)

    @staticmethod
    @transaction.atomic
    def expire_batch():
        now = timezone.now()
        attempts = list(ExamAttempt.objects.select_for_update(skip_locked=True).filter(
            submitted_at__isnull=True, deadline__lte=now,
        ).order_by("deadline", "pk")[:100])
        for attempt in attempts:
            finish_attempt(attempt, now, "deadline")
        if attempts:
            event("attempt_expiry_batch", count=len(attempts))
        return len(attempts)

    @staticmethod
    @transaction.atomic
    def grade_batch():
        ids = list(ExamAttempt.objects.select_for_update(of=("self",), skip_locked=True).filter(
            submitted_at__isnull=False, evaluation__isnull=True,
        ).order_by("submitted_at", "pk").values_list("pk", flat=True)[:25])
        for attempt_id in ids:
            grade_attempt(attempt_id)
        if ids:
            event("grading_backfill_batch", count=len(ids))
        return len(ids)
