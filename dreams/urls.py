"""Routes de l'application dreams."""

from django.urls import path

from . import views

app_name = "dreams"

urlpatterns = [
    path("", views.dream_list, name="list"),
    path("nouveau/", views.dream_create, name="create"),
    path("<int:pk>/", views.dream_detail, name="detail"),
    path("<int:pk>/image/", views.dream_image, name="image"),
    path("<int:pk>/supprimer/", views.dream_delete, name="delete"),
]
