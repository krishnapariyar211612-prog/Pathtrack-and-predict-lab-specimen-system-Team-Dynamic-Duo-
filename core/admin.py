from django.contrib import admin

from .models import ActivityLog, AlertLog, Disease, Order, Patient, PatientNote, RejectionLog, Result, SpecimenRequirement, TestPanel, TestRequest


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ("mrn", "first_name", "last_name", "date_of_birth", "gender", "phone_number")
    search_fields = ("mrn", "first_name", "last_name", "phone_number", "email")


@admin.register(TestPanel)
class TestPanelAdmin(admin.ModelAdmin):
    list_display = ("name", "loinc_code")
    search_fields = ("name",)


@admin.register(SpecimenRequirement)
class SpecimenRequirementAdmin(admin.ModelAdmin):
    list_display = ("test_panel", "tube_type", "stability_hours", "temperature_requirement", "fasting_required")
    list_filter = ("tube_type", "fasting_required")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "patient", "ordering_physician", "status", "created_at", "collected_at")
    list_filter = ("status",)


@admin.register(Result)
class ResultAdmin(admin.ModelAdmin):
    list_display = ("test_panel", "value", "unit", "status", "logged_by", "reported_at")
    list_filter = ("status", "test_panel")


@admin.register(AlertLog)
class AlertLogAdmin(admin.ModelAdmin):
    list_display = ("result", "recipient", "sent_at", "viewed_at", "acknowledged_at")
    list_filter = ("recipient",)


@admin.register(RejectionLog)
class RejectionLogAdmin(admin.ModelAdmin):
    list_display = ("patient", "test_panel", "reason", "rejected_by", "rejected_at")
    list_filter = ("reason",)


@admin.register(PatientNote)
class PatientNoteAdmin(admin.ModelAdmin):
    list_display = ("patient", "author", "created_at")


@admin.register(Disease)
class DiseaseAdmin(admin.ModelAdmin):
    list_display = ("name", "patient", "status", "diagnosed_on", "recorded_by")
    list_filter = ("status",)
    search_fields = ("name", "patient__first_name", "patient__last_name", "patient__mrn")


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "action", "description")
    list_filter = ("action",)
    search_fields = ("description", "actor__username")
    ordering = ("-created_at",)


@admin.register(TestRequest)
class TestRequestAdmin(admin.ModelAdmin):
    list_display = ("full_name", "phone_number", "status", "referred_by", "created_at", "handled_by")
    list_filter = ("status",)
    search_fields = ("full_name", "phone_number", "email")