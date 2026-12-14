import csv
import io
import json

from django.db import transaction
from rest_framework.exceptions import ValidationError

from .question_serializers import QuestionSerializer

CSV_COLUMNS = (
    "text", "question_type", "category", "marks", "difficulty", "is_active", "explanation",
    "options", "correct_boolean", "expected_answer", "evaluation_guidelines", "language",
    "input_description", "output_description", "constraints", "sample_input", "sample_output", "test_cases",
)
REQUIRED_COLUMNS = {"text", "question_type", "category", "marks", "difficulty"}
MAX_BYTES = 1024 * 1024
MAX_ROWS = 500


def sample_csv():
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    writer.writerow({
        "text": "What does EDI stand for?", "question_type": "single_choice",
        "category": "EDI", "marks": "2", "difficulty": "easy", "is_active": "true",
        "options": json.dumps([
            {"text": "Electronic Data Interchange", "is_correct": True},
            {"text": "Enterprise Data Index", "is_correct": False},
        ]),
    })
    return output.getvalue()


def read_rows(upload):
    if upload.size > MAX_BYTES:
        raise ValidationError({"file": "The CSV must be 1 MiB or smaller."})
    try:
        reader = csv.reader(io.StringIO(upload.read().decode("utf-8-sig"), newline=""), strict=True)
        headers = next(reader, [])
        if (
            len(set(headers)) != len(headers)
            or set(headers) - set(CSV_COLUMNS)
            or REQUIRED_COLUMNS - set(headers)
        ):
            raise ValidationError({"file": "Invalid or missing CSV headers. Use the downloadable template."})
        rows = []
        while True:
            line_number = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            rows.append((line_number, row))
            if len(rows) > MAX_ROWS:
                raise ValidationError({"file": f"The CSV may contain at most {MAX_ROWS} data rows."})
        if not rows:
            raise ValidationError({"file": "Include at least one data row."})
        return headers, rows
    except (UnicodeDecodeError, csv.Error) as error:
        raise ValidationError({"file": "Upload a valid UTF-8 CSV file with correctly quoted fields."}) from error


def row_data(headers, row):
    if len(row) != len(headers):
        raise ValidationError({"row": "The number of values does not match the header."})
    data = {key: value for key, value in zip(headers, row) if value != "" or key in REQUIRED_COLUMNS}
    for key in ("options", "test_cases"):
        if key in data:
            try:
                data[key] = json.loads(data[key])
            except (ValueError, RecursionError) as error:
                raise ValidationError({key: "Use a JSON array of objects."}) from error
    return data


def import_questions(upload, user):
    headers, rows = read_rows(upload)
    failures = []
    created = 0
    for line_number, row in rows:
        try:
            with transaction.atomic():
                serializer = QuestionSerializer(data=row_data(headers, row))
                serializer.is_valid(raise_exception=True)
                serializer.save(created_by=user)
        except ValidationError as error:
            failures.append({"row": line_number, "errors": error.detail})
        else:
            created += 1
    return {"total": len(rows), "successful": created, "failed": len(failures), "failures": failures}
