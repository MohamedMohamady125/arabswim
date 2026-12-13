from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register(r'coaches', views.CoachViewSet)
router.register(r'coach-experiences', views.CoachExperienceViewSet)
router.register(r'coach-education', views.CoachEducationViewSet)
router.register(r'coach-certifications', views.CoachCertificationViewSet)

urlpatterns = [
    path('', include(router.urls)),
]
