from django.conf import settings
from django.db import models
from django.utils import timezone


class Patient(models.Model):
    """A patient a specimen/order belongs to."""
    GENDER_CHOICES = [("M", "Male"), ("F", "Female"), ("O", "Other")]
    DOCUMENT_CHOICES = [
        ("CITIZENSHIP", "Citizenship Certificate"),
        ("NATIONAL_ID", "National ID"),
        ("PASSPORT", "Passport"),
        ("BIRTH_CERT", "Birth Certificate"),
    ]

    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    date_of_birth = models.DateField()
    mrn = models.CharField("Medical Record Number", max_length=30, unique=True)
    phone_number = models.CharField(
        max_length=15, blank=True, default="",
        help_text="Nepali mobile format, e.g. 98XXXXXXXX or +977-98XXXXXXXX"
    )
    address = models.CharField(
        max_length=200, blank=True, default="",
        help_text="e.g. Ward No. 5, Kathmandu Metropolitan City, Bagmati Province"
    )
    photo = models.ImageField(upload_to="patient_photos/", blank=True, null=True)
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    document_type = models.CharField(max_length=20, choices=DOCUMENT_CHOICES, blank=True, default="")
    document_number = models.CharField(max_length=40, blank=True, default="")
    height_cm = models.PositiveIntegerField(null=True, blank=True, help_text="Height in centimeters")
    weight_kg = models.PositiveIntegerField(null=True, blank=True, help_text="Weight in kilograms")
    known_conditions = models.TextField(
        blank=True, default="",
        help_text="Known diseases/conditions, comma-separated, e.g. Type 2 Diabetes, Hypertension"
    )

    def __str__(self):
        return f"{self.first_name} {self.last_name} ({self.mrn})"

    def get_age(self):
        today = timezone.now().date()
        dob = self.date_of_birth
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


class TestPanel(models.Model):
    """A catalog of lab tests, e.g. CBC, HbA1c, PT/INR."""
    name = models.CharField(max_length=100, unique=True)
    loinc_code = models.CharField(
        "LOINC Code", max_length=20, blank=True,
        help_text="Standard LOINC code for interoperability, e.g. 58410-2 for CBC panel."
    )

    def __str__(self):
        return self.name


class SpecimenRequirement(models.Model):
    """
    Reference table powering the Interactive Specimen Acceptability Guide.
    One row per test, describing exactly how the specimen must be collected.
    """
    TUBE_CHOICES = [
        ("EDTA", "EDTA (Lavender Top)"),
        ("SODIUM_CITRATE", "Sodium Citrate (Light Blue Top)"),
        ("SST", "Serum Separator Tube (Gold/Tiger Top)"),
        ("HEPARIN", "Heparin (Green Top)"),
        ("FLUORIDE_OXALATE", "Fluoride Oxalate (Grey Top)"),
        ("RED_TOP", "Plain Red Top (No Additive)"),
    ]

    test_panel = models.OneToOneField(
        TestPanel, on_delete=models.CASCADE, related_name="specimen_requirement"
    )
    tube_type = models.CharField(max_length=30, choices=TUBE_CHOICES)
    stability_hours = models.PositiveIntegerField(
        help_text="How many hours the specimen remains stable after collection."
    )
    temperature_requirement = models.CharField(
        max_length=50, help_text="e.g. 'Room Temperature', 'Refrigerate 2-8°C', 'Frozen -20°C'"
    )
    fasting_required = models.BooleanField(default=False)
    notes = models.TextField(blank=True)

    def __str__(self):
        return f"Requirements for {self.test_panel.name}"


class Order(models.Model):
    """A clinician's order for one or more tests on a patient."""
    STATUS_CHOICES = [
        ("COLLECTED", "Collected"),
        ("IN_TRANSIT", "In Transit"),
        ("RECEIVED", "Received at Lab"),
        ("IN_TESTING", "In Testing"),
        ("COMPLETED", "Completed"),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="COLLECTED")
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="orders")
    ordering_physician = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders_placed"
    )
    test_panels = models.ManyToManyField(TestPanel, related_name="orders")
    created_at = models.DateTimeField(auto_now_add=True)
    collected_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Order #{self.pk} for {self.patient}"

    def get_report_id(self):
        """Human-friendly report/order identifier printed on the lab report, e.g. PTP-000042."""
        return f"PTP-{self.pk:06d}"

    def get_result_completion(self):
        """How many of the ordered test panels have at least one logged result: (resulted, total)."""
        total_panel_ids = set(self.test_panels.values_list("id", flat=True))
        resulted_panel_ids = set(self.results.values_list("test_panel_id", flat=True))
        resulted = total_panel_ids & resulted_panel_ids
        return len(resulted), len(total_panel_ids)

    def is_report_ready(self):
        """A lab report can only be finalized/printed once every ordered test has a result."""
        resulted, total = self.get_result_completion()
        return total > 0 and resulted == total

    def get_rejection_risk(self):
        if not self.collected_at:
            return {"level": "UNKNOWN", "label": "No collection time recorded", "percent": None}

        elapsed_hours = (timezone.now() - self.collected_at).total_seconds() / 3600

        stability_windows = [
            panel.specimen_requirement.stability_hours
            for panel in self.test_panels.all()
            if hasattr(panel, "specimen_requirement")
        ]

        if not stability_windows:
            return {"level": "UNKNOWN", "label": "No specimen requirement data", "percent": None}

        tightest_window = min(stability_windows)
        percent_elapsed = round((elapsed_hours / tightest_window) * 100, 1)
        capped_percent = min(percent_elapsed, 999)

        if percent_elapsed >= 100:
            hours_over = round(elapsed_hours - tightest_window, 1)
            if hours_over >= 24:
                label = f"Exceeded window by {round(hours_over / 24, 1)} days"
            else:
                label = f"Exceeded window by {hours_over}h"
            return {"level": "HIGH", "label": label, "percent": capped_percent}
        elif percent_elapsed >= 75:
            return {"level": "MODERATE", "label": "Approaching stability limit", "percent": capped_percent}
        else:
            return {"level": "LOW", "label": "Within safe window", "percent": capped_percent}


class Result(models.Model):
    """A single test result tied to an order, logged by a lab technician."""
    STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("NORMAL", "Normal"),
        ("ABNORMAL", "Abnormal"),
        ("CRITICAL", "Critical"),
        ("POSITIVE", "Positive"),
        ("NEGATIVE", "Negative"),
    ]

    FLAG_CHOICES = [
        ("", "— (within range)"),
        ("L", "L — Low"),
        ("H", "H — High"),
        ("LL", "LL — Critically Low"),
        ("HH", "HH — Critically High"),
    ]

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="results")
    test_panel = models.ForeignKey(TestPanel, on_delete=models.PROTECT, related_name="results")
    value = models.CharField(max_length=100)
    unit = models.CharField(max_length=30, blank=True)
    reference_range = models.CharField(
        max_length=60, blank=True, default="",
        help_text="e.g. '12 - 15' or '4,000 - 11,000'. Shown on the printed/downloaded lab report.",
    )
    flag = models.CharField(
        max_length=2, choices=FLAG_CHOICES, blank=True, default="",
        help_text="Optional High/Low flag shown next to the value on the report, like a real lab printout.",
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="PENDING")
    image = models.ImageField(
        upload_to="result_scans/", blank=True, null=True,
        help_text="Optional attachment, e.g. X-ray/ultrasound scan or a photo of a printed report."
    )
    logged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="results_logged"
    )
    reported_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.test_panel.name}: {self.value}{self.unit} [{self.status}]"


class AlertLog(models.Model):
    """Accountability trail for critical-value alerts."""
    result = models.ForeignKey(Result, on_delete=models.CASCADE, related_name="alerts")
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="alerts_received"
    )
    sent_at = models.DateTimeField(auto_now_add=True)
    viewed_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Alert for {self.result} -> {self.recipient}"


class RejectionLog(models.Model):
    """Tracks specimens rejected before/during analysis."""
    REASON_CHOICES = [
        ("WRONG_TUBE", "Wrong Tube Type"),
        ("HEMOLYZED", "Hemolyzed Sample"),
        ("CLOTTED", "Clotted Sample"),
        ("INSUFFICIENT_VOLUME", "Insufficient Volume"),
        ("MISLABELED", "Mislabeled / Unlabeled"),
        ("EXPIRED", "Expired / Stability Window Exceeded"),
        ("CONTAMINATED", "Contaminated Sample"),
        ("OTHER", "Other"),
    ]

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="rejections")
    test_panel = models.ForeignKey(
        TestPanel, on_delete=models.SET_NULL, null=True, blank=True, related_name="rejections"
    )
    reason = models.CharField(max_length=30, choices=REASON_CHOICES)
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="rejections_logged"
    )
    rejected_at = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-rejected_at"]

    def __str__(self):
        return f"Rejected: {self.patient} - {self.get_reason_display()}"


class PatientNote(models.Model):
    """Internal care-team note thread for a patient."""
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="patient_notes")
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"Note on {self.patient} by {self.author}"


class Disease(models.Model):
    """A structured, trackable diagnosis for a patient."""
    STATUS_CHOICES = [
        ("ACTIVE", "Active"),
        ("CHRONIC", "Chronic"),
        ("RESOLVED", "Resolved"),
    ]
    patient = models.ForeignKey(Patient, related_name="conditions", on_delete=models.CASCADE)
    name = models.CharField(max_length=150)
    diagnosed_on = models.DateField()
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="ACTIVE")
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="diseases_recorded"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-diagnosed_on"]

    def __str__(self):
        return f"{self.name} ({self.get_status_display()}) — {self.patient}"


class TestRequest(models.Model):
    """A request submitted by a member of the public through the landing page form."""
    STATUS_CHOICES = [
        ("NEW", "New — Not Yet Contacted"),
        ("CONTACTED", "Contacted"),
        ("CONVERTED", "Converted to Patient"),
        ("CLOSED", "Closed"),
    ]
    GENDER_CHOICES = [("M", "Male"), ("F", "Female"), ("O", "Other")]

    full_name = models.CharField(max_length=200)
    phone_number = models.CharField(
        max_length=20, help_text="Nepali mobile format, e.g. 98XXXXXXXX or +977-98XXXXXXXX"
    )
    email = models.EmailField(blank=True, default="")
    age = models.PositiveIntegerField(null=True, blank=True)
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES, blank=True, default="")
    tests_needed = models.TextField(
        help_text="Which test(s) are needed, e.g. 'CBC, Blood Sugar'."
    )
    referred_by = models.CharField(
        max_length=200, blank=True, default="",
        help_text="Doctor or hospital that referred them, if any."
    )
    message = models.TextField(blank=True, default="", help_text="Any additional notes from the requester.")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="NEW")
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="test_requests_handled",
    )
    patient = models.ForeignKey(
        Patient, on_delete=models.SET_NULL, null=True, blank=True, related_name="originating_requests",
        help_text="Set once this request has been converted into a real patient record.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.full_name} — {self.get_status_display()}"


class ActivityLog(models.Model):
    """
    System-wide audit trail. Every meaningful action writes one row here. 
    Only the superuser can view this feed.
    """
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="activity_log_entries",
        help_text="Who performed the action. Null for system-generated events.",
    )
    action = models.CharField(
        max_length=40,
        help_text="Short machine-readable action code, e.g. LOGIN, PATIENT_CREATE, RESULT_LOG.",
    )
    description = models.CharField(
        max_length=255,
        help_text="Human-readable summary shown in the activity feed.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        who = self.actor.username if self.actor else "system"
        return f"[{self.created_at:%Y-%m-%d %H:%M}] {who}: {self.description}"