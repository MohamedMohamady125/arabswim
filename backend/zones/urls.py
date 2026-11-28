from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register(r'zones', views.ZoneViewSet)
router.register(r'zone-board-members', views.ZoneBoardMemberViewSet)

urlpatterns = [path('', include(router.urls))]
