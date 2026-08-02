import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0013_activitylog'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='TestRequest',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('full_name', models.CharField(max_length=200)),
                ('phone_number', models.CharField(help_text='Nepali mobile format, e.g. 98XXXXXXXX or +977-98XXXXXXXX', max_length=20)),
                ('email', models.EmailField(blank=True, default='', max_length=254)),
                ('age', models.PositiveIntegerField(blank=True, null=True)),
                ('gender', models.CharField(blank=True, choices=[('M', 'Male'), ('F', 'Female'), ('O', 'Other')], default='', max_length=1)),
                ('tests_needed', models.TextField(help_text="Which test(s) are needed, e.g. 'CBC, Blood Sugar' or 'not sure, doctor advised a checkup'.")),
                ('referred_by', models.CharField(blank=True, default='', help_text='Doctor or hospital that referred them, if any.', max_length=200)),
                ('message', models.TextField(blank=True, default='', help_text='Any additional notes from the requester.')),
                ('status', models.CharField(choices=[('NEW', 'New — Not Yet Contacted'), ('CONTACTED', 'Contacted'), ('CONVERTED', 'Converted to Patient'), ('CLOSED', 'Closed')], default='NEW', max_length=10)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('handled_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='test_requests_handled', to=settings.AUTH_USER_MODEL)),
                ('patient', models.ForeignKey(blank=True, help_text='Set once this request has been converted into a real patient record.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='originating_requests', to='core.patient')),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
    ]
