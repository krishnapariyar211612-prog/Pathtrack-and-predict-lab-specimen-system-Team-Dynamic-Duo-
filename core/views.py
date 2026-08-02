from django.contrib import messages
from django.contrib.auth import logout as django_logout
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.models import Group, User
from django.core.paginator import Paginator
from django.db.models import Avg, ExpressionWrapper, F, DurationField
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
import csv
from django.http import HttpResponse

from .activity import log_activity
from .forms import DiseaseForm, OrderForm, PatientForm, ResultForm, RoleChangeForm, SignUpForm, TestRequestForm, TestRequestStatusForm
from .pdf_utils import build_qr_data_uri, render_to_pdf_bytes
from .predictions import get_risk_flags_for_orders

STAFF_ROLE_NAMES = ["Front Desk", "Lab Technician", "Doctor"]


def superuser_required(view_func):
    """
    Shorthand: only the superuser (lab administrator) may access this view.
    Anonymous visitors are sent to the login page; logged-in staff who
    aren't the superuser get a 403 instead of being redirected in a loop.
    """
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_superuser:
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied("Only the administrator account can access this page.")
        return view_func(request, *args, **kwargs)
    return _wrapped


def _user_role(user):
    """Returns the display name of a staff user's role group, or 'Superuser' / '—'."""
    if user.is_superuser:
        return "Superuser"
    group = user.groups.filter(name__in=STAFF_ROLE_NAMES).first()
    return group.name if group else "—"

@login_required
def export_results_csv(request):
    """Exports every Result as a downloadable CSV — no external libraries needed."""
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="pathtrack_results.csv"'

    writer = csv.writer(response)
    writer.writerow(["Patient", "MRN", "Test", "Value", "Unit", "Status", "Reported At"])

    results = Result.objects.select_related("test_panel", "order__patient").order_by("-reported_at")
    for r in results:
        writer.writerow([
            str(r.order.patient), r.order.patient.mrn, r.test_panel.name,
            r.value, r.unit, r.get_status_display(), r.reported_at,
        ])

    return response

from .models import ActivityLog, AlertLog, Disease, Order, Patient, PatientNote, Result, SpecimenRequirement, TestPanel, TestRequest


@superuser_required
def signup(request):
    """
    Admin-only staff account creation, with a role selector (Front Desk /
    Lab Tech / Doctor). There is no public self-signup any more — only the
    superuser (lab administrator) can create accounts, and the account
    only gets access to whatever the administrator grants it here.
    """
    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            log_activity(
                request.user, "STAFF_CREATE",
                f"{request.user.username} created staff account '{user.username}' with role {form.cleaned_data['role']}.",
            )
            messages.success(request, f"Account '{user.username}' created with role {form.cleaned_data['role']}.")
            return redirect("user-list")
    else:
        form = SignUpForm()

    return render(request, "core/signup.html", {"form": form})


@superuser_required
def user_list(request):
    """
    Manage Staff page (superuser only): every account in the system, its
    role, and whether it's active — plus a link to create a new account.
    This is how the administrator grants access; nobody can self-register.
    """
    users = User.objects.exclude(pk=request.user.pk).order_by("username")
    rows = [
        {
            "user": u,
            "role": _user_role(u),
            "role_form": RoleChangeForm(initial={"role": _user_role(u)}),
        }
        for u in users
    ]
    return render(request, "core/user_list.html", {"rows": rows})


@superuser_required
def user_set_role(request, user_id):
    """Reassigns a staff member's role (Front Desk / Lab Technician / Doctor)."""
    target = get_object_or_404(User, pk=user_id)
    if request.method == "POST":
        form = RoleChangeForm(request.POST)
        if form.is_valid():
            new_role = form.cleaned_data["role"]
            old_role = _user_role(target)
            target.groups.remove(*target.groups.filter(name__in=STAFF_ROLE_NAMES))
            group, _ = Group.objects.get_or_create(name=new_role)
            target.groups.add(group)
            log_activity(
                request.user, "ROLE_CHANGE",
                f"{request.user.username} changed {target.username}'s role from {old_role} to {new_role}.",
            )
            messages.success(request, f"{target.username}'s role is now {new_role}.")
    return redirect("user-list")


@superuser_required
def user_toggle_active(request, user_id):
    """Activates or deactivates a staff account — an inactive account can't log in."""
    target = get_object_or_404(User, pk=user_id)
    if request.method == "POST":
        if target.pk == request.user.pk:
            messages.error(request, "You can't deactivate your own account.")
            return redirect("user-list")
        target.is_active = not target.is_active
        target.save(update_fields=["is_active"])
        state = "activated" if target.is_active else "deactivated"
        log_activity(request.user, "ACCOUNT_STATUS", f"{request.user.username} {state} account '{target.username}'.")
        messages.success(request, f"'{target.username}' has been {state}.")
    return redirect("user-list")


@superuser_required
def activity_log(request):
    """
    Superuser-only feed of everything happening in the system: logins,
    patient/order/result changes, alerts, staff account and role
    management — the full activity trail across every user.
    """
    entries = ActivityLog.objects.select_related("actor").all()

    actor_id = request.GET.get("user", "").strip()
    if actor_id:
        entries = entries.filter(actor_id=actor_id)

    action = request.GET.get("action", "").strip()
    if action:
        entries = entries.filter(action=action)

    paginator = Paginator(entries, 40)
    page = paginator.get_page(request.GET.get("page"))

    return render(request, "core/activity_log.html", {
        "page": page,
        "all_users": User.objects.order_by("username"),
        "all_actions": ActivityLog.objects.order_by().values_list("action", flat=True).distinct(),
        "selected_user": actor_id,
        "selected_action": action,
    })


def _count_high_risk_specimens():
    """
    Rule-based prediction: how many collected-but-not-yet-completed orders
    have exceeded (or are about to exceed) their specimen stability window.
    Used by both the dashboard and its live-polling API.
    """
    pending_orders = (
        Order.objects
        .filter(collected_at__isnull=False)
        .exclude(status="COMPLETED")
        .prefetch_related("test_panels__specimen_requirement")
    )
    return sum(1 for order in pending_orders if order.get_rejection_risk()["level"] == "HIGH")


def home(request):
    """
    '/' serves two different pages depending on who's looking:
      - Anonymous visitor -> the public landing page explaining what
        PathTrack & Predict does, with a 'Request a Lab Test' form link.
      - Logged-in staff -> the internal operational dashboard (unchanged).
    """
    if not request.user.is_authenticated:
        return render(request, "core/landing.html")

    from django.utils import timezone
    today = timezone.now().date()

    critical_today = Result.objects.filter(status="CRITICAL", reported_at__date=today).count()
    pending_alerts = AlertLog.objects.filter(acknowledged_at__isnull=True).count()
    total_patients = Patient.objects.count()
    rejections_this_week = RejectionLog.objects.filter(
        rejected_at__date__gte=today - timezone.timedelta(days=7)
    ).count()
    high_risk_specimens = _count_high_risk_specimens()

    stats = {
        "critical_today": critical_today,
        "pending_alerts": pending_alerts,
        "total_patients": total_patients,
        "rejections_this_week": rejections_this_week,
        "high_risk_specimens": high_risk_specimens,
    }
    return render(request, "core/home.html", {"stats": stats})


def request_test(request):
    """
    Public 'Request a Lab Test' form — no login needed. Anyone visiting the
    site (a patient, or someone their doctor told to get tested) can fill
    this in. It's saved as a TestRequest and shows up in the staff queue
    at /test-requests/ for Front Desk to follow up on.
    """
    if request.method == "POST":
        form = TestRequestForm(request.POST)
        if form.is_valid():
            test_request = form.save()
            log_activity(
                None, "TEST_REQUEST",
                f"New public test request from {test_request.full_name} ({test_request.phone_number}).",
            )
            return render(request, "core/request_test_success.html", {"test_request": test_request})
    else:
        form = TestRequestForm()

    return render(request, "core/request_test.html", {"form": form})


@login_required
def dashboard_stats_api(request):
    """
    JSON feed powering the live dashboard.
    Polled every few seconds by home.html so the numbers and the
    recent-activity feed update without a page reload.
    """
    today = timezone.now().date()

    critical_today = Result.objects.filter(status="CRITICAL", reported_at__date=today).count()
    pending_alerts = AlertLog.objects.filter(acknowledged_at__isnull=True).count()
    total_patients = Patient.objects.count()
    rejections_this_week = RejectionLog.objects.filter(
        rejected_at__date__gte=today - timezone.timedelta(days=7)
    ).count()
    high_risk_specimens = _count_high_risk_specimens()

    recent_results = (
        Result.objects.select_related("test_panel", "order__patient")
        .order_by("-reported_at")[:5]
    )
    recent_rejections = (
        RejectionLog.objects.select_related("patient", "test_panel")
        .order_by("-rejected_at")[:5]
    )

    activity = []
    for r in recent_results:
        activity.append({
            "type": "result",
            "status": r.status,
            "text": f"{r.test_panel.name} result logged for {r.order.patient} — {r.get_status_display()}",
            "timestamp": r.reported_at.isoformat(),
        })
    for rej in recent_rejections:
        activity.append({
            "type": "rejection",
            "status": "REJECTED",
            "text": f"Specimen rejected for {rej.patient} — {rej.get_reason_display()}",
            "timestamp": rej.rejected_at.isoformat(),
        })

    activity.sort(key=lambda x: x["timestamp"], reverse=True)

    return JsonResponse({
        "stats": {
            "critical_today": critical_today,
            "pending_alerts": pending_alerts,
            "total_patients": total_patients,
            "rejections_this_week": rejections_this_week,
            "high_risk_specimens": high_risk_specimens,
        },
        "activity": activity[:6],
        "server_time": timezone.now().isoformat(),
    })


def custom_logout(request):
    """Logs the user out and shows a simple confirmation page."""
    django_logout(request)
    return render(request, "core/logged_out.html")


@login_required
def patient_detail(request, patient_id):
    """
    Full patient profile page — general info, contact, test/result history,
    known conditions, and an internal care-team note thread — modeled after
    a clinical dashboard view but built with real, working data only.
    """
    patient = get_object_or_404(Patient, pk=patient_id)

    if request.method == "POST" and "message" in request.POST:
        message = request.POST.get("message", "").strip()
        if message:
            PatientNote.objects.create(patient=patient, author=request.user, message=message)
        return redirect("patient-detail", patient_id=patient.id)

    results = (
        Result.objects.filter(order__patient=patient)
        .select_related("test_panel", "order")
        .order_by("-reported_at")
    )
    rejections = (
        RejectionLog.objects.filter(patient=patient)
        .select_related("test_panel")
        .order_by("-rejected_at")
    )
    notes = patient.notes.select_related("author").all()
    completed = results.exclude(status="PENDING")
    pending = results.filter(status="PENDING")
    orders = (
        patient.orders.prefetch_related("test_panels", "results")
        .order_by("-created_at")
    )
    conditions = patient.conditions.all()

    return render(request, "core/patient_detail.html", {
        "patient": patient,
        "age": patient.get_age(),
        "completed_results": completed,
        "pending_results": pending,
        "rejections": rejections,
        "notes": notes,
        "orders": orders,
        "conditions": conditions,
        "disease_form": DiseaseForm(),
    })


@login_required
def patient_list(request):
    """Patient list page — shown at /patients/. Supports ?q= search by name, MRN, or phone."""
    patients = Patient.objects.all().order_by("last_name")
    query = request.GET.get("q", "").strip()
    if query:
        from django.db.models import Q
        patients = patients.filter(
            Q(first_name__icontains=query) | Q(last_name__icontains=query)
            | Q(mrn__icontains=query) | Q(phone_number__icontains=query)
        )
    return render(request, "core/patient_list.html", {"patients": patients, "query": query})


@login_required
@permission_required('core.add_patient', raise_exception=True)
def patient_create(request):
    """'Add Patient' form at /patients/add/, backed by a real ModelForm."""
    if request.method == "POST":
        form = PatientForm(request.POST, request.FILES)
        if form.is_valid():
            patient = form.save()
            log_activity(request.user, "PATIENT_CREATE", f"{request.user.username} added patient {patient}.")
            messages.success(request, "Patient added.")
            return redirect("patient_list")
    else:
        form = PatientForm()

    return render(request, "core/patient_form.html", {"form": form, "is_edit": False})


@login_required
@permission_required('core.change_patient', raise_exception=True)
def patient_edit(request, patient_id):
    """Edit an existing patient's record."""
    patient = get_object_or_404(Patient, pk=patient_id)
    if request.method == "POST":
        form = PatientForm(request.POST, request.FILES, instance=patient)
        if form.is_valid():
            form.save()
            log_activity(request.user, "PATIENT_EDIT", f"{request.user.username} edited patient {patient}.")
            messages.success(request, "Patient updated.")
            return redirect("patient-detail", patient_id=patient.id)
    else:
        form = PatientForm(instance=patient)

    return render(request, "core/patient_form.html", {"form": form, "is_edit": True, "patient": patient})


@login_required
@permission_required('core.delete_patient', raise_exception=True)
def patient_delete(request, patient_id):
    """Confirm-then-delete a patient record."""
    patient = get_object_or_404(Patient, pk=patient_id)
    if request.method == "POST":
        name = str(patient)
        patient.delete()
        log_activity(request.user, "PATIENT_DELETE", f"{request.user.username} deleted patient record for {name}.")
        messages.success(request, f"Deleted patient record for {name}.")
        return redirect("patient_list")
    return render(request, "core/patient_confirm_delete.html", {"patient": patient})


@login_required
@permission_required('core.add_order', raise_exception=True)
def order_create(request, patient_id):
    """Places a new test order for a patient — front desk / lab staff use."""
    patient = get_object_or_404(Patient, pk=patient_id)
    if request.method == "POST":
        form = OrderForm(request.POST)
        if form.is_valid():
            order = form.save(commit=False)
            order.patient = patient
            order.save()
            form.save_m2m()
            log_activity(
                request.user, "ORDER_CREATE",
                f"{request.user.username} placed order #{order.pk} for {patient}, "
                f"assigned to Dr. {order.ordering_physician.get_full_name() or order.ordering_physician.username}.",
            )
            messages.success(request, "Order created.")
            return redirect("patient-detail", patient_id=patient.id)
    else:
        form = OrderForm()

    no_doctors = not form.fields["ordering_physician"].queryset.exists()
    return render(request, "core/order_form.html", {"form": form, "patient": patient, "no_doctors": no_doctors})


@login_required
@permission_required('core.add_result', raise_exception=True)
def result_create(request, order_id):
    """Logs a test result against an order — lab technician use."""
    order = get_object_or_404(Order, pk=order_id)
    if request.method == "POST":
        form = ResultForm(request.POST, request.FILES, order=order)
        if form.is_valid():
            result = form.save(commit=False)
            result.order = order
            result.logged_by = request.user
            result.save()
            log_activity(
                request.user, "RESULT_LOG",
                f"{request.user.username} logged {result.test_panel.name} result for {order.patient} "
                f"— {result.get_status_display()}.",
            )

            if order.is_report_ready() and order.status != "COMPLETED":
                order.status = "COMPLETED"
                order.save(update_fields=["status"])
                log_activity(
                    request.user, "ORDER_COMPLETE",
                    f"Order #{order.pk} for {order.patient} is fully resulted — lab report ready to print.",
                )

            messages.success(request, "Result logged.")
            return redirect("patient-detail", patient_id=order.patient.id)
    else:
        form = ResultForm(order=order)

    return render(request, "core/result_form.html", {"form": form, "order": order})


@login_required
@permission_required('core.view_order', raise_exception=True)
def lab_report(request, order_id):
    """
    Printable, finalized lab report for one order — available to Front Desk,
    Lab Technician, and Doctor once every ordered test has a result.
    """
    order = get_object_or_404(
        Order.objects.select_related("patient", "ordering_physician").prefetch_related(
            "test_panels", "results__test_panel", "results__logged_by"
        ),
        pk=order_id,
    )
    results = order.results.select_related("test_panel", "logged_by").order_by("test_panel__name")
    resulted_panel_ids = set(results.values_list("test_panel_id", flat=True))
    pending_panels = [tp for tp in order.test_panels.all() if tp.id not in resulted_panel_ids]
    resulted, total = order.get_result_completion()

    return render(request, "core/lab_report.html", {
        "order": order,
        "patient": order.patient,
        "results": results,
        "pending_panels": pending_panels,
        "is_report_ready": order.is_report_ready(),
        "resulted": resulted,
        "total": total,
    })


@login_required
@permission_required('core.view_order', raise_exception=True)
def lab_report_download(request, order_id):
    """
    Generates the same lab report as a downloadable PDF, styled as a proper
    lab letterhead (patient panel, TEST/VALUE/UNIT/REFERENCE table with
    high/low flags, QR verification code, sign-off, and disclaimer) — the
    file any Front Desk, Lab Technician, or Doctor user can hand to a patient.
    """
    order = get_object_or_404(
        Order.objects.select_related("patient", "ordering_physician").prefetch_related(
            "test_panels", "results__test_panel", "results__logged_by"
        ),
        pk=order_id,
    )
    results = order.results.select_related("test_panel", "logged_by").order_by("test_panel__name")
    resulted_panel_ids = set(results.values_list("test_panel_id", flat=True))
    pending_panels = [tp for tp in order.test_panels.all() if tp.id not in resulted_panel_ids]
    resulted, total = order.get_result_completion()
    is_report_ready = order.is_report_ready()

    qr_data_uri = build_qr_data_uri(
        f"PathTrack & Predict Lab Report\n"
        f"Report ID: {order.get_report_id()}\n"
        f"Patient: {order.patient.first_name} {order.patient.last_name} (MRN {order.patient.mrn})\n"
        f"Generated: {timezone.now():%Y-%m-%d %H:%M}"
    )

    pdf_bytes = render_to_pdf_bytes("core/lab_report_pdf.html", {
        "order": order,
        "patient": order.patient,
        "results": results,
        "pending_panels": pending_panels,
        "is_report_ready": is_report_ready,
        "resulted": resulted,
        "total": total,
        "generated_at": timezone.now(),
        "qr_data_uri": qr_data_uri,
    })

    log_activity(
        request.user, "REPORT_DOWNLOAD",
        f"{request.user.username} downloaded the lab report PDF for Order #{order.pk} ({order.patient}).",
    )

    filename = f"LabReport_{order.patient.mrn}_{order.get_report_id()}.pdf"
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@login_required
def disease_add(request, patient_id):
    """Adds a structured condition/diagnosis record to a patient."""
    patient = get_object_or_404(Patient, pk=patient_id)
    if request.method == "POST":
        form = DiseaseForm(request.POST)
        if form.is_valid():
            disease = form.save(commit=False)
            disease.patient = patient
            disease.recorded_by = request.user
            disease.save()
            log_activity(
                request.user, "CONDITION_ADD",
                f"{request.user.username} added condition '{disease.name}' to {patient}.",
            )
            messages.success(request, "Condition added.")
    return redirect("patient-detail", patient_id=patient.id)


@login_required
def disease_delete(request, patient_id, disease_id):
    """Removes a condition record from a patient."""
    disease = get_object_or_404(Disease, pk=disease_id, patient_id=patient_id)
    if request.method == "POST":
        name = disease.name
        disease.delete()
        log_activity(request.user, "CONDITION_DELETE", f"{request.user.username} removed condition '{name}' from patient #{patient_id}.")
        messages.success(request, "Condition removed.")
    return redirect("patient-detail", patient_id=patient_id)


@login_required
def result_list(request):
    """
    Shows every result with a color-coded badge by status —
    demonstrates how the system visually reacts to each outcome type.
    """
    results = Result.objects.select_related("test_panel", "order__patient").order_by("-reported_at")
    return render(request, "core/result_list.html", {"results": results})


@login_required
def specimen_guide_page(request):
    """Renders the search UI; the UI itself calls specimen_guide_search() below via fetch()."""
    return render(request, "core/specimen_guide.html")


@login_required
def specimen_guide_search(request):
    """
    Interactive Specimen Acceptability Guide.
    GET /guide/search/?test=CBC  -> filtered results
    GET /guide/search/            -> ALL specimen requirements (browse mode)
    """
    query = request.GET.get("test", "").strip()

    panels = TestPanel.objects.select_related("specimen_requirement")
    if query:
        panels = panels.filter(name__icontains=query)
    panels = panels.order_by("name")[:50]

    results = []
    for panel in panels:
        req = getattr(panel, "specimen_requirement", None)
        if not req:
            continue
        results.append({
            "test_name": panel.name,
            "loinc_code": panel.loinc_code,
            "tube_type": req.get_tube_type_display(),
            "stability_hours": req.stability_hours,
            "temperature_requirement": req.temperature_requirement,
            "fasting_required": req.fasting_required,
            "notes": req.notes,
        })

    return JsonResponse({"results": results})


@login_required
def acknowledge_alert(request, alert_id):
    """Doctor acknowledges a critical alert — records viewed_at / acknowledged_at."""
    alert = get_object_or_404(AlertLog, pk=alert_id, recipient=request.user)

    if alert.viewed_at is None:
        alert.viewed_at = timezone.now()

    if request.method == "POST":
        alert.acknowledged_at = timezone.now()
        log_activity(
            request.user, "ALERT_ACK",
            f"{request.user.username} acknowledged critical alert for {alert.result.order.patient} "
            f"({alert.result.test_panel.name}).",
        )

    alert.save()
    return JsonResponse({
        "alert_id": alert.id,
        "viewed_at": alert.viewed_at,
        "acknowledged_at": alert.acknowledged_at,
    })


@login_required
@permission_required('core.view_alertlog', raise_exception=True)
def doctor_portal(request):
    """
    A doctor's home base: critical alerts needing acknowledgement, plus the
    patients/orders/results tied to them as ordering physician.
    """
    alerts = (
        AlertLog.objects
        .filter(recipient=request.user)
        .select_related("result__test_panel", "result__order__patient")
        .order_by("-sent_at")
    )

    my_orders = (
        Order.objects
        .filter(ordering_physician=request.user)
        .select_related("patient")
        .prefetch_related("test_panels", "results")
        .order_by("-created_at")
    )

    my_results = (
        Result.objects
        .filter(order__ordering_physician=request.user)
        .select_related("test_panel", "order__patient")
        .order_by("-reported_at")[:20]
    )

    my_patient_count = my_orders.values("patient_id").distinct().count()

    return render(request, "core/doctor_portal.html", {
        "alerts": alerts,
        "my_orders": my_orders[:20],
        "my_results": my_results,
        "my_order_count": my_orders.count(),
        "my_patient_count": my_patient_count,
    })


@login_required
def tat_dashboard(request):
    """Renders the chart shell; the chart itself is populated by tat_data() via fetch()."""
    return render(request, "core/tat_dashboard.html")


@login_required
def tat_data(request):
    """JSON feed for the TAT dashboard: avg hours collection -> reporting, per test."""
    duration = ExpressionWrapper(
        F("reported_at") - F("order__collected_at"), output_field=DurationField()
    )
    rows = (
        Result.objects
        .filter(order__collected_at__isnull=False)
        .annotate(tat=duration)
        .values("test_panel__name")
        .annotate(avg_tat=Avg("tat"))
        .order_by("test_panel__name")
    )

    labels, avg_hours = [], []
    for row in rows:
        labels.append(row["test_panel__name"])
        avg_hours.append(round(row["avg_tat"].total_seconds() / 3600, 2) if row["avg_tat"] else 0)

    return JsonResponse({"labels": labels, "avg_hours": avg_hours})


@login_required
def specimen_risk_dashboard(request):
    """
    Predictive view — the 'Predict' half of PathTrack & Predict. Two
    rule-based (non-ML) predictions, both fully explainable:
      1. Specimen rejection risk: elapsed time vs. stability window.
      2. Clinical result risk: test panels likely to come back abnormal,
         based on known conditions and the patient's result history.
    """
    orders = (
        Order.objects
        .filter(collected_at__isnull=False)
        .select_related("patient")
        .prefetch_related("test_panels__specimen_requirement")
        .order_by("-collected_at")
    )
    order_risks = [
        {"order": order, "risk": order.get_rejection_risk()}
        for order in orders
    ]

    pending_orders = (
        Order.objects
        .exclude(status="COMPLETED")
        .select_related("patient")
        .prefetch_related("test_panels", "results", "patient__conditions")
        .order_by("-created_at")
    )
    clinical_risk_flags = get_risk_flags_for_orders(pending_orders)

    return render(request, "core/specimen_risk.html", {
        "order_risks": order_risks,
        "clinical_risk_flags": clinical_risk_flags,
    })
@login_required
def print_specimen_label(request, patient_id):
    """Printable specimen label for a patient's most recent order."""
    patient = get_object_or_404(Patient, pk=patient_id)
    order = patient.orders.order_by("-created_at").first()
    return render(request, "core/specimen_label.html", {"patient": patient, "order": order})

from .models import RejectionLog

@login_required
def rejection_list(request):
    """All logged specimen rejections, most recent first."""
    rejections = RejectionLog.objects.select_related("patient", "test_panel", "rejected_by").all()
    return render(request, "core/rejection_list.html", {"rejections": rejections})


@login_required
def rejection_create(request):
    """Log a new specimen rejection."""
    if request.method == "POST":
        patient_id = request.POST.get("patient")
        test_panel_id = request.POST.get("test_panel") or None
        rejection = RejectionLog.objects.create(
            patient_id=patient_id,
            test_panel_id=test_panel_id,
            reason=request.POST.get("reason"),
            rejected_by=request.user,
            notes=request.POST.get("notes", "").strip(),
        )
        log_activity(
            request.user, "REJECTION_LOG",
            f"{request.user.username} logged specimen rejection for {rejection.patient} — {rejection.get_reason_display()}.",
        )
        return redirect("rejection-list")

    patients = Patient.objects.all().order_by("last_name")
    test_panels = TestPanel.objects.all().order_by("name")
    return render(request, "core/rejection_form.html", {"patients": patients, "test_panels": test_panels})


@login_required
def test_request_list(request):
    """
    Staff-side queue (normally Front Desk) of every 'Request a Lab Test'
    form submitted publicly. This is how a request from the public landing
    page reaches the people who actually handle it.
    """
    requests_qs = TestRequest.objects.select_related("handled_by", "patient").all()

    status_filter = request.GET.get("status", "").strip()
    if status_filter:
        requests_qs = requests_qs.filter(status=status_filter)

    return render(request, "core/test_request_list.html", {
        "requests": requests_qs,
        "status_choices": TestRequest.STATUS_CHOICES,
        "selected_status": status_filter,
        "status_form": TestRequestStatusForm(),
    })


@login_required
def test_request_update(request, request_id):
    """Staff marks a public test request as Contacted / Closed (or back to New)."""
    test_request = get_object_or_404(TestRequest, pk=request_id)
    if request.method == "POST":
        form = TestRequestStatusForm(request.POST)
        if form.is_valid():
            new_status = form.cleaned_data["status"]
            test_request.status = new_status
            test_request.handled_by = request.user
            test_request.save(update_fields=["status", "handled_by"])
            log_activity(
                request.user, "TEST_REQUEST_UPDATE",
                f"{request.user.username} marked {test_request.full_name}'s request as {test_request.get_status_display()}.",
            )
            messages.success(request, f"Request from {test_request.full_name} marked as {test_request.get_status_display()}.")
    return redirect("test-request-list")


@login_required
@permission_required('core.add_patient', raise_exception=True)
def test_request_convert(request, request_id):
    """
    Turns a public test request into a real Patient record (same
    permission as adding a patient normally), then sends the staff member
    straight to 'Add Order' for that patient so they can pick the tests.
    The request is marked CONVERTED and linked to the new patient.
    """
    test_request = get_object_or_404(TestRequest, pk=request_id)

    if test_request.patient_id:
        messages.info(request, "This request has already been converted.")
        return redirect("patient-detail", patient_id=test_request.patient_id)

    if request.method == "POST":
        name_parts = test_request.full_name.strip().split(" ", 1)
        first_name = name_parts[0]
        last_name = name_parts[1] if len(name_parts) > 1 else ""
        mrn = f"REQ-{test_request.pk:06d}"

        patient = Patient.objects.create(
            first_name=first_name,
            last_name=last_name,
            date_of_birth=timezone.now().date(),  # placeholder — front desk should correct this on the patient's Edit page
            mrn=mrn,
            phone_number=test_request.phone_number,
            email=test_request.email,
            gender=test_request.gender,
            known_conditions=test_request.tests_needed,
        )
        test_request.patient = patient
        test_request.status = "CONVERTED"
        test_request.handled_by = request.user
        test_request.save(update_fields=["patient", "status", "handled_by"])

        log_activity(
            request.user, "TEST_REQUEST_CONVERT",
            f"{request.user.username} converted {test_request.full_name}'s request into patient record {patient}.",
        )
        messages.success(
            request,
            f"Created patient record for {patient}. Please confirm their date of birth on the Edit page, "
            f"then place the order.",
        )
        return redirect("order-create", patient_id=patient.id)

    return render(request, "core/test_request_convert.html", {"test_request": test_request})
