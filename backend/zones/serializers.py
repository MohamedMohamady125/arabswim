import json

from rest_framework import serializers

from core.serializers import CountrySerializer
from .models import Zone, ZoneBoardMember, ZoneTrophy


class ZoneTrophySerializer(serializers.ModelSerializer):
    class Meta:
        model = ZoneTrophy
        fields = ['id', 'zone', 'name', 'year']
        extra_kwargs = {'zone': {'required': False}}


class ZoneBoardMemberSerializer(serializers.ModelSerializer):
    class Meta:
        model = ZoneBoardMember
        fields = ['id', 'zone', 'name', 'role', 'photo', 'email', 'phone', 'bio', 'order']

    def validate_photo(self, value):
        if value:
            from core.uploads import validate_image
            err = validate_image(value)
            if err:
                raise serializers.ValidationError(err)
        return value


class ZoneListSerializer(serializers.ModelSerializer):
    country_detail = CountrySerializer(source='country', read_only=True)

    class Meta:
        model = Zone
        fields = ['id', 'name', 'country', 'country_detail', 'logo', 'banner', 'founded_year']


class ZoneDetailSerializer(serializers.ModelSerializer):
    country_detail = CountrySerializer(source='country', read_only=True)
    trophies = ZoneTrophySerializer(many=True, read_only=True)

    class Meta:
        model = Zone
        fields = '__all__'


class ZoneCreateUpdateSerializer(serializers.ModelSerializer):
    trophies_data = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = Zone
        fields = ['id', 'name', 'country', 'logo', 'banner', 'founded_year', 'description',
                  'website', 'address', 'email', 'phone',
                  'instagram_url', 'facebook_url', 'youtube_url', 'tiktok_url', 'x_url',
                  'trophies_data']

    def validate(self, attrs):
        from core.social import clean_social_fields
        return clean_social_fields(attrs)

    def _parse_trophies(self, value):
        if not value:
            return []
        if isinstance(value, list):
            return value
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except (json.JSONDecodeError, TypeError):
            return []

    def create(self, validated_data):
        trophies_data = self._parse_trophies(validated_data.pop('trophies_data', ''))
        zone = Zone.objects.create(**validated_data)
        for t in trophies_data:
            if t.get('name') and t.get('year'):
                ZoneTrophy.objects.create(zone=zone, name=t['name'], year=int(t['year']))
        return zone

    def update(self, instance, validated_data):
        trophies_raw = validated_data.pop('trophies_data', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if trophies_raw is not None:
            instance.trophies.all().delete()
            for t in self._parse_trophies(trophies_raw):
                if t.get('name') and t.get('year'):
                    ZoneTrophy.objects.create(zone=instance, name=t['name'], year=int(t['year']))
        return instance
