from .models import AlertLog, TestRequest

STAFF_ROLE_NAMES = ["Front Desk", "Lab Technician", "Doctor"]


def alert_counts(request):
    """
    Makes 'unacknowledged_alert_count' available in every template automatically,
    without needing to pass it from every single view.
    """
    if request.user.is_authenticated:
        count = AlertLog.objects.filter(
            recipient=request.user, acknowledged_at__isnull=True
        ).count()
        return {"unacknowledged_alert_count": count}
    return {"unacknowledged_alert_count": 0}


def test_request_counts(request):
    """Makes 'new_test_request_count' available everywhere — badge for the staff sidebar."""
    if request.user.is_authenticated:
        return {"new_test_request_count": TestRequest.objects.filter(status="NEW").count()}
    return {"new_test_request_count": 0}


def current_role(request):
    """Makes 'current_user_role' (e.g. 'Superuser', 'Lab Technician', '—') available everywhere."""
    if not request.user.is_authenticated:
        return {"current_user_role": None}
    if request.user.is_superuser:
        return {"current_user_role": "Superuser"}
    group = request.user.groups.filter(name__in=STAFF_ROLE_NAMES).first()
    return {"current_user_role": group.name if group else None}