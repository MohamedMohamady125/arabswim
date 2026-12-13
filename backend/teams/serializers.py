from rest_framework import serializers
from .models import Team, Trophy, BoardMember, TrainingSession
from core.serializers import CountrySerializer, ValidatedImageFieldsMixin


class TrainingSessionSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrainingSession
        fields = ['id', 'team', 'academy', 'date', 'start_time', 'end_time',
                  'location', 'coach_name', 'group_name', 'age_group', 'notes']

    def validate(self, attrs):
        team = attrs.get('team', getattr(self.instance, 'team', None))
        academy = attrs.get('academy', getattr(self.instance, 'academy', None))
        if not team and not academy:
            raise serializers.ValidationError('A team or academy is required.')
        return attrs


class TrophySerializer(serializers.ModelSerializer):
    class Meta:
        model = Trophy
        fields = ['id', 'team', 'name', 'year']
        extra_kwargs = {'team': {'required': False}}


class TeamListSerializer(serializers.ModelSerializer):
    country_detail = CountrySerializer(source='country', read_only=True)
    swimmers_count = serializers.SerializerMethodField()

    class Meta:
        model = Team
        fields = ['id', 'name', 'country', 'country_detail', 'logo', 'banner',
                  'is_national_team', 'is_academy', 'founded_year', 'swimmers_count']

    def get_swimmers_count(self, obj):
        # Prefer annotation (single query) set by the viewset list action
        annotated = getattr(obj, 'swimmers_count_annotated', None)
        if annotated is not None:
            return annotated
        from swimmers.models import Swimmer
        return Swimmer.objects.filter(club__iexact=obj.name).count()


class TeamDetailSerializer(serializers.ModelSerializer):
    country_detail = CountrySerializer(source='country', read_only=True)
    trophies = TrophySerializer(many=True, read_only=True)

    class Meta:
        model = Team
        fields = '__all__'


class TeamCreateUpdateSerializer(ValidatedImageFieldsMixin, serializers.ModelSerializer):
    IMAGE_FIELDS = ('logo', 'banner')
    trophies_data = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = Team
        fields = ['id', 'name', 'country', 'logo', 'banner', 'founded_year', 'description',
                  'website', 'address', 'email', 'phone', 'is_national_team', 'is_academy',
                  'instagram_url', 'facebook_url', 'youtube_url', 'tiktok_url', 'x_url',
                  'zone', 'trophies_data']

    def validate(self, attrs):
        from core.social import clean_social_fields
        return clean_social_fields(attrs)

    def _parse_trophies(self, value):
        if not value:
            return []
        if isinstance(value, list):
            return value
        import json
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except (json.JSONDecodeError, TypeError):
            return []

    def create(self, validated_data):
        trophies_raw = validated_data.pop('trophies_data', '')
        trophies_data = self._parse_trophies(trophies_raw)
        team = Team.objects.create(**validated_data)
        for t in trophies_data:
            if t.get('name') and t.get('year'):
                Trophy.objects.create(team=team, name=t['name'], year=int(t['year']))
        return team

    def update(self, instance, validated_data):
        trophies_raw = validated_data.pop('trophies_data', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if trophies_raw is not None:
            trophies_data = self._parse_trophies(trophies_raw)
            instance.trophies.all().delete()
            for t in trophies_data:
                if t.get('name') and t.get('year'):
                    Trophy.objects.create(team=instance, name=t['name'], year=int(t['year']))
        return instance


class BoardMemberSerializer(serializers.ModelSerializer):
    class Meta:
        model = BoardMember
        fields = ['id', 'team', 'name', 'role', 'photo', 'email', 'phone', 'bio', 'order']

    def validate_photo(self, value):
        if value:
            from core.uploads import validate_image
            err = validate_image(value)
            if err:
                raise serializers.ValidationError(err)
        return value
