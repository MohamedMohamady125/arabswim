from rest_framework import serializers
from .models import Swimmer, SwimmerNickname
from core.serializers import CountrySerializer


class SwimmerNicknameSerializer(serializers.ModelSerializer):
    class Meta:
        model = SwimmerNickname
        fields = ['id', 'nickname']


class PrivateContactMixin:
    """email/phone are PII (many swimmers are minors): visible only to an
    admin or the swimmer's own account, blanked for everyone else."""

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        from core.permissions import is_admin
        own = bool(user and user.is_authenticated
                   and getattr(user, 'swimmer_id', None) == instance.pk)
        if not (is_admin(user) or own):
            data.pop('email', None)
            data.pop('phone', None)
        return data


class SwimmerListSerializer(PrivateContactMixin, serializers.ModelSerializer):
    nationality_detail = CountrySerializer(source='nationality', read_only=True)
    age = serializers.IntegerField(read_only=True)
    is_verified = serializers.SerializerMethodField()

    class Meta:
        model = Swimmer
        fields = ['id', 'name', 'date_of_birth', 'birth_year', 'nationality', 'nationality_detail',
                  'sex', 'club', 'photo', 'email', 'phone', 'age', 'is_relay_team', 'is_retired',
                  'is_verified']

    def get_is_verified(self, obj):
        return hasattr(obj, 'account') and obj.account is not None


class SwimmerDetailSerializer(PrivateContactMixin, serializers.ModelSerializer):
    nationality_detail = CountrySerializer(source='nationality', read_only=True)
    age = serializers.IntegerField(read_only=True)
    nicknames = SwimmerNicknameSerializer(many=True, read_only=True)
    is_verified = serializers.SerializerMethodField()

    class Meta:
        model = Swimmer
        fields = ['id', 'name', 'date_of_birth', 'birth_year', 'nationality', 'nationality_detail',
                  'sex', 'club', 'photo', 'email', 'phone', 'instagram_url', 'facebook_url',
                  'youtube_url', 'tiktok_url', 'x_url',
                  'age', 'nicknames', 'is_relay_team', 'is_retired', 'is_verified',
                  'created_at', 'updated_at']

    def get_is_verified(self, obj):
        return hasattr(obj, 'account') and obj.account is not None


class SwimmerCreateUpdateSerializer(serializers.ModelSerializer):
    nicknames = serializers.ListField(child=serializers.CharField(), required=False, write_only=True)

    class Meta:
        model = Swimmer
        fields = ['id', 'name', 'date_of_birth', 'birth_year', 'nationality', 'sex',
                  'club', 'photo', 'email', 'phone', 'instagram_url', 'facebook_url',
                  'youtube_url', 'tiktok_url', 'x_url',
                  'nicknames', 'is_retired', 'is_relay_team']

    def create(self, validated_data):
        nicknames = validated_data.pop('nicknames', [])
        swimmer = Swimmer.objects.create(**validated_data)
        for nick in nicknames:
            SwimmerNickname.objects.create(swimmer=swimmer, nickname=nick)
        return swimmer

    def update(self, instance, validated_data):
        nicknames = validated_data.pop('nicknames', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if nicknames is not None:
            instance.nicknames.all().delete()
            for nick in nicknames:
                SwimmerNickname.objects.create(swimmer=instance, nickname=nick)
        return instance
