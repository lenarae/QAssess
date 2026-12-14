from time import time

from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Check a worker's latest successful poll."

    def add_arguments(self, parser):
        parser.add_argument("worker", choices=["attempt-expiry", "report-exports"])
        parser.add_argument("--max-age", type=int, default=120)

    def handle(self, *args, **options):
        try:
            datum = cache.get(f'worker:{options["worker"]}')
        except Exception as error:
            raise CommandError("Worker health store is unavailable") from error
        if not datum or time() - datum["at"] > options["max_age"]:
            raise CommandError("Worker heartbeat is missing or stale")
        self.stdout.write(f'{options["worker"]}: ok')
