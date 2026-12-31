from rest_framework import serializers
from .models import CalendarEvent


class CalendarEventSerializer(serializers.ModelSerializer):
    # photo of the meet this entry points at, so the Calendar can show it
    meet_photo = serializers.SerializerMethodField()
    # The linked meet's identity, so a federation page can say what kind of
    # event this is and who is going without a second request.
    host_country = serializers.IntegerField(source='championship.country_id', read_only=True, default=None)
    classification_name = serializers.CharField(source='championship.classification.name', read_only=True, default=None)
    sub_classification_name = serializers.CharField(source='championship.sub_classification.name', read_only=True, default=None)
    participants = serializers.SerializerMethodField()

    def get_meet_photo(self, obj):
        champ = getattr(obj, 'championship', None)
        if not champ or not champ.meet_photo:
            return None
        request = self.context.get('request')
        url = champ.meet_photo.url
        return request.build_absolute_uri(url) if request else url

    def get_participants(self, obj):
        champ = getattr(obj, 'championship', None)
        if not champ:
            return []
        return [{'id': c.id, 'name': c.name, 'code': c.code, 'flag_url': c.flag_url}
                for c in champ.participating_countries.all()]

    class Meta:
        model = CalendarEvent
        fields = '__all__'
