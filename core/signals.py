from django.contrib.auth.signals import user_logged_in
from django.core.mail import send_mail
from django.db.models.signals import post_save
from django.dispatch import receiver

from .activity import log_activity
from .models import AlertLog, Result


@receiver(user_logged_in)
def log_user_login(sender, request, user, **kwargs):
    """Records every successful login in the system-wide activity log."""
    log_activity(user, "LOGIN", f"{user.username} logged in.")


@receiver(post_save, sender=Result)
def trigger_critical_alert(sender, instance: Result, created, **kwargs):
    """
    The moment a Result is saved with status='CRITICAL':
      1. Creates an AlertLog row.
      2. Sends a notification to the ordering physician.
    """
    if instance.status != "CRITICAL":
        return

    physician = instance.order.ordering_physician

    already_alerted = AlertLog.objects.filter(result=instance, recipient=physician).exists()
    if already_alerted:
        return

    AlertLog.objects.create(result=instance, recipient=physician)

    log_activity(
        instance.logged_by,
        "CRITICAL_ALERT",
        f"Critical result for {instance.order.patient} on {instance.test_panel.name} "
        f"triggered an alert to {physician.username}.",
    )

    send_mail(
        subject=f"CRITICAL VALUE ALERT — {instance.test_panel.name}",
        message=(
            f"Patient: {instance.order.patient}\n"
            f"Test: {instance.test_panel.name}\n"
            f"Result: {instance.value} {instance.unit}\n\n"
            f"This result has been flagged CRITICAL and requires immediate review.\n"
            f"Log in to PathTrack & Predict to acknowledge this alert."
        ),
        from_email=None,
        recipient_list=[physician.email] if physician.email else [],
        fail_silently=True,
    )