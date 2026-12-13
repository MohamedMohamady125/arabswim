from rest_framework import serializers
from .models import Coach, CoachExperience, CoachEducation, CoachCertification
from core.serializers import CountrySerializer, KeepDefaultFlagsMixin


class CoachExperienceSerializer(serializers.ModelSerializer):
    class Meta:
        model = CoachExperience
        fields = [
            'id', 'coach', 'organization', 'role', 'location',
            'start_date', 'end_date', 'is_current', 'description', 'order',
        ]


class CoachEducationSerializer(serializers.ModelSerializer):
    class Meta:
        model = CoachEducation
        fields = [
            'id', 'coach', 'institution', 'qualification', 'field_of_study',
            'start_year', 'end_year', 'description', 'order',
        ]


class CoachCertificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = CoachCertification
        fields = [
            'id', 'coach', 'title', 'issuer', 'credential_level',
            'issued_date', 'expiry_date', 'credential_id', 'order',
        ]


class CoachSerializer(KeepDefaultFlagsMixin, serializers.ModelSerializer):
    nationality_detail = CountrySerializer(source='nationality', read_only=True)
    # Structured résumé rows, read-only here; write them via their own
    # endpoints (/coach-experiences/, /coach-education/, /coach-certifications/).
    experiences = CoachExperienceSerializer(many=True, read_only=True)
    education = CoachEducationSerializer(many=True, read_only=True)
    # `certification_rows` not `certifications` — the flat free-text
    # `certifications` field below keeps that name.
    certification_rows = CoachCertificationSerializer(many=True, read_only=True)

    class Meta:
        model = Coach
        fields = [
            'id', 'name', 'photo', 'nationality', 'nationality_detail',
            'date_of_birth', 'city', 'headline', 'languages', 'location_label',
            'open_to', 'level', 'years_experience',
            'current_club', 'team', 'specializations', 'certifications', 'bio',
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
