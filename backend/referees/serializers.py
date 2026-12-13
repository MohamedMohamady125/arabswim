from rest_framework import serializers
from .models import Referee, RefereeExperience, RefereeEducation, RefereeCertification
from core.serializers import CountrySerializer, KeepDefaultFlagsMixin


class RefereeExperienceSerializer(serializers.ModelSerializer):
    class Meta:
        model = RefereeExperience
        fields = [
            'id', 'referee', 'organization', 'role', 'location',
            'start_date', 'end_date', 'is_current', 'description', 'order',
        ]


class RefereeEducationSerializer(serializers.ModelSerializer):
    class Meta:
        model = RefereeEducation
        fields = [
            'id', 'referee', 'institution', 'qualification', 'field_of_study',
            'start_year', 'end_year', 'description', 'order',
        ]


class RefereeCertificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = RefereeCertification
        fields = [
            'id', 'referee', 'title', 'issuer', 'credential_level',
            'issued_date', 'expiry_date', 'credential_id', 'order',
        ]


class RefereeSerializer(KeepDefaultFlagsMixin, serializers.ModelSerializer):
    nationality_detail = CountrySerializer(source='nationality', read_only=True)
    # Structured résumé rows, read-only here; write them via their own
    # endpoints (/referee-experiences/, /referee-education/, /referee-certifications/).
    experiences = RefereeExperienceSerializer(many=True, read_only=True)
    education = RefereeEducationSerializer(many=True, read_only=True)
    # `certification_rows` not `certifications` — the flat free-text
    # `certifications` field below keeps that name.
    certification_rows = RefereeCertificationSerializer(many=True, read_only=True)

    class Meta:
        model = Referee
        fields = [
            'id', 'name', 'photo', 'nationality', 'nationality_detail',
            'date_of_birth', 'city', 'headline', 'languages', 'location_label',
            'open_to', 'level', 'years_experience',
            'organization', 'specializations', 'certifications', 'bio',
            'achievements', 'cv_file', 'email', 'phone', 'instagram',
            'linkedin', 'is_available', 'is_active', 'created_at', 'updated_at',
            'experiences', 'education', 'certification_rows',
        ]

    def validate_photo(self, value):
        if value:
            from core.uploads import validate_image
            err = validate_image(value)
            if err:
                raise serializers.ValidationError(err)
        return value

    def validate_cv_file(self, value):
        if value:
            from core.uploads import validate_pdf
            err = validate_pdf(value)
            if err:
                raise serializers.ValidationError(err)
        return value
