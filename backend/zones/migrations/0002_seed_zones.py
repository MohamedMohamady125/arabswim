from django.db import migrations


def forward(apps, schema_editor):
    from zones.seed import seed_divisions
    seed_divisions()


def backward(apps, schema_editor):
    # Reference data; leave it in place on reverse.
    pass


class Migration(migrations.Migration):
    dependencies = [
        ('zones', '0001_initial'),
        ('core', '0004_sitefeature'),
        ('championships', '0039_championship_zone'),
    ]
    operations = [migrations.RunPython(forward, backward)]
