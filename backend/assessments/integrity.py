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
