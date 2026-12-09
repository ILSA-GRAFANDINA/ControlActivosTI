import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import FormView

from .entra import (
    EntraAuthError,
    complete_entra_auth_flow,
    initiate_entra_auth_flow,
    is_entra_configured,
    is_local_login_enabled,
    resolve_user_from_entra_claims,
)
from .forms import CustomAuthenticationForm, PerfilUsuarioForm
from .models import PerfilUsuario

logger = logging.getLogger("controlactivos")


class CustomLoginView(LoginView):
    template_name = "registration/login.html"
    authentication_form = CustomAuthenticationForm
    redirect_authenticated_user = True

    def get_success_url(self):
        return reverse_lazy("dashboard-inicio")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["entra_enabled"] = is_entra_configured()
        context["local_login_enabled"] = is_local_login_enabled()
        return context

    def post(self, request, *args, **kwargs):
        if not is_local_login_enabled():
            messages.error(
                request,
                "El inicio de sesión con contraseña local está deshabilitado. "
                "Ingresa con tu cuenta de Microsoft.",
            )
            return redirect("accounts:login")
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        if self.request.POST.get("remember_me"):
            self.request.session.set_expiry(60 * 60 * 24 * 14)
        else:
            self.request.session.set_expiry(0)
        return response


class MicrosoftLoginView(View):
    def get(self, request):
        if request.user.is_authenticated:
            return redirect("dashboard-inicio")
        try:
            auth_uri = initiate_entra_auth_flow(request, next_url=request.GET.get("next", ""))
        except EntraAuthError as exc:
            messages.error(request, str(exc))
            return redirect("accounts:login")
        return redirect(auth_uri)


class MicrosoftCallbackView(View):
    def get(self, request):
        try:
            claims, next_url = complete_entra_auth_flow(request)
            user = resolve_user_from_entra_claims(claims)
        except EntraAuthError as exc:
            messages.error(request, str(exc))
            return redirect("accounts:login")

        backend = (
            settings.AUTHENTICATION_BACKENDS[0]
            if settings.AUTHENTICATION_BACKENDS
            else "django.contrib.auth.backends.ModelBackend"
        )
        auth_login(request, user, backend=backend)
        request.session.set_expiry(0)
        logger.info("Inicio de sesión exitoso via Microsoft Entra ID: user=%s", user.get_username())
        return redirect(next_url or reverse("dashboard-inicio"))


class PerfilUsuarioView(LoginRequiredMixin, FormView):
    template_name = "accounts/perfil.html"
    form_class = PerfilUsuarioForm

    def get_profile(self):
        profile, _ = PerfilUsuario.objects.get_or_create(user=self.request.user)
        return profile

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        kwargs["profile"] = self.get_profile()
        return kwargs

    def get_success_url(self):
        return reverse("accounts:perfil")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        user = self.request.user
        full_name = user.get_full_name().strip()
        context["profile"] = profile
        context["full_name"] = full_name or user.get_username()
        context["profile_title"] = "Mi perfil"
        return context

    def form_valid(self, form):
        form.save()
        messages.success(self.request, "Tu perfil fue actualizado correctamente.")
        return redirect(self.get_success_url())
