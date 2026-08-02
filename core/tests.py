from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.management import call_command
from django.test import Client, TestCase

from .models import AlertLog, Order, Patient, Result, SpecimenRequirement, TestPanel


class CriticalAlertSignalTests(TestCase):
    """The automated critical-value alert pipeline."""

    def setUp(self):
        self.doctor = User.objects.create_user("dr1", email="dr@example.com", password="pass12345")
        self.tech = User.objects.create_user("tech1", password="pass12345")
        self.panel = TestPanel.objects.create(name="Potassium", loinc_code="2823-3")
        self.patient = Patient.objects.create(
            first_name="Ram", last_name="Thapa", date_of_birth="1990-01-01", mrn="MRN001"
        )
        self.order = Order.objects.create(patient=self.patient, ordering_physician=self.doctor)

    def test_critical_result_creates_alert_and_sends_email(self):
        Result.objects.create(
            order=self.order, test_panel=self.panel, value="7.2", unit="mmol/L",
            status="CRITICAL", logged_by=self.tech,
        )
        self.assertEqual(AlertLog.objects.count(), 1)
        self.assertEqual(AlertLog.objects.first().recipient, self.doctor)
        self.assertEqual(len(mail.outbox), 1)

    def test_normal_result_does_not_create_alert(self):
        Result.objects.create(
            order=self.order, test_panel=self.panel, value="4.0", unit="mmol/L",
            status="NORMAL", logged_by=self.tech,
        )
        self.assertEqual(AlertLog.objects.count(), 0)

    def test_saving_same_critical_result_twice_does_not_duplicate_alert(self):
        result = Result.objects.create(
            order=self.order, test_panel=self.panel, value="7.2", unit="mmol/L",
            status="CRITICAL", logged_by=self.tech,
        )
        result.save()
        self.assertEqual(AlertLog.objects.count(), 1)


class RBACGroupTests(TestCase):
    """Role-Based Access Control setup and enforcement."""

    def test_create_roles_command_creates_three_groups(self):
        call_command("create_roles")
        names = set(Group.objects.values_list("name", flat=True))
        self.assertEqual(names, {"Lab Technician", "Doctor", "Front Desk"})

    def test_lab_technician_cannot_access_doctor_portal(self):
        call_command("create_roles")
        tech = User.objects.create_user("tech2", password="pass12345")
        tech.groups.add(Group.objects.get(name="Lab Technician"))
        client = Client()
        client.login(username="tech2", password="pass12345")
        response = client.get("/doctor/")
        self.assertEqual(response.status_code, 403)

    def test_doctor_can_access_doctor_portal(self):
        call_command("create_roles")
        doc = User.objects.create_user("doc2", password="pass12345")
        doc.groups.add(Group.objects.get(name="Doctor"))
        client = Client()
        client.login(username="doc2", password="pass12345")
        response = client.get("/doctor/")
        self.assertEqual(response.status_code, 200)


class SpecimenGuideEndpointTests(TestCase):
    """The search endpoint the frontend calls."""

    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user("frontdesk1", password="pass12345")
        self.panel = TestPanel.objects.create(name="CBC", loinc_code="58410-2")
        SpecimenRequirement.objects.create(
            test_panel=self.panel, tube_type="EDTA", stability_hours=24,
            temperature_requirement="Room Temperature", fasting_required=False,
        )
        self.client.login(username="frontdesk1", password="pass12345")
        

    def test_search_returns_matching_test(self):
        response = self.client.get("/guide/search/", {"test": "CB"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["tube_type"], "EDTA (Lavender Top)")

def test_search_with_no_query_returns_all_specimens(self):
    """Empty search shows everything added in admin (browse mode) — intentional design choice."""
    response = self.client.get("/guide/search/")
    data = response.json()
    self.assertEqual(len(data["results"]), 1)
    self.assertEqual(data["results"][0]["test_name"], "CBC")



class ResultListTests(TestCase):
    """The results page showing color-coded statuses."""

    def setUp(self):
        self.doctor = User.objects.create_user("dr3", password="pass12345")
        self.tech = User.objects.create_user("tech3", password="pass12345")
        self.panel = TestPanel.objects.create(name="Hemoglobin")
        self.patient = Patient.objects.create(
            first_name="Sita", last_name="Gurung", date_of_birth="1985-05-05", mrn="MRN099"
        )
        self.order = Order.objects.create(patient=self.patient, ordering_physician=self.doctor)
        Result.objects.create(
            order=self.order, test_panel=self.panel, value="13.5", unit="g/dL",
            status="NORMAL", logged_by=self.tech,
        )

    def test_result_list_shows_all_results(self):
        client = Client()
        client.login(username="tech3", password="pass12345")
        response = client.get("/results/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Hemoglobin")
        self.assertContains(response, "Normal")