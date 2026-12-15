from time import sleep

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from assessments.descriptive_grading import configured_provider
from assessments.descriptive_jobs import process_one


class Command(BaseCommand):
    help = "Process descriptive grading proposals using the configured provider."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")

    def handle(self, *args, **options):
        provider = configured_provider()
        if provider is None:
            raise CommandError("Descriptive grading provider configuration is missing or invalid.")
        while True:
            close_old_connections()
            process_one(provider)
            if not options["watch"]:
                return
            sleep(5)
