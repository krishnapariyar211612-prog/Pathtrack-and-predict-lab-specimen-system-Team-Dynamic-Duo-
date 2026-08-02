from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import Group, User

from .models import Disease, Order, Patient, Result, TestPanel, TestRequest

TEXT_INPUT = {"class": "field-input"}
SELECT_INPUT = {"class": "field-input"}


class PatientForm(forms.ModelForm):
    """Used for both Add Patient and Edit Patient — replaces the old raw-POST view."""

    class Meta:
        model = Patient
        fields = [
            "photo", "first_name", "last_name", "date_of_birth", "gender", "mrn",
            "phone_number", "email", "address", "document_type", "document_number",
            "height_cm", "weight_kg", "known_conditions",
        ]
        widgets = {
            "first_name": forms.TextInput(attrs=TEXT_INPUT),
            "last_name": forms.TextInput(attrs=TEXT_INPUT),
            "date_of_birth": forms.DateInput(attrs={**TEXT_INPUT, "type": "date"}),
            "gender": forms.Select(attrs=SELECT_INPUT),
            "mrn": forms.TextInput(attrs=TEXT_INPUT),
            "phone_number": forms.TextInput(attrs={
                **TEXT_INPUT, "placeholder": "98XXXXXXXX",
                "pattern": r"(\+977[- ]?)?9[78][0-9]{8}",
                "title": "Nepali mobile number, e.g. 9812345678 or +977-9812345678",
            }),
            "email": forms.EmailInput(attrs={**TEXT_INPUT, "placeholder": "patient@example.com"}),
            "address": forms.TextInput(attrs={
                **TEXT_INPUT, "placeholder": "Ward No. 5, Kathmandu Metropolitan City, Bagmati Province"
            }),
            "document_type": forms.Select(attrs=SELECT_INPUT),
            "document_number": forms.TextInput(attrs=TEXT_INPUT),
            "height_cm": forms.NumberInput(attrs={**TEXT_INPUT, "min": 0, "max": 250}),
            "weight_kg": forms.NumberInput(attrs={**TEXT_INPUT, "min": 0, "max": 400}),
            "known_conditions": forms.Textarea(attrs={**TEXT_INPUT, "rows": 2}),
        }


class OrderForm(forms.ModelForm):
    """Places a new test order for a patient — front desk / lab staff use this."""

    class Meta:
        model = Order
        fields = ["ordering_physician", "test_panels", "collected_at"]
        widgets = {
            "ordering_physician": forms.Select(attrs=SELECT_INPUT),
            "test_panels": forms.CheckboxSelectMultiple(),
            "collected_at": forms.DateTimeInput(attrs={**TEXT_INPUT, "type": "datetime-local"}),
        }
        labels = {
            "ordering_physician": "Ordering Physician",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["test_panels"].queryset = TestPanel.objects.order_by("name")
        self.fields["collected_at"].required = False
        self.fields["collected_at"].help_text = "Leave blank if the specimen hasn't been collected yet."

        # Only staff in the "Doctor" group should ever be assignable as the
        # ordering physician — this is what routes critical-value alerts to
        # the right person in the Doctor Portal.
        self.fields["ordering_physician"].queryset = (
            User.objects.filter(groups__name="Doctor", is_active=True).order_by("first_name", "last_name", "username")
        )
        self.fields["ordering_physician"].required = True
        self.fields["ordering_physician"].help_text = (
            "This determines which doctor sees this order's results and receives critical-value alerts."
        )
        self.fields["ordering_physician"].empty_label = "— Select a doctor —"


class ResultForm(forms.ModelForm):
    """Logs a single test result against an order — lab technician use only."""

    class Meta:
        model = Result
        fields = ["test_panel", "value", "unit", "reference_range", "flag", "status", "image"]
        widgets = {
            "test_panel": forms.Select(attrs=SELECT_INPUT),
            "value": forms.TextInput(attrs=TEXT_INPUT),
            "unit": forms.TextInput(attrs={**TEXT_INPUT, "placeholder": "e.g. mg/dL"}),
            "reference_range": forms.TextInput(attrs={**TEXT_INPUT, "placeholder": "e.g. 12 - 15"}),
            "flag": forms.Select(attrs=SELECT_INPUT),
            "status": forms.Select(attrs=SELECT_INPUT),
        }

    def __init__(self, *args, order=None, **kwargs):
        super().__init__(*args, **kwargs)
        if order is not None:
            self.fields["test_panel"].queryset = order.test_panels.all()


class DiseaseForm(forms.ModelForm):
    """Adds a structured, trackable condition to a patient's record."""

    class Meta:
        model = Disease
        fields = ["name", "diagnosed_on", "status", "notes"]
        widgets = {
            "name": forms.TextInput(attrs={**TEXT_INPUT, "placeholder": "e.g. Type 2 Diabetes"}),
            "diagnosed_on": forms.DateInput(attrs={**TEXT_INPUT, "type": "date"}),
            "status": forms.Select(attrs=SELECT_INPUT),
            "notes": forms.Textarea(attrs={**TEXT_INPUT, "rows": 2}),
        }


class TestRequestForm(forms.ModelForm):
    """
    The public 'Request a Lab Test' form — no login needed. Anyone can fill
    this in from the landing page; it's reviewed by staff (normally Front
    Desk) once they log in.
    """
    class Meta:
        model = TestRequest
        fields = ["full_name", "phone_number", "email", "age", "gender", "tests_needed", "referred_by", "message"]
        widgets = {
            "full_name": forms.TextInput(attrs={**TEXT_INPUT, "placeholder": "Your full name"}),
            "phone_number": forms.TextInput(attrs={
                **TEXT_INPUT, "placeholder": "98XXXXXXXX",
                "pattern": r"(\+977[- ]?)?9[78][0-9]{8}",
                "title": "Nepali mobile number, e.g. 9812345678 or +977-9812345678",
            }),
            "email": forms.EmailInput(attrs={**TEXT_INPUT, "placeholder": "you@example.com (optional)"}),
            "age": forms.NumberInput(attrs={**TEXT_INPUT, "min": 0, "max": 130, "placeholder": "Age (optional)"}),
            "gender": forms.Select(attrs=SELECT_INPUT),
            "tests_needed": forms.Textarea(attrs={
                **TEXT_INPUT, "rows": 3,
                "placeholder": "e.g. CBC, Blood Sugar — or just describe what your doctor told you to get checked.",
            }),
            "referred_by": forms.TextInput(attrs={**TEXT_INPUT, "placeholder": "Doctor / hospital name (optional)"}),
            "message": forms.Textarea(attrs={**TEXT_INPUT, "rows": 2, "placeholder": "Anything else we should know? (optional)"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].required = False
        self.fields["age"].required = False
        self.fields["gender"].required = False
        self.fields["referred_by"].required = False
        self.fields["message"].required = False


class TestRequestStatusForm(forms.Form):
    """Lets staff update a public test request's status from the queue page."""
    STATUS_CHOICES = TestRequest.STATUS_CHOICES
    status = forms.ChoiceField(choices=STATUS_CHOICES, widget=forms.Select(attrs=SELECT_INPUT))


# --- FIXED: ADDED SIGNUPFORM CLASS ASSIGNMENT AND EXTENDED USERCREATIONFORM ---
class SignUpForm(UserCreationForm):
    """
    Staff-account creation with a role selector, used ONLY by the
    superuser from the Admin Panel (Manage Staff -> Add Staff Account).
    There is no public self-registration any more — accounts are created
    from the backend by an administrator, who picks the role up front.
    The chosen role determines which Group (permission set) the new
    account is added to — Front Desk / Lab Technician / Doctor — matching
    the roles created by the create_roles management command.
    """
    ROLE_CHOICES = [
        ("Front Desk", "Front Desk"),
        ("Lab Technician", "Lab Technician"),
        ("Doctor", "Doctor"),
    ]
    first_name = forms.CharField(max_length=150, required=True, widget=forms.TextInput(attrs=TEXT_INPUT))
    last_name = forms.CharField(max_length=150, required=True, widget=forms.TextInput(attrs=TEXT_INPUT))
    email = forms.EmailField(required=True, widget=forms.EmailInput(attrs=TEXT_INPUT))
    role = forms.ChoiceField(choices=ROLE_CHOICES, widget=forms.Select(attrs=SELECT_INPUT))

    class Meta(UserCreationForm.Meta):
        model = User
        fields = UserCreationForm.Meta.fields + ("first_name", "last_name", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Apply style classes across all form fields dynamically
        for field_name in self.fields:
            if field_name != "role":
                self.fields[field_name].widget.attrs.update(TEXT_INPUT)

    def save(self, commit=True):
        user = super().save(commit=False)
        user.first_name = self.cleaned_data["first_name"]
        user.last_name = self.cleaned_data["last_name"]
        user.email = self.cleaned_data["email"]
        if commit:
            user.save()
            group, _ = Group.objects.get_or_create(name=self.cleaned_data["role"])
            user.groups.add(group)
        return user


class RoleChangeForm(forms.Form):
    """Lets the superuser reassign an existing staff member's role from the Manage Staff page."""
    ROLE_CHOICES = [
        ("Front Desk", "Front Desk"),
        ("Lab Technician", "Lab Technician"),
        ("Doctor", "Doctor"),
    ]
    role = forms.ChoiceField(choices=ROLE_CHOICES, widget=forms.Select(attrs=SELECT_INPUT))