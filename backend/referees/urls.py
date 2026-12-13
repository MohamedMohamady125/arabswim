from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register(r'referees', views.RefereeViewSet)
router.register(r'referee-experiences', views.RefereeExperienceViewSet)
router.register(r'referee-education', views.RefereeEducationViewSet)
router.register(r'referee-certifications', views.RefereeCertificationViewSet)

urlpatterns = [
    path('', include(router.urls)),
]
