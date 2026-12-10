"""Routes de l'application dreams."""

from django.urls import path

from . import views

app_name = "dreams"

urlpatterns = [
    path("", views.dream_list, name="list"),
    path("nouveau/", views.dream_create, name="create"),
    path("tableau-de-bord/", views.dashboard, name="dashboard"),
    path("monitoring/", views.monitoring, name="monitoring"),
    path("<int:pk>/", views.dream_detail, name="detail"),
    path("<int:pk>/statut/", views.dream_status, name="status"),
    path("<int:pk>/evenements/", views.dream_events, name="events"),
    path("<int:pk>/image/", views.dream_image, name="image"),
    path("<int:pk>/supprimer/", views.dream_delete, name="delete"),
    path("<int:pk>/relancer/", views.dream_retry, name="retry"),
]
