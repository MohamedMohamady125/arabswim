from django.db import models
from core.models import Country


class Coach(models.Model):
    LEVEL_CHOICES = [
        ('HEAD', 'Head Coach'),
        ('ASSISTANT', 'Assistant Coach'),
        ('TECHNIQUE', 'Technique Coach'),
        ('FITNESS', 'Fitness / S&C Coach'),
        ('YOUTH', 'Youth Development Coach'),
        ('PRIVATE', 'Private Coach'),
    ]

    # Personal info
    name = models.CharField(max_length=200)
    photo = models.ImageField(upload_to='coaches/photos/', blank=True, null=True)
    nationality = models.ForeignKey(Country, on_delete=models.PROTECT, related_name='coaches')
    date_of_birth = models.DateField(blank=True, null=True)
    city = models.CharField(max_length=100, blank=True, default='')

    # Résumé header (rich profile / self-edit)
    headline = models.CharField(max_length=200, blank=True, default='',
        help_text='One-line professional title, e.g. Head Coach · National Team')
    languages = models.CharField(max_length=300, blank=True, default='',
        help_text='Comma-separated, e.g. Arabic, English, French')
    location_label = models.CharField(max_length=150, blank=True, default='',
        help_text='City / country for display, e.g. Cairo, Egypt')
    open_to = models.CharField(max_length=300, blank=True, default='',
        help_text='What they are seeking, e.g. Head coach roles, consulting')

    # Professional info
    level = models.CharField(max_length=20, choices=LEVEL_CHOICES, blank=True, default='')
    years_experience = models.PositiveIntegerField(blank=True, null=True)
    current_club = models.CharField(max_length=200, blank=True, default='')
    team = models.ForeignKey('teams.Team', on_delete=models.SET_NULL, blank=True, null=True, related_name='coaches')
    specializations = models.CharField(max_length=500, blank=True, default='',
        help_text='Comma-separated, e.g. Sprint Freestyle, Open Water, Youth')
    certifications = models.TextField(blank=True, default='',
        help_text='One per line, e.g. ASCA Level 3, World Aquatics Coach Certificate')
    bio = models.TextField(blank=True, default='')
    achievements = models.TextField(blank=True, default='',
        help_text='Key coaching achievements, one per line')

    # CV / resume
    cv_file = models.FileField(upload_to='coaches/cvs/', blank=True, null=True,
        help_text='PDF resume / CV')

    # Contact
    email = models.EmailField(blank=True, default='')
    phone = models.CharField(max_length=30, blank=True, default='')
    instagram = models.CharField(max_length=100, blank=True, default='')
    linkedin = models.URLField(blank=True, default='')

    # Status
    is_available = models.BooleanField(default=False,
        help_text='Currently open to new opportunities')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name


class CoachExperience(models.Model):
    """One coaching role in the résumé history (repeatable row)."""
    coach = models.ForeignKey(Coach, on_delete=models.CASCADE, related_name='experiences')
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


class CoachEducation(models.Model):
    """One education entry in the résumé history (repeatable row)."""
    coach = models.ForeignKey(Coach, on_delete=models.CASCADE, related_name='education')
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


class CoachCertification(models.Model):
    """One certification / credential in the résumé (repeatable row).

    related_name is `certification_rows`, not `certifications`, because the
    Coach model already has a free-text `certifications` field."""
    coach = models.ForeignKey(Coach, on_delete=models.CASCADE, related_name='certification_rows')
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
