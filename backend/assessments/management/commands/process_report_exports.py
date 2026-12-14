from datetime import timedelta
from time import sleep

from django.core.management.base import BaseCommand
from django.db import OperationalError, ProgrammingError, close_old_connections
from django.utils import timezone

from assessments.models import ReportExport
from assessments.report_exports import claim_export, recover_exports, run_export
from config.operations import event, heartbeat


class Command(BaseCommand):
    help = "Process queued QAssess report exports."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")

    def handle(self, *args, **options):
        while True:
            if options["watch"]:
                close_old_connections()
            try:
                now = timezone.now()
                ReportExport.objects.filter(created_at__lt=now - timedelta(hours=24)).delete()
                recover_exports(now)
                heartbeat("report-exports", queued=ReportExport.objects.filter(status="queued").count())
                if job := claim_export():
                    run_export(job)
                    if options["watch"]:
                        continue
            except (OperationalError, ProgrammingError):
                event("worker_db_unavailable", worker="report-exports")
                if not options["watch"]:
                    raise
            if not options["watch"]:
                return
            sleep(3)
