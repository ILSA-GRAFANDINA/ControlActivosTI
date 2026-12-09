from django.contrib.auth.views import LogoutView
from django.urls import path

from .views import (
    CustomLoginView,
    MicrosoftCallbackView,
    MicrosoftLoginView,
    PerfilUsuarioView,
)

app_name = "accounts"

urlpatterns = [
    path("login/", CustomLoginView.as_view(), name="login"),
    path("microsoft/login/", MicrosoftLoginView.as_view(), name="microsoft-login"),
    path("microsoft/callback/", MicrosoftCallbackView.as_view(), name="microsoft-callback"),
    path("logout/", LogoutView.as_view(next_page="accounts:login"), name="logout"),
    path("perfil/", PerfilUsuarioView.as_view(), name="perfil"),
]
