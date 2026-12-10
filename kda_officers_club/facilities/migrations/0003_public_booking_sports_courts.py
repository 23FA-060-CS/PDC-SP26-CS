"""One-time update requested for the Football Court and Tennis Court: accept non-member (public) bookings and
allow same-day / immediate bookings (no minimum advance notice).

Only facilities whose name contains "football" or "tennis" are changed. Every other facility keeps its settings.
Both values stay editable per facility (Facilities > Edit: "Members only", "Min advance hours")."""
from django.db import migrations
from django.db.models import Q

COURTS = Q(name__icontains="football") | Q(name__icontains="tennis")


def open_courts(apps, schema_editor):
    Facility = apps.get_model("facilities", "Facility")
    for f in Facility.objects.filter(COURTS):
        f.members_only = False
        f.min_advance_hours = 0
        f.save(update_fields=["members_only", "min_advance_hours"])


class Migration(migrations.Migration):
    dependencies = [("facilities", "0002_alter_facility_members_only")]
    # Reversing leaves the settings as they are (the previous values are not recorded; edit them in the UI).
    operations = [migrations.RunPython(open_courts, migrations.RunPython.noop)]
