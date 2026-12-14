from datetime import timedelta
from secrets import token_urlsafe
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from assessments.models import StaffMFA
from assessments.staff_mfa import audit, digest, encryption


class Command(BaseCommand):
    help = "Issue a one-time staff MFA enrollment grant after independent identity verification."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--ticket", required=True)
        parser.add_argument("--reset", action="store_true")

    @transaction.atomic
    def handle(self, *, username, ticket, reset, **options):
        try:
            encryption()
        except (TypeError, ValueError) as error:
            raise CommandError("Configure the MFA encryption key before issuing a grant.") from error
        if not ticket or len(ticket) > 100 or any(ord(char) < 32 for char in ticket):
            raise CommandError("Supply an incident or enrollment ticket reference up to 100 characters.")
        user = get_user_model().objects.select_for_update().filter(
            username=username, is_staff=True, is_active=True,
        ).first()
        if not user:
            raise CommandError("An active staff account is required.")
        profile, _ = StaffMFA.objects.select_for_update().get_or_create(user=user)
        if profile.encrypted_seed and not reset:
            raise CommandError("This account has enrolled. Use the verified reset procedure.")
        if reset:
            profile.encrypted_seed = ""
            profile.last_step = -1
            profile.recovery_digests = []
        code = token_urlsafe(24)
        profile.grant_digest = digest(code)
        profile.grant_expires = timezone.now() + timedelta(minutes=30)
        profile.generation = uuid4()
        profile.save()
        audit(user.pk, "reset_issued" if reset else "enrollment_issued", ticket)
        self.stdout.write(code)
