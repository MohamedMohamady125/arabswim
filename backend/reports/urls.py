from django.urls import path

from . import views
from . import catalogue

urlpatterns = [
    path('reports/catalogue/', catalogue.catalogue),
    path('reports/run/<str:section>/<str:report_id>/', catalogue.run),
    path('reports/overview/', views.overview),
    path('reports/medal-table/', views.medal_table),
    path('reports/top-times/', views.top_times),
    path('reports/participation/', views.participation),
    path('reports/records/', views.records_report),
    path('reports/swimmer/', views.swimmer_report),
    path('reports/age/', views.age_report),
    path('reports/improvement/', views.improvement_report),
    path('reports/high-performance/', views.high_performance),
]
