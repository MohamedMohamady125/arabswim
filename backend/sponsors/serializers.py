from rest_framework import serializers
from core.serializers import KeepDefaultFlagsMixin, ValidatedImageFieldsMixin
from .models import Sponsor


class SponsorSerializer(ValidatedImageFieldsMixin, KeepDefaultFlagsMixin, serializers.ModelSerializer):
    IMAGE_FIELDS = ('logo',)
    class Meta:
        model = Sponsor
        fields = ['id', 'name', 'logo', 'description',
                  'website', 'is_active', 'sort_order', 'created_at']
