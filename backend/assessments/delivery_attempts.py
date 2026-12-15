from datetime import datetime, timedelta
from random import SystemRandom
from uuid import NAMESPACE_URL, uuid5

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from .delivery_security import DeliveryConflict
from .evaluation_services import grade_attempt
from .integrity import counted_tab_switches
from .models import Candidate, EvaluationAuditLog, Exam, ExamAttempt, ExamInvitation


def version_available(version, mode, now):
    rules = version.configuration
    return (
        rules.get("access_mode") == mode
        and datetime.fromisoformat(rules["starts_at"]) <= now < datetime.fromisoformat(rules["ends_at"])
    )


def invitation_available(invitation, now):
    return invitation and not invitation.revoked_at and invitation.expires_at > now


@transaction.atomic
def finish_attempt(attempt, now, reason):
    if attempt.submitted_at:
        return
    attempt.submitted_at = min(now, attempt.deadline) if reason == "deadline" else now
    attempt.submission_reason = reason
    attempt.save(update_fields=["submitted_at", "submission_reason"])
    if attempt.invitation_id:
        ExamInvitation.objects.filter(pk=attempt.invitation_id).update(completed_at=attempt.submitted_at)
    evaluation = grade_attempt(attempt.pk)
    if reason == "integrity":
        EvaluationAuditLog.objects.create(
            task=evaluation, action="integrity_submission", revision=evaluation.revision,
            after={"threshold": attempt.version.configuration["integrity_policy"]["submission_threshold"]},
        )


def finalize_if_due(attempt, now):
    if attempt.deadline <= now:
        finish_attempt(attempt, now, "deadline")


def presentation(version):
    rng = SystemRandom()
    rows = [
        {"id": question["id"], "options": [option["id"] for option in question["options"]]}
        for question in version.questions
    ]
    if version.configuration["randomize_questions"]:
        rng.shuffle(rows)
    if version.configuration["randomize_options"]:
        for row in rows:
            rng.shuffle(row["options"])
    return rows


@transaction.atomic
def start_attempt(identity, exam_id, start_key, expected_version_id):
    candidate = Candidate.objects.select_for_update().get(pk=identity["candidate"])
    exam = Exam.objects.select_for_update().filter(pk=exam_id).first()
    if not exam:
        raise NotFound()
    invitation = None
    invitation_id = identity.get("invitation")
    if invitation_id:
        invitation = ExamInvitation.objects.select_related("version").filter(
            pk=invitation_id, candidate=candidate, version__exam=exam,
        ).first()
        if not invitation or invitation.token_hash != identity.get("invitation_hash"):
            raise NotFound()
        version = invitation.version
        mode = Exam.Access.INVITATION
    else:
        version = exam.versions.first()
        mode = Exam.Access.OPEN
        if exam.category.code != identity["category"]:
            raise NotFound()
    attempts = ExamAttempt.objects.filter(candidate=candidate, exam=exam)
    if scope := identity.get("open_scope"):
        start_key = uuid5(NAMESPACE_URL, f"{scope}:{start_key}")
    repeat = attempts.select_for_update().filter(start_key=start_key).first()
    if repeat:
        if repeat.invitation_id != invitation_id:
            raise DeliveryConflict("This start request belongs to another access route.")
        finalize_if_due(repeat, timezone.now())
        return repeat
    active = attempts.select_for_update().filter(submitted_at__isnull=True).first()
    if active:
        finalize_if_due(active, timezone.now())
        if not active.submitted_at:
            if active.invitation_id != invitation_id:
                raise DeliveryConflict("An attempt is already in progress through another access route.")
            if scope and str(active.pk) not in identity["attempt_ids"]:
                raise DeliveryConflict("An attempt is already in progress in the browser where it was started.")
            return active
    if invitation:
        invitation = ExamInvitation.objects.select_for_update().get(pk=invitation.pk)
        if invitation.token_hash != identity.get("invitation_hash"):
            raise NotFound()
    now = timezone.now()
    if (
        exam.state != Exam.State.PUBLISHED or not version or version.pk != expected_version_id
        or not version_available(version, mode, now)
    ):
        raise DeliveryConflict("This exam is unavailable or has changed. Reopen the instructions to continue.")
    if attempts.count() >= version.configuration["max_attempts"]:
        raise DeliveryConflict("The exam attempt limit has been reached.")
    if invitation and (
        not invitation_available(invitation, now) or invitation.attempts_used >= invitation.max_attempts
    ):
        raise DeliveryConflict("This invitation is unavailable or has no attempts remaining.")
    deadline = min(now + timedelta(minutes=version.configuration["duration_minutes"]),
                   datetime.fromisoformat(version.configuration["ends_at"]))
    attempt = ExamAttempt.objects.create(
        candidate=candidate, exam=exam, version=version, invitation=invitation, start_key=start_key,
        order=presentation(version), deadline=deadline,
    )
    if invitation:
        invitation.attempts_used += 1
        invitation.completed_at = None
        invitation.save(update_fields=["attempts_used", "completed_at"])
    return attempt


def public_questions(attempt):
    questions = {question["id"]: question for question in attempt.version.questions}
    safe_fields = (
        "id", "text", "question_type", "marks", "language", "input_description", "output_description",
        "constraints", "sample_input", "sample_output",
    )
    for item in attempt.order:
        question = questions[item["id"]]
        options = {option["id"]: option["text"] for option in question["options"]}
        yield {key: question[key] for key in safe_fields} | {
            "options": [{"id": key, "text": options[key]} for key in item["options"]],
        }


def attempt_payload(attempt):
    payload = {
        "id": attempt.pk, "deadline": attempt.deadline, "server_now": timezone.now(),
        "submitted": bool(attempt.submitted_at),
        "integrity_submitted": attempt.submission_reason == "integrity",
    }
    if not attempt.submitted_at:
        payload |= {"title": attempt.version.configuration["title"],
                    "questions": list(public_questions(attempt)), "answers": attempt.answers}
        payload["integrity_policy"] = attempt.version.configuration.get("integrity_policy", {})
        if payload["integrity_policy"].get("submission_threshold"):
            payload["counted_tab_switches"] = counted_tab_switches(attempt)
    return payload


def save_answers(attempt, entries):
    questions = {str(question["id"]): question for question in public_questions(attempt)}
    updates = {}
    for key, entry in entries.items():
        question = questions.get(key)
        if not question or not isinstance(entry, dict) or set(entry) != {"value", "review", "revision"}:
            raise ValidationError({"answers": "Provide a valid question, answer, review flag and revision."})
        value, review, revision = entry["value"], entry["review"], entry["revision"]
        kind = question["question_type"]
        choices = {option["id"] for option in question["options"]}
        valid = value is None
        if kind in ("single_choice", "multiple_select") and isinstance(value, list):
            valid = (
                len(value) <= (1 if kind == "single_choice" else len(choices))
                and all(type(item) is int and item in choices for item in value)
                and len(value) == len(set(value))
            )
        elif kind == "true_false" and type(value) is bool:
            valid = True
        elif kind in ("descriptive", "programming") and isinstance(value, str) and len(value) <= 16000 and "\x00" not in value:
            valid = True
        if not valid or type(review) is not bool or type(revision) is not int or not 1 <= revision <= 2147483647:
            raise ValidationError({"answers": "One or more answers have an invalid format."})
        previous = attempt.answers.get(key, {}).get("revision", 0)
        if revision > previous:
            updates[key] = entry
        elif entry != attempt.answers.get(key):
            raise DeliveryConflict("An answer was saved elsewhere. Reload to recover the current answers.")
    attempt.answers |= updates
    attempt.save(update_fields=["answers"])
