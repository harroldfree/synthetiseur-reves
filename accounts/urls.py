"""Routes d'authentification."""

from django.contrib.auth import views as auth_views
from django.urls import path

from . import views
from .forms import LoginForm

app_name = "accounts"

urlpatterns = [
    path("inscription/", views.signup, name="signup"),
    path("activation-envoyee/", views.activation_sent, name="activation_sent"),
    path("activer/<uidb64>/<token>/", views.activate, name="activate"),
    path("renvoyer-activation/", views.resend_activation, name="resend_activation"),
    path(
        "connexion/",
        auth_views.LoginView.as_view(
            template_name="accounts/login.html",
            authentication_form=LoginForm,
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    path("deconnexion/", auth_views.LogoutView.as_view(), name="logout"),
]
