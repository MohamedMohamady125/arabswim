from django.db import models
from core.models import Country


class Referee(models.Model):
    """Swimming official, mirroring the Coach directory (user rule 2026-11-08:
    the Referees section works exactly like Coaches)."""
    ROLE_CHOICES = [
        ('REFEREE', 'Referee'),
        ('STARTER', 'Starter'),
        ('STROKE_JUDGE', 'Judge of Stroke'),
        ('TURN_INSPECTOR', 'Inspector of Turns'),
        ('CHIEF_TIMEKEEPER', 'Chief Timekeeper'),
        ('CLERK', 'Clerk of Course'),
    ]

    # Personal info
    name = models.CharField(max_length=200)
    photo = models.ImageField(upload_to='referees/photos/', blank=True, null=True)
    nationality = models.ForeignKey(Country, on_delete=models.PROTECT, related_name='referees')
    date_of_birth = models.DateField(blank=True, null=True)
    city = models.CharField(max_length=100, blank=True, default='')

    # Résumé header (rich profile / self-edit)
    headline = models.CharField(max_length=200, blank=True, default='',
        help_text='One-line professional title, e.g. World Aquatics Referee')
    languages = models.CharField(max_length=300, blank=True, default='',
        help_text='Comma-separated, e.g. Arabic, English, French')
    location_label = models.CharField(max_length=150, blank=True, default='',
        help_text='City / country for display, e.g. Cairo, Egypt')
    open_to = models.CharField(max_length=300, blank=True, default='',
        help_text='What they are seeking, e.g. International appointments')

    # Professional info
    level = models.CharField(max_length=20, choices=ROLE_CHOICES, blank=True, default='')
    years_experience = models.PositiveIntegerField(blank=True, null=True)
    organization = models.CharField(max_length=200, blank=True, default='',
        help_text='Federation, club or committee they officiate for')
    specializations = models.CharField(max_length=500, blank=True, default='',
        help_text='Comma-separated, e.g. Pool, Open Water, Para Swimming')
    certifications = models.TextField(blank=True, default='',
        help_text='One per line, e.g. World Aquatics Referees List, National Grade A')
    bio = models.TextField(blank=True, default='')
    achievements = models.TextField(blank=True, default='',
        help_text='Key officiating appointments, one per line')

    # CV / resume
    cv_file = models.FileField(upload_to='referees/cvs/', blank=True, null=True,
        help_text='PDF resume / CV')

    # Contact
    email = models.EmailField(blank=True, default='')
    phone = models.CharField(max_length=30, blank=True, default='')
    instagram = models.CharField(max_length=100, blank=True, default='')
    linkedin = models.URLField(blank=True, default='')

    # Status
    is_available = models.BooleanField(default=False,
        help_text='Currently open to officiating appointments')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name


class RefereeExperience(models.Model):
    """One officiating role in the résumé history (repeatable row)."""
    referee = models.ForeignKey(Referee, on_delete=models.CASCADE, related_name='experiences')
    organization = models.CharField(max_length=200)
    role = models.CharField(max_length=200)
    location = models.CharField(max_length=150, blank=True, default='')
    start_date = models.DateField(blank=True, null=True)
    end_date = models.DateField(blank=True, null=True, help_text='Blank = present / current')
    is_current = models.BooleanField(default=False)
    description = models.TextField(blank=True, default='')
    order = models.PositiveIntegerField(default=0, help_text='Manual sort, low first')

    class Meta:
        ordering = ['order', '-start_date']

    def __str__(self):
        return f'{self.role} @ {self.organization}'


class RefereeEducation(models.Model):
    """One education entry in the résumé history (repeatable row)."""
    referee = models.ForeignKey(Referee, on_delete=models.CASCADE, related_name='education')
    institution = models.CharField(max_length=200)
    qualification = models.CharField(max_length=200)
    field_of_study = models.CharField(max_length=200, blank=True, default='')
    start_year = models.PositiveIntegerField(blank=True, null=True)
    end_year = models.PositiveIntegerField(blank=True, null=True)
    description = models.TextField(blank=True, default='')
    order = models.PositiveIntegerField(default=0, help_text='Manual sort, low first')

    class Meta:
        ordering = ['order', '-start_year']

    def __str__(self):
        return f'{self.qualification} — {self.institution}'


class RefereeCertification(models.Model):
    """One certification / credential in the résumé (repeatable row).

    related_name is `certification_rows`, not `certifications`, because the
    Referee model already has a free-text `certifications` field."""
    referee = models.ForeignKey(Referee, on_delete=models.CASCADE, related_name='certification_rows')
    title = models.CharField(max_length=200)
    issuer = models.CharField(max_length=200, blank=True, default='')
    credential_level = models.CharField(max_length=150, blank=True, default='')
    issued_date = models.DateField(blank=True, null=True)
    expiry_date = models.DateField(blank=True, null=True)
    credential_id = models.CharField(max_length=150, blank=True, default='')
    order = models.PositiveIntegerField(default=0, help_text='Manual sort, low first')

    class Meta:
        ordering = ['order', '-issued_date']

    def __str__(self):
        return self.title
