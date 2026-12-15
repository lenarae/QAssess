import base64
import binascii
from datetime import timedelta
from io import BytesIO

from PIL import Image
from rest_framework.exceptions import ValidationError

from .models import IntegritySnapshot


def store_snapshot(attempt, now, encoded):
    policy = attempt.version.configuration.get("integrity_policy", {})
    interval = policy.get("snapshot_interval")
    if not interval or not policy.get("require_camera"):
        raise ValidationError({"snapshot": "Snapshots are disabled for this exam."})
    snapshots = attempt.integrity_snapshots
    if snapshots.filter(captured_at__gt=now - timedelta(seconds=interval)).exists() or snapshots.count() >= 240:
        return
    if not isinstance(encoded, str) or len(encoded) > 180000:
        raise ValidationError({"snapshot": "Snapshot is too large."})
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(BytesIO(raw), formats=["JPEG"]) as image:
            if not (0 < image.width <= 640 and 0 < image.height <= 480):
                raise ValueError
            image.load()
            clean = BytesIO()
            image.convert("RGB").save(clean, format="JPEG", quality=75)
    except (binascii.Error, ValueError, OSError, Image.DecompressionBombError):
        raise ValidationError({"snapshot": "Upload a valid JPEG up to 640 × 480 pixels."}) from None
    snapshots.create(
        image=clean.getvalue(), captured_at=now,
        expires_at=now + timedelta(days=policy.get("snapshot_retention_days", 7)),
    )


def record_tab_activity(attempt, now, event_ids, returned_ids):
    """Record browser signals while the caller holds the attempt row lock."""
    policy = attempt.version.configuration.get("integrity_policy", {})
    if not policy.get("detect_tab_switches", True):
        return False
    logged = dict(attempt.tab_events)
    for event_id in event_ids:
        if len(logged) >= 200:
            break
        logged.setdefault(str(event_id), {"left_tab_at": now.isoformat(), "returned_at": None})

    threshold = policy.get("submission_threshold")
    for event_id in returned_ids:
        key = str(event_id)
        if key not in logged:
            continue
        event = logged[key]
        if isinstance(event, str):
            event = {"left_tab_at": event, "returned_at": None}
        if event["returned_at"] is not None:
            continue
        logged[key] = {**event, "returned_at": now.isoformat(), "counted": bool(threshold)}

    if logged != attempt.tab_events:
        attempt.tab_events = logged
        attempt.save(update_fields=["tab_events"])

    return bool(threshold and counted_tab_switches(attempt) >= threshold)


def counted_tab_switches(attempt):
    return sum(isinstance(event, dict) and event.get("counted", False) for event in attempt.tab_events.values())
