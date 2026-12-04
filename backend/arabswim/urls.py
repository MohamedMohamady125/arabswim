from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.views.static import serve
from rest_framework_simplejwt.views import TokenRefreshView
from core.invites import LoginView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/v1/auth/login/', LoginView.as_view(), name='token_obtain_pair'),
    path('api/v1/auth/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('api/v1/', include('core.urls')),
    path('api/v1/', include('swimmers.urls')),
    path('api/v1/', include('championships.urls')),
    path('api/v1/', include('records.urls')),
    path('api/v1/', include('medals.urls')),
    path('api/v1/', include('rankings.urls')),
    path('api/v1/', include('calendar_app.urls')),
    path('api/v1/', include('importer.urls')),
    path('api/v1/', include('teams.urls')),
    path('api/v1/', include('zones.urls')),
    path('api/v1/', include('news.urls')),
    path('api/v1/', include('market.urls')),
    path('api/v1/', include('academies.urls')),
    path('api/v1/', include('fame.urls')),
    path('api/v1/', include('media_app.urls')),
    path('api/v1/', include('qualifying_times.urls')),
    path('api/v1/', include('sponsors.urls')),
    path('api/v1/', include('coaches.urls')),
    path('api/v1/', include('referees.urls')),
    path('api/v1/', include('predictions.urls')),
    path('api/v1/', include('reports.urls')),
    path('api/v1/', include('lab.urls')),
    path('api/v1/analytics/', include('analytics.urls')),
]

# Serve uploaded media in all environments (Railway stores it on local disk;
# whitenoise only handles static files, not user uploads).
from core.images import serve_image, serve_media  # noqa: E402

urlpatterns += [
    # Right-sized copy of an upload for the slot that shows it
    re_path(r'^img/(?P<width>\d{1,4})/(?P<path>.*)$', serve_image),
    # serve_media gates claims/ (ID documents) behind a signed token
    re_path(r'^media/(?P<path>.*)$', serve_media),
]
