from django.core.management.base import BaseCommand
from core.models import TestPanel, SpecimenRequirement


class Command(BaseCommand):
    """
    Adds test panels that are routinely ordered in Nepali diagnostic labs but
    were missing from the original US-centric seed data — typhoid, dengue,
    malaria, TB, and hepatitis screening in particular are everyday tests
    here, not edge cases.

    Unlike seed_specimen_data.py, this command creates the TestPanel itself
    (not just the SpecimenRequirement), so it works standalone.
    """
    help = "Seed Nepal-relevant TestPanel + SpecimenRequirement rows (Widal, Dengue, Malaria, TB, HBsAg, etc.)."

    # (panel_name, loinc_code, tube_type, stability_hours, temperature, fasting_required, notes)
    DATA = [
        ("Widal Test", "5395-8", "SST", 48, "Room Temp", False,
         "Typhoid/paratyphoid agglutination screen — widely ordered in Nepal for febrile illness"),
        ("Dengue NS1 Antigen", "48509-0", "SST", 24, "Room Temp", False,
         "Positive from day 1-9 of fever; peak monsoon/post-monsoon season test"),
        ("Dengue IgM/IgG", "40733-8", "SST", 24, "Room Temp", False,
         "IgM appears ~day 5 of illness; run alongside NS1 for full window coverage"),
        ("Malaria Parasite (MP) Smear", "32700-7", "EDTA", 24, "Room Temp", False,
         "Thick and thin blood smear; time-sensitive for parasite morphology, report same day"),
        ("Sputum for AFB (TB)", "11542-8", "RED_TOP", 24, "Room Temp", False,
         "Acid-fast bacilli smear for pulmonary TB — coordinate with National TB Program protocol"),
        ("HBsAg (Hepatitis B)", "5195-3", "SST", 72, "Room Temp", False,
         "Hepatitis B surface antigen screen; handle per universal precautions"),
        ("Anti-HCV (Hepatitis C)", "16128-1", "SST", 72, "Room Temp", False,
         "Hepatitis C antibody screen"),
        ("Urine Routine Examination", "5794-3", "RED_TOP", 4, "Room Temp", False,
         "Fresh midstream sample, analyze within hours to avoid bacterial overgrowth"),
        ("Stool Routine Examination", "27366-2", "RED_TOP", 2, "Room Temp", False,
         "Fresh sample for ova/parasite and occult blood; very short stability window"),
        ("ESR (Erythrocyte Sedimentation Rate)", "4537-7", "SODIUM_CITRATE", 4, "Room Temp", False,
         "Westergren method; reading must be taken within the stability window"),
        ("CRP (C-Reactive Protein)", "1988-5", "SST", 48, "Room Temp", False,
         "Acute-phase inflammation marker, commonly paired with CBC/ESR"),
        ("Pus Culture & Sensitivity", "625-4", "RED_TOP", 2, "Room Temp", False,
         "Swab from wound/abscess in sterile container; must reach lab fast — bacterial overgrowth distorts C&S results"),
    ]

    def handle(self, *args, **options):
        created_panels, created_reqs, skipped = 0, 0, 0

        for name, loinc, tube_type, hours, temp, fasting, notes in self.DATA:
            panel, panel_created = TestPanel.objects.get_or_create(
                name=name, defaults={"loinc_code": loinc}
            )
            if panel_created:
                created_panels += 1
                self.stdout.write(self.style.SUCCESS(f"  Created TestPanel '{name}'"))

            _, req_created = SpecimenRequirement.objects.get_or_create(
                test_panel=panel,
                defaults={
                    "tube_type": tube_type,
                    "stability_hours": hours,
                    "temperature_requirement": temp,
                    "fasting_required": fasting,
                    "notes": notes,
                },
            )
            if req_created:
                created_reqs += 1
            else:
                skipped += 1

        self.stdout.write(self.style.SUCCESS(
            f"\nDone. TestPanels created: {created_panels}, "
            f"requirements created: {created_reqs}, already existed: {skipped}"
        ))
