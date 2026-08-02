from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create the Lab Technician, Doctor, and Front Desk groups with their permissions."

    ROLE_PERMISSIONS = {
        "Lab Technician": [
            ("core", "add_result"), ("core", "change_result"), ("core", "view_result"),
            ("core", "view_order"), ("core", "change_order"),
            ("core", "view_specimenrequirement"),
        ],
        "Doctor": [
            ("core", "view_result"),
            ("core", "view_order"),
            ("core", "change_alertlog"),
            ("core", "view_alertlog"),
        ],
        "Front Desk": [
            ("core", "add_order"), ("core", "view_order"),
            ("core", "view_patient"), ("core", "add_patient"),
            ("core", "view_specimenrequirement"),
        ],
    }

    def handle(self, *args, **options):
        for role_name, perms in self.ROLE_PERMISSIONS.items():
            group, created = Group.objects.get_or_create(name=role_name)
            group.permissions.clear()
            for app_label, codename in perms:
                try:
                    perm = Permission.objects.get(content_type__app_label=app_label, codename=codename)
                    group.permissions.add(perm)
                except Permission.DoesNotExist:
                    self.stdout.write(self.style.WARNING(f"  Permission '{codename}' not found — run migrate first."))
            status = "Created" if created else "Updated"
            self.stdout.write(self.style.SUCCESS(f"{status} group: {role_name}"))