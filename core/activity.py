"""
Tiny helper for writing to the system-wide ActivityLog.

Kept in its own module (rather than inline in views.py) so both views.py
and signals.py can import it without circular-import issues.
"""

def log_activity(user, action, description):
    """
    Writes one ActivityLog row.

    user: the acting User (or None for system-generated events).
    action: short machine-readable code, e.g. 'PATIENT_CREATE'.
    description: human-readable sentence shown in the admin activity feed.
    """
    # Lazy import prevents circular dependency crashes during Django loading sequence
    from .models import ActivityLog

    ActivityLog.objects.create(
        actor=user if (user is not None and getattr(user, "is_authenticated", True)) else None,
        action=action,
        description=description,
    )