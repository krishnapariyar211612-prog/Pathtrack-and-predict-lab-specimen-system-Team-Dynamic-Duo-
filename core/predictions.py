"""
Rule-based (non-ML) predictive helpers for PathTrack & Predict.

Everything here is a plain, explainable heuristic — no machine learning —
so staff can see exactly *why* something was flagged. This is meant as a
first step; a real ML model can be swapped in later without changing how
the rest of the app calls these functions.

Two predictions live here:

1. Specimen rejection risk — already existed as Order.get_rejection_risk()
   (time-elapsed vs. stability window). Left in models.py, untouched.
2. Clinical result risk — NEW: flags test panels in an order that are
   likely to come back abnormal, based on:
     a. A known/active condition clinically linked to that test
        (e.g. Diabetes -> HbA1c/FBS/RBS).
     b. A pattern of abnormal/critical results for that same test in the
        patient's history.
"""

from .models import Result

# Keyword links between a condition name and test panels where an
# abnormal result would be clinically expected / worth flagging.
CONDITION_TEST_LINKS = {
    "diabetes": ["hba1c", "blood sugar", "fbs", "rbs", "glucose"],
    "hypertension": ["lipid", "renal", "rft", "creatinine"],
    "thyroid": ["tsh", "thyroid"],
    "kidney": ["renal", "rft", "creatinine"],
    "liver": ["liver", "lft"],
    "asthma": [],
}

ABNORMAL_STATUSES = ("ABNORMAL", "CRITICAL", "POSITIVE")


def _linked_condition_reason(condition_name, panel_name):
    """Return a human-readable reason if condition_name is clinically linked
    to panel_name, else None."""
    condition_lower = condition_name.lower()
    panel_lower = panel_name.lower()
    for key, keywords in CONDITION_TEST_LINKS.items():
        if key in condition_lower:
            for kw in keywords:
                if kw in panel_lower:
                    return f"Patient has {condition_name} — abnormal {panel_name} is clinically expected"
    return None


def get_order_risk_flags(order):
    """
    Rule-based clinical risk flags for the test panels in this order.
    Returns a list of dicts: {"panel": TestPanel, "level": "HIGH"/"MODERATE", "reasons": [...]}
    Only test panels that don't already have a logged result are considered —
    this is meant to flag risk *before* the result comes in.
    """
    patient = order.patient
    active_conditions = list(patient.conditions.filter(status__in=["ACTIVE", "CHRONIC"]))
    already_resulted_panel_ids = set(order.results.values_list("test_panel_id", flat=True))

    flags = []
    for panel in order.test_panels.all():
        if panel.id in already_resulted_panel_ids:
            continue  # result already logged — nothing left to predict

        reasons = []
        for condition in active_conditions:
            reason = _linked_condition_reason(condition.name, panel.name)
            if reason:
                reasons.append(reason)

        past_results = (
            Result.objects
            .filter(order__patient=patient, test_panel=panel)
            .order_by("-reported_at")[:3]
        )
        abnormal_count = sum(1 for r in past_results if r.status in ABNORMAL_STATUSES)
        if past_results and abnormal_count >= 2:
            reasons.append(
                f"{abnormal_count} of the last {len(past_results)} {panel.name} results were abnormal/critical"
            )

        if reasons:
            level = "HIGH" if abnormal_count >= 2 else "MODERATE"
            flags.append({"panel": panel, "level": level, "reasons": reasons})

    return flags


def get_risk_flags_for_orders(orders):
    """Convenience: {order: [flags]} for a queryset/list of orders, orders with no flags omitted."""
    result = {}
    for order in orders:
        flags = get_order_risk_flags(order)
        if flags:
            result[order] = flags
    return result
