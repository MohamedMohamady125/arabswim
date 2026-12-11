from django.contrib import admin
from .models import Inductee, AwardPoll, AwardNominee, AwardArchive

admin.site.register(Inductee)
admin.site.register(AwardPoll)
admin.site.register(AwardNominee)
admin.site.register(AwardArchive)
