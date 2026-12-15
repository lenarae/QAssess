from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from uuid import uuid4


class Category(models.Model):
    code = models.CharField(max_length=16, unique=True)
    label = models.CharField(max_length=100)
    default_passing_score = models.DecimalField(max_digits=5, decimal_places=2, default=70)
    is_archived = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.code


class StaffPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    departments = models.ManyToManyField(Category, blank=True)
    evaluation_alerts = models.BooleanField(default=True)
    invitation_alerts = models.BooleanField(default=True)
    submission_alerts = models.BooleanField(default=False)
    digest_alerts = models.BooleanField(default=False)
    expiry_alerts = models.BooleanField(default=False)
    integrity_alerts = models.BooleanField(default=True)
    bio = models.CharField(max_length=500, blank=True)
    employee_id = models.CharField(max_length=64, blank=True)
    avatar = models.TextField(blank=True)
    theme = models.CharField(max_length=5, blank=True)


class Candidate(models.Model):
    name = models.CharField(max_length=150)
    employee_id = models.CharField(max_length=64)
    email = models.EmailField()
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("employee_id"), name="candidate_employee_id_ci_unique"),
            models.UniqueConstraint(Lower("email"), name="candidate_email_ci_unique"),
        ]

    def __str__(self):
        return self.employee_id


class Question(models.Model):
    class Type(models.TextChoices):
        SINGLE = "single_choice", "Single-choice MCQ"
        MULTIPLE = "multiple_select", "Multiple-select MCQ"
        BOOLEAN = "true_false", "True/False"
        DESCRIPTIVE = "descriptive", "Descriptive"
        PROGRAMMING = "programming", "Programming"

    class Difficulty(models.TextChoices):
        EASY = "easy", "Easy"
        MEDIUM = "medium", "Medium"
        HARD = "hard", "Hard"

    class EvaluationMode(models.TextChoices):
        AUTO = "auto", "Automatic"
        MANUAL = "manual", "Manual"

    class Language(models.TextChoices):
        PYTHON = "python", "Python"
        JAVASCRIPT = "javascript", "JavaScript"
        TYPESCRIPT = "typescript", "TypeScript"
        JAVA = "java", "Java"
        CSHARP = "csharp", "C#"
        C = "c", "C"
        CPP = "cpp", "C++"

    text = models.TextField(max_length=8000)
    question_type = models.CharField(max_length=20, choices=Type.choices)
    evaluation_mode = models.CharField(max_length=6, choices=EvaluationMode.choices, default=EvaluationMode.AUTO)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="questions")
    marks = models.DecimalField(max_digits=7, decimal_places=2)
    difficulty = models.CharField(max_length=6, choices=Difficulty.choices)
    explanation = models.TextField(max_length=8000, blank=True)
    is_active = models.BooleanField(default=True)
    is_demo = models.BooleanField(default=False)
    demo_key = models.CharField(max_length=40, unique=True, null=True, blank=True, editable=False)
    correct_boolean = models.BooleanField(null=True, blank=True)
    expected_answer = models.TextField(max_length=8000, blank=True)
    evaluation_guidelines = models.TextField(max_length=8000, blank=True)
    language = models.CharField(max_length=12, choices=Language.choices, blank=True)
    input_description = models.TextField(max_length=8000, blank=True)
    output_description = models.TextField(max_length=8000, blank=True)
    constraints = models.TextField(max_length=8000, blank=True)
    sample_input = models.TextField(max_length=8000, blank=True)
    sample_output = models.TextField(max_length=8000, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="created_questions"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(marks__gt=0), name="question_positive_marks"),
            models.CheckConstraint(
                condition=models.Q(evaluation_mode="auto") | models.Q(
                    evaluation_mode="manual", question_type__in=["descriptive", "programming"]
                ),
                name="question_valid_evaluation_mode",
            ),
        ]
        indexes = [
            models.Index(fields=["question_type", "difficulty"], name="question_type_difficulty_idx"),
            models.Index(fields=["difficulty"], name="question_difficulty_idx"),
            models.Index(fields=["is_active", "-created_at", "-id"], name="question_status_created_idx"),
        ]


class QuestionOption(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="options")
    text = models.CharField(max_length=1000)
    is_correct = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]


class QuestionTestCase(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="test_cases")
    input_data = models.TextField(max_length=8000, blank=True)
    expected_output = models.TextField(max_length=8000, blank=True)

    class Meta:
        ordering = ["id"]


class Exam(models.Model):
    class Access(models.TextChoices):
        OPEN = "open_portal", "Open Portal"
        INVITATION = "invitation_only", "Invitation Only"

    class State(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        UNPUBLISHED = "unpublished", "Unpublished"

    title = models.CharField(max_length=200)
    description = models.TextField(max_length=8000, blank=True)
    instructions = models.TextField(max_length=8000, blank=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="exams")
    duration_minutes = models.PositiveIntegerField()
    passing_percentage = models.DecimalField(max_digits=5, decimal_places=2)
    max_attempts = models.PositiveIntegerField()
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    randomize_questions = models.BooleanField(default=False)
    randomize_options = models.BooleanField(default=False)
    integrity_policy = models.JSONField(default=dict, blank=True)
    distribution = models.JSONField(default=dict)
    state = models.CharField(max_length=12, choices=State.choices, default=State.DRAFT)
    access_mode = models.CharField(max_length=16, choices=Access.choices, default=Access.OPEN)
    questions = models.ManyToManyField(Question, through="ExamQuestion", related_name="exams")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="created_exams"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["state", "ends_at"], name="exam_state_end_idx")]
        constraints = [
            models.CheckConstraint(condition=models.Q(duration_minutes__gt=0), name="exam_positive_duration"),
            models.CheckConstraint(condition=models.Q(max_attempts__gt=0), name="exam_positive_attempts"),
            models.CheckConstraint(
                condition=models.Q(passing_percentage__gte=0, passing_percentage__lte=100),
                name="exam_valid_passing_percentage",
            ),
            models.CheckConstraint(condition=models.Q(ends_at__gt=models.F("starts_at")), name="exam_valid_window"),
        ]

    def status_at(self, now=None):
        if self.state == self.State.PUBLISHED and self.ends_at <= (now or timezone.now()):
            return "expired"
        return self.state


class ExamQuestion(models.Model):
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="selections")
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["exam", "question"], name="exam_distinct_question"),
            models.UniqueConstraint(fields=["exam", "position"], name="exam_distinct_position"),
        ]


class ExamVersion(models.Model):
    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    configuration = models.JSONField()
    questions = models.JSONField()
    total_marks = models.DecimalField(max_digits=12, decimal_places=2)
    question_count = models.PositiveIntegerField()
    published_at = models.DateTimeField(auto_now_add=True)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="published_exam_versions"
    )

    class Meta:
        ordering = ["-number"]
        constraints = [models.UniqueConstraint(fields=["exam", "number"], name="exam_distinct_version")]


class ExamInvitation(models.Model):
    version = models.ForeignKey(ExamVersion, on_delete=models.PROTECT, related_name="invitations")
    candidate = models.ForeignKey(Candidate, null=True, blank=True, on_delete=models.PROTECT)
    email = models.EmailField()
    token_hash = models.CharField(max_length=64, unique=True)
    bundle_code_hash = models.CharField(max_length=64, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    max_attempts = models.PositiveIntegerField()
    attempts_used = models.PositiveIntegerField(default=0)
    first_opened_at = models.DateTimeField(null=True)
    last_opened_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)
    delivery_state = models.CharField(max_length=20, default="not_requested")

    @property
    def status(self):
        if self.revoked_at:
            return "revoked"
        if self.expires_at <= timezone.now():
            return "expired"
        if self.completed_at:
            return "completed"
        if self.attempts_used:
            return "started"
        return "opened" if self.first_opened_at else "pending"


class CandidateChallenge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    session_nonce = models.CharField(max_length=64)
    identity = models.JSONField()
    invitation = models.ForeignKey(ExamInvitation, null=True, on_delete=models.CASCADE)
    invitation_hash = models.CharField(max_length=64, blank=True)
    code_hash = models.CharField(max_length=64, blank=True)
    failures = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(null=True)


class ExamAttempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    candidate = models.ForeignKey(Candidate, on_delete=models.PROTECT)
    exam = models.ForeignKey(Exam, on_delete=models.PROTECT)
    version = models.ForeignKey(ExamVersion, on_delete=models.PROTECT)
    invitation = models.ForeignKey(ExamInvitation, null=True, on_delete=models.PROTECT)
    start_key = models.UUIDField()
    order = models.JSONField()
    answers = models.JSONField(default=dict)
    tab_events = models.JSONField(default=dict)
    started_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateTimeField(db_index=True)
    submitted_at = models.DateTimeField(null=True)
    submission_reason = models.CharField(max_length=12, blank=True)

    class Meta:
        indexes = [models.Index(fields=["started_at", "id"], name="attempt_reporting_start_idx")]
        constraints = [
            models.UniqueConstraint(fields=["candidate", "exam", "start_key"], name="exam_attempt_start_key"),
            models.UniqueConstraint(
                fields=["candidate", "exam"], condition=models.Q(submitted_at__isnull=True),
                name="one_active_attempt_per_exam",
            ),
        ]


class IntegritySnapshot(models.Model):
    attempt = models.ForeignKey(ExamAttempt, on_delete=models.CASCADE, related_name="integrity_snapshots")
    image = models.BinaryField()
    captured_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)


class EvaluationTask(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        AUTO_GRADED = "auto_graded", "Auto-Graded"
        AWAITING = "awaiting_manual", "Awaiting Manual Evaluation"
        IN_PROGRESS = "in_progress", "In Progress"
        COMPLETED = "completed", "Completed"

    attempt = models.OneToOneField(ExamAttempt, on_delete=models.CASCADE, related_name="evaluation")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [
            ("mark_evaluation", "Can mark and finalize submitted answers"),
            ("reevaluate_evaluation", "Can reopen finalized manual evaluations"),
        ]


class QuestionEvaluation(models.Model):
    class Method(models.TextChoices):
        AUTOMATIC = "automatic", "Automatic"
        MANUAL = "manual", "Manual"
        PROGRAMMING = "programming", "Programming review"

    task = models.ForeignKey(EvaluationTask, on_delete=models.CASCADE, related_name="questions")
    question_id = models.PositiveBigIntegerField()
    question_type = models.CharField(max_length=20, choices=Question.Type.choices)
    method = models.CharField(max_length=12, choices=Method.choices)
    status = models.CharField(max_length=20, choices=EvaluationTask.Status.choices)
    maximum_marks = models.DecimalField(max_digits=7, decimal_places=2)
    awarded_marks = models.DecimalField(max_digits=7, decimal_places=2, null=True)
    evaluator = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    comments = models.TextField(blank=True)
    automatic_details = models.JSONField(default=dict)
    evaluated_at = models.DateTimeField(null=True)
    finalized_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "question_id"], name="one_evaluation_per_snapshot_question"),
            models.CheckConstraint(
                condition=models.Q(maximum_marks__gt=0) & (
                    models.Q(awarded_marks__isnull=True)
                    | models.Q(awarded_marks__gte=0, awarded_marks__lte=models.F("maximum_marks"))
                ),
                name="evaluation_marks_within_bounds",
            ),
        ]


class EvaluationAuditLog(models.Model):
    task = models.ForeignKey(EvaluationTask, on_delete=models.CASCADE, related_name="audit_logs")
    question = models.ForeignKey(QuestionEvaluation, null=True, on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=24)
    revision = models.PositiveIntegerField()
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class ProgrammingExecution(models.Model):
    evaluation = models.OneToOneField(QuestionEvaluation, on_delete=models.CASCADE, related_name="execution")
    status = models.CharField(max_length=16, default="disabled", editable=False)
    test_case_results = models.JSONField(default=list)
    passed_cases = models.PositiveIntegerField(default=0)
    failed_cases = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(status="disabled"), name="programming_execution_disabled"),
            models.CheckConstraint(
                condition=models.Q(test_case_results=[], passed_cases=0, failed_cases=0),
                name="programming_disabled_no_results",
            ),
        ]


class ExamResult(models.Model):
    task = models.ForeignKey(EvaluationTask, on_delete=models.CASCADE, related_name="results")
    revision = models.PositiveIntegerField()
    maximum_marks = models.DecimalField(max_digits=12, decimal_places=2)
    automatic_marks = models.DecimalField(max_digits=12, decimal_places=2)
    manual_marks = models.DecimalField(max_digits=12, decimal_places=2)
    obtained_marks = models.DecimalField(max_digits=12, decimal_places=2)
    percentage = models.DecimalField(max_digits=5, decimal_places=2)
    passing_threshold = models.DecimalField(max_digits=5, decimal_places=2)
    passed = models.BooleanField()
    finalized_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-revision"]
        constraints = [models.UniqueConstraint(fields=["task", "revision"], name="one_result_per_evaluation_revision")]


class StaffMFA(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    encrypted_seed = models.TextField(blank=True)
    last_step = models.BigIntegerField(default=-1)
    recovery_digests = models.JSONField(default=list)
    grant_digest = models.CharField(max_length=64, blank=True)
    grant_expires = models.DateTimeField(null=True)
    generation = models.UUIDField(default=uuid4, editable=False)


class StaffMFAAudit(models.Model):
    staff_id = models.PositiveBigIntegerField()
    action = models.CharField(max_length=24)
    reference = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class ReportExport(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    kind = models.CharField(max_length=20)
    file_format = models.CharField(max_length=4)
    filters = models.JSONField(default=dict)
    status = models.CharField(max_length=12, default="queued", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    payload = models.BinaryField(null=True, editable=False)
    error = models.CharField(max_length=240, blank=True)

    class Meta:
        permissions = [
            ("view_reporting", "Can view staff analytics and result reports"),
            ("export_reporting", "Can generate and download staff reports"),
        ]
