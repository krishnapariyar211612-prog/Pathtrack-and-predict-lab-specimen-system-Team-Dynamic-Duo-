import random
from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import (
    AlertLog, Disease, Order, Patient, PatientNote, RejectionLog,
    Result, SpecimenRequirement, TestPanel,
)


class Command(BaseCommand):
    """
    One-command setup for a realistic demo of a Nepali diagnostic lab:
      - Creates the Front Desk / Lab Technician / Doctor role groups + permissions
      - Creates a demo user for each role (and a superuser) so you can log in immediately
      - Seeds a broad set of test panels (general + Nepal-specific) with specimen requirements
      - Creates realistic Nepali patients (Kathmandu-valley addresses, Nepali phone numbers)
      - Places orders in a mix of workflow states, logs results (including a CRITICAL one
        to demonstrate the alert pipeline), logs a rejected specimen, adds conditions,
        and leaves a couple of care-team notes.

    Usage: python manage.py seed_demo [--flush]
    """
    help = "Seed a full realistic demo dataset for a Nepal diagnostic lab (roles, patients, orders, results)."

    NEPALI_FIRST = ["Sabin", "Anjali", "Bishal", "Nirmala", "Rajesh", "Sunita", "Prakash",
                     "Kabita", "Suman", "Manisha", "Dipesh", "Sarita", "Kiran", "Puja", "Rojina"]
    NEPALI_LAST = ["Shrestha", "Gurung", "Tamang", "Rai", "Magar", "Thapa", "Karki",
                   "Adhikari", "Poudel", "Maharjan", "Lama", "Basnet", "Khadka", "Bhattarai"]
    ADDRESSES = [
        "Ward No. 5, Kathmandu Metropolitan City, Bagmati Province",
        "Ward No. 12, Lalitpur Metropolitan City, Bagmati Province",
        "Ward No. 3, Bhaktapur Municipality, Bagmati Province",
        "Ward No. 8, Pokhara Metropolitan City, Gandaki Province",
        "Ward No. 2, Biratnagar Metropolitan City, Koshi Province",
        "Ward No. 6, Butwal Sub-Metropolitan City, Lumbini Province",
        "Ward No. 1, Dharan Sub-Metropolitan City, Koshi Province",
    ]

    GENERIC_PANELS = [
        ("Complete Blood Count (CBC)", "58410-2", "EDTA", 24, "Room Temperature", False,
         "Mix gently by inversion, do not shake — routine screening test"),
        ("Random Blood Sugar (RBS)", "2345-7", "FLUORIDE_OXALATE", 24, "Room Temperature", False, ""),
        ("Fasting Blood Sugar (FBS)", "1558-6", "FLUORIDE_OXALATE", 24, "Room Temperature", True,
         "Patient must fast 8 hours before collection"),
        ("HbA1c", "4548-4", "EDTA", 72, "Room Temperature", False, "Diabetes long-term control marker"),
        ("Lipid Profile", "24331-1", "SST", 48, "Room Temperature", True, "Patient must fast 9-12 hours"),
        ("Liver Function Test (LFT)", "24325-3", "SST", 48, "Room Temperature", False, ""),
        ("Renal Function Test (RFT)", "24357-6", "SST", 48, "Room Temperature", False, ""),
        ("TSH (Thyroid)", "3016-3", "SST", 72, "Room Temperature", False, ""),
        ("PT/INR (Coagulation)", "5902-2", "SODIUM_CITRATE", 4, "Room Temperature", False,
         "Fill tube completely — 9:1 blood-to-citrate ratio required"),
    ]

    def add_arguments(self, parser):
        parser.add_argument("--flush", action="store_true",
                             help="Delete existing demo data (patients, orders, etc.) before reseeding.")

    def handle(self, *args, **options):
        if options["flush"]:
            self.stdout.write(self.style.WARNING("Flushing existing patients/orders/results/rejections..."))
            Order.objects.all().delete()
            Patient.objects.all().delete()
            RejectionLog.objects.all().delete()

        self._create_roles()
        self._create_demo_users()
        self._seed_panels()
        patients = self._create_patients()
        self._create_orders_and_results(patients)
        self._create_rejection()
        self._create_notes(patients)

        self.stdout.write(self.style.SUCCESS(
            "\nDemo data ready.\n"
            "Log in at /login/ with any of:\n"
            "  superuser        admin / admin12345\n"
            "  Front Desk       frontdesk / demo12345\n"
            "  Lab Technician   labtech / demo12345\n"
            "  Doctor           doctor / demo12345\n"
        ))

    # ---- Roles ------------------------------------------------------------
    def _create_roles(self):
        from django.contrib.auth.models import Permission
        role_perms = {
            "Lab Technician": [
                ("core", "add_result"), ("core", "change_result"), ("core", "view_result"),
                ("core", "view_order"), ("core", "change_order"),
                ("core", "view_specimenrequirement"),
                ("core", "add_rejectionlog"), ("core", "view_rejectionlog"),
            ],
            "Doctor": [
                ("core", "view_result"), ("core", "view_order"),
                ("core", "change_alertlog"), ("core", "view_alertlog"),
                ("core", "view_patient"),
            ],
            "Front Desk": [
                ("core", "add_order"), ("core", "view_order"),
                ("core", "view_patient"), ("core", "add_patient"),
                ("core", "change_patient"), ("core", "delete_patient"),
                ("core", "view_specimenrequirement"),
            ],
        }
        for role_name, perms in role_perms.items():
            group, _ = Group.objects.get_or_create(name=role_name)
            group.permissions.clear()
            for app_label, codename in perms:
                try:
                    perm = Permission.objects.get(content_type__app_label=app_label, codename=codename)
                    group.permissions.add(perm)
                except Permission.DoesNotExist:
                    pass
        self.stdout.write(self.style.SUCCESS("Roles created/updated: Front Desk, Lab Technician, Doctor"))

    # ---- Users --------------------------------------------------------------
    def _create_demo_users(self):
        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser("admin", "admin@pathtrack.local", "admin12345")

        demo_accounts = [
            ("frontdesk", "Sita", "Bhandari", "frontdesk@pathtrack.local", "Front Desk"),
            ("labtech", "Rabin", "Shrestha", "labtech@pathtrack.local", "Lab Technician"),
            ("doctor", "Anup", "Koirala", "doctor@pathtrack.local", "Doctor"),
        ]
        for username, first, last, email, role in demo_accounts:
            user, created = User.objects.get_or_create(
                username=username, defaults={"first_name": first, "last_name": last, "email": email}
            )
            if created:
                user.set_password("demo12345")
                user.save()
            group = Group.objects.get(name=role)
            user.groups.add(group)
        self.stdout.write(self.style.SUCCESS("Demo users created: admin, frontdesk, labtech, doctor"))

    # ---- Panels -------------------------------------------------------------
    def _seed_panels(self):
        from core.management.commands.seed_nepal_panels import Command as NepalPanels
        NepalPanels().handle()

        created = 0
        for name, loinc, tube, hours, temp, fasting, notes in self.GENERIC_PANELS:
            panel, _ = TestPanel.objects.get_or_create(name=name, defaults={"loinc_code": loinc})
            _, req_created = SpecimenRequirement.objects.get_or_create(
                test_panel=panel,
                defaults={"tube_type": tube, "stability_hours": hours,
                          "temperature_requirement": temp, "fasting_required": fasting, "notes": notes},
            )
            if req_created:
                created += 1
        self.stdout.write(self.style.SUCCESS(f"General test panels seeded ({created} new requirements)."))

    # ---- Patients -------------------------------------------------------------
    def _create_patients(self):
        patients = []
        random.seed(42)
        for i in range(10):
            first = self.NEPALI_FIRST[i % len(self.NEPALI_FIRST)]
            last = self.NEPALI_LAST[i % len(self.NEPALI_LAST)]
            mrn = f"MRN-{2082}{i:04d}"
            if Patient.objects.filter(mrn=mrn).exists():
                patients.append(Patient.objects.get(mrn=mrn))
                continue
            dob = timezone.now().date() - timedelta(days=random.randint(18 * 365, 70 * 365))
            phone = f"98{random.randint(10000000, 59999999)}"
            patient = Patient.objects.create(
                first_name=first, last_name=last, date_of_birth=dob, mrn=mrn,
                phone_number=phone, address=random.choice(self.ADDRESSES),
                gender=random.choice(["M", "F"]),
                email=f"{first.lower()}.{last.lower()}{i}@example.com",
                document_type="CITIZENSHIP", document_number=f"{random.randint(10000, 99999)}/{random.randint(1,77)}",
                height_cm=random.randint(150, 185), weight_kg=random.randint(45, 90),
                known_conditions="",
            )
            patients.append(patient)
        self.stdout.write(self.style.SUCCESS(f"Patients ready: {len(patients)}"))
        return patients

    # ---- Orders / Results -----------------------------------------------------
    def _create_orders_and_results(self, patients):
        doctor = User.objects.get(username="doctor")
        labtech = User.objects.get(username="labtech")
        all_panels = list(TestPanel.objects.all())
        if not all_panels:
            return

        now = timezone.now()
        created_orders = 0
        for idx, patient in enumerate(patients):
            if patient.orders.exists():
                continue
            panels = random.sample(all_panels, k=min(2, len(all_panels)))
            collected = now - timedelta(hours=random.choice([1, 6, 20, 40, 72]))
            order = Order.objects.create(
                patient=patient, ordering_physician=doctor,
                status=random.choice(["RECEIVED", "IN_TESTING", "COMPLETED"]),
                collected_at=collected,
            )
            order.test_panels.set(panels)
            created_orders += 1

            # Log a result for the first panel on most orders
            if idx % 4 != 3:  # leave ~1 in 4 orders with no result yet (pending)
                panel = panels[0]
                if idx == 0:
                    # Guaranteed critical result to demonstrate the alert pipeline
                    Result.objects.create(order=order, test_panel=panel, value="220", unit="mg/dL",
                                           status="CRITICAL", logged_by=labtech)
                else:
                    status = random.choice(["NORMAL", "NORMAL", "ABNORMAL", "NEGATIVE"])
                    value = str(random.randint(4, 200))
                    Result.objects.create(order=order, test_panel=panel, value=value, unit="mg/dL",
                                           status=status, logged_by=labtech)

            # A structured condition for some patients
            if idx % 3 == 0:
                Disease.objects.get_or_create(
                    patient=patient, name=random.choice(["Type 2 Diabetes", "Hypertension", "Asthma"]),
                    defaults={"diagnosed_on": now.date() - timedelta(days=random.randint(30, 900)),
                              "status": random.choice(["ACTIVE", "CHRONIC"]),
                              "notes": "Recorded during demo seeding.", "recorded_by": doctor},
                )

        self.stdout.write(self.style.SUCCESS(f"Orders created: {created_orders} (including 1 CRITICAL result -> alert)"))

    def _create_rejection(self):
        if RejectionLog.objects.exists():
            return
        patient = Patient.objects.first()
        labtech = User.objects.get(username="labtech")
        panel = TestPanel.objects.first()
        if patient and panel:
            RejectionLog.objects.create(
                patient=patient, test_panel=panel, reason="HEMOLYZED",
                rejected_by=labtech, notes="Specimen hemolyzed in transit — recollection requested.",
            )
            self.stdout.write(self.style.SUCCESS("Sample rejection logged."))

    def _create_notes(self, patients):
        if PatientNote.objects.exists() or not patients:
            return
        doctor = User.objects.get(username="doctor")
        PatientNote.objects.create(
            patient=patients[0], author=doctor,
            message="Reviewed history — recommend follow-up CBC in 2 weeks.",
        )
        self.stdout.write(self.style.SUCCESS("Sample care-team note added."))
