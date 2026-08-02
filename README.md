# PathTrack & Predict — Nepal Diagnostic Lab System

A digital lab-management system built for a real Nepali diagnostic lab workflow: patient
registration through specimen collection, testing, result reporting, critical-value alerts,
and rejection tracking — with role-based access for Front Desk, Lab Technician, and Doctor staff.

This project  builds  system: it keeps the specimen-workflow engine,
predictive rejection-risk model, TAT dashboard, and Nepal-specific test panels from the more
advanced base project, and adds the missing day-to-day staff workflows (self-signup, patient
edit/delete, order creation, and result entry) that previously only existed in Django admin.

## What it does

- **Public landing page** — anyone visiting the site (no login) sees a plain-language page
  explaining what the lab does, with a **"Request a Lab Test"** button.
- **Public "Request a Lab Test" form** — a patient, or someone their doctor told to get tested,
  fills in their name, phone number, and what test(s) they need — no account required. It's saved
  as a request and shows up in the staff **Test Requests** queue.
- **Staff Test Requests queue** — logged-in staff (normally Front Desk) see every public request,
  mark it Contacted/Closed, and can **Convert to Patient** in one click, which creates the real
  Patient record and takes them straight to placing the order.
- **Patients** — MRN-based records with Nepali phone/address formats, photo, document ID,
  vitals, and a structured, trackable Conditions list (Active / Chronic / Resolved).
- **Orders → Results pipeline** — front desk / lab staff place orders for one or more test
  panels, lab technicians log results against them, with automatic critical-value alerting.
- **Critical alerts** — saving a Result as `CRITICAL` automatically creates an `AlertLog` and
  emails the ordering physician; doctors acknowledge alerts from their portal.
- **Specimen Rejection Risk Predictor** — estimates how close a collected specimen is to
  exceeding its test's stability window, flagging LOW / MODERATE / HIGH risk.
- **Rejection Log** — records specimens actually rejected (wrong tube, hemolyzed, clotted, etc.)
  with reason codes.
- **Interactive Specimen Acceptability Guide** — searchable reference for tube type, stability
  window, temperature requirement, and fasting requirement per test.
- **TAT (turnaround time) dashboard** — average collection-to-report time per test, charted.
- **Care-team notes** — a real, working per-patient note thread (not a mock chat button).
- **Printable specimen labels** and **CSV export** of all results.
- **Role-based accounts, admin-managed** — Front Desk, Lab Technician, Doctor, each with a distinct
  permission set. There is no public self-signup: only the **superuser** (administrator) creates
  staff accounts from the **Manage Staff** page, assigns/changes each account's role, and can
  activate or deactivate any account.
- **System-wide Activity Log** — visible only to the superuser. Every login, patient change, order,
  result, alert acknowledgement, specimen rejection, and staff/role change is recorded with who did
  it and when, filterable by staff member or action type.
- **Nepal-specific test panels** pre-seeded: Widal, Dengue NS1/IgM/IgG, Malaria smear, AFB/TB
  sputum, HBsAg, Anti-HCV, Urine/Stool routine, ESR, CRP, Pus C&S — plus general panels
  (CBC, LFT, RFT, Lipid Profile, HbA1c, TSH, PT/INR).

## Setup

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt

python manage.py migrate
python manage.py seed_demo      # creates roles, demo users, panels, and sample patients/orders
python manage.py runserver
```

Then visit `http://127.0.0.1:8000/` — this is the **public landing page** (no login needed), with a
"Request a Lab Test" button at `/request-test/` for patients. Staff log in at `/login/` with one of
the demo accounts printed by `seed_demo`:

| Role            | Username    | Password    |
|-----------------|-------------|-------------|
| Superuser       | `admin`     | `admin12345`|
| Front Desk      | `frontdesk` | `demo12345` |
| Lab Technician  | `labtech`   | `demo12345` |
| Doctor          | `doctor`    | `demo12345` |

There is no public sign-up page. To add more staff, log in as `admin` and go to
**Manage Staff → Add Staff Account**, where you pick a username/password and assign a role
(Front Desk / Lab Technician / Doctor). Only the superuser sees the "Admin Panel" section in the
sidebar (Manage Staff + Activity Log).

To reset and reseed from scratch:

```bash
rm db.sqlite3
python manage.py migrate
python manage.py seed_demo
```

## Project layout

```
pathtrack_predict/     Django project settings/urls
core/                  the app: models, views, forms, templates, static assets
core/management/commands/
  create_roles.py      creates the three permission groups
  seed_nepal_panels.py seeds Nepal-specific test panels + specimen requirements
  seed_demo.py         full demo dataset: roles, users, panels, patients, orders, results
```

## Roles & permissions

- **Superuser (Administrator)** — creates and manages every staff account, assigns/changes roles,
  activates/deactivates accounts, and is the only one who can view the full system Activity Log.
- **Front Desk** — register/edit/delete patients, place orders.
- **Lab Technician** — log results, manage order status, log specimen rejections.
- **Doctor** — view results/orders, acknowledge critical alerts.

Any logged-in user can view patient records, add care-team notes, and add/remove a patient's
condition list — these aren't gated by role since any staff member interacting with a patient
may need to record that context.

Accounts are never self-created. The superuser is the only account that can reach
`/admin-panel/users/` (Manage Staff) and `/admin-panel/activity/` (Activity Log); a non-superuser
who tries to open those URLs directly gets a 403.

## Notes

- Email alerts use Django's console email backend by default (alerts print to the terminal
  instead of sending real email) — change `EMAIL_BACKEND` in `settings.py` for production.
- `DEBUG = True` and the `SECRET_KEY` in `settings.py` are for local development only; do not
  deploy this configuration as-is.

## Downloadable lab report (PDF)

Once every test ordered has a result logged (`Order.is_report_ready()`), the on-screen report at
`/orders/<id>/report/` shows a **⬇️ Download PDF** button (also available from the Patient Detail
page and the Doctor Portal). It generates a letterhead-styled PDF — lab header, patient/order
info panel, a scannable QR verification code, a TEST / VALUE / UNIT / REFERENCE RANGE table with
red **H**/**L** flags for out-of-range values, a clinical-notes section, and sign-off lines —
built with `xhtml2pdf` (pure Python, no system libraries required) from
`core/templates/core/lab_report_pdf.html`. Any Front Desk, Lab Technician, or Doctor account can
download it (same `core.view_order` permission as the on-screen report); if not every test has a
result yet, the PDF is still downloadable but is clearly marked **PRELIMINARY**.

When logging a result (`/orders/<id>/results/new/`), you can now also fill in:
- **Reference Range** — e.g. `12 - 15`, shown on the report.
- **Flag** — `L` / `H` / `LL` / `HH`, shown in red next to the value, mirroring how real lab
  printouts flag abnormal results.
