from rest_framework import serializers
from .models import Academy
from core.serializers import CountrySerializer, KeepDefaultFlagsMixin, ValidatedImageFieldsMixin


class AcademySerializer(ValidatedImageFieldsMixin, KeepDefaultFlagsMixin, serializers.ModelSerializer):
    IMAGE_FIELDS = ('logo',)
    country_detail = CountrySerializer(source='country', read_only=True)

    class Meta:
        model = Academy
        fields = ['id', 'name', 'country', 'country_detail', 'city', 'logo',
                  'description', 'phone', 'email', 'website', 'instagram',
                  'address', 'is_active', 'created_at']
