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
    member_club_ids = serializers.SerializerMethodField()

    class Meta:
        model = Zone
        fields = '__all__'

    def get_member_club_ids(self, obj):
        return list(obj.clubs.values_list('id', flat=True))


class ZoneCreateUpdateSerializer(serializers.ModelSerializer):
    trophies_data = serializers.CharField(write_only=True, required=False, allow_blank=True)
    club_ids = serializers.ListField(child=serializers.IntegerField(), write_only=True, required=False)
    # Multipart path (edit modal, which also uploads a logo): a comma-separated
    # id list so an empty value can express "clear every club" — something a
    # repeated-key list field cannot do over multipart.
    clubs_csv = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = Zone
        fields = ['id', 'name', 'country', 'logo', 'banner', 'founded_year', 'description',
                  'website', 'address', 'email', 'phone',
                  'instagram_url', 'facebook_url', 'youtube_url', 'tiktok_url', 'x_url',
                  'trophies_data', 'club_ids', 'clubs_csv']

    @staticmethod
    def _csv_ids(raw):
        return [p for p in (raw or '').split(',') if p.strip()]

    def _assign_clubs(self, zone, club_ids):
        from teams.models import Team
        ids = [int(i) for i in (club_ids or [])]
        Team.objects.filter(zone=zone).exclude(id__in=ids).update(zone=None)
        if ids:
            Team.objects.filter(id__in=ids).update(zone=zone)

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
        club_ids = validated_data.pop('club_ids', None)
        clubs_csv = validated_data.pop('clubs_csv', None)
        trophies_data = self._parse_trophies(validated_data.pop('trophies_data', ''))
        zone = Zone.objects.create(**validated_data)
        if club_ids is not None:
            self._assign_clubs(zone, club_ids)
        elif clubs_csv is not None:
            self._assign_clubs(zone, self._csv_ids(clubs_csv))
        for t in trophies_data:
            if t.get('name') and t.get('year'):
                ZoneTrophy.objects.create(zone=zone, name=t['name'], year=int(t['year']))
        return zone

    def update(self, instance, validated_data):
        club_ids = validated_data.pop('club_ids', None)
        clubs_csv = validated_data.pop('clubs_csv', None)
        trophies_raw = validated_data.pop('trophies_data', None)
        if club_ids is not None:
            self._assign_clubs(instance, club_ids)
        elif clubs_csv is not None:
            self._assign_clubs(instance, self._csv_ids(clubs_csv))
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if trophies_raw is not None:
            instance.trophies.all().delete()
            for t in self._parse_trophies(trophies_raw):
                if t.get('name') and t.get('year'):
                    ZoneTrophy.objects.create(zone=instance, name=t['name'], year=int(t['year']))
        return instance
