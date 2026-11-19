from django.core.exceptions import PermissionDenied

from .models import PerfilUsuario


def get_user_profile(user):
    """Retorna el PerfilUsuario si el usuario está autenticado, o None."""
    if not user or not getattr(user, "is_authenticated", False):
        return None
    return PerfilUsuario.objects.select_related("pais").filter(user=user).first()


def get_user_pais(user):
    """Retorna el País asignado al usuario, o None si es global o sin restricción."""
    profile = get_user_profile(user)
    if profile is None or profile.es_visor_global:
        return None
    return profile.pais


def is_global_viewer(user):
    """True si el usuario es visor global (ve todos los países en modo solo lectura)."""
    profile = get_user_profile(user)
    return bool(profile and profile.es_visor_global)


def filter_by_pais(queryset, user, lookup="empresa__pais"):
    """Filtra un queryset al país del usuario cuando tiene país asignado."""
    pais = get_user_pais(user)
    if pais is None:
        return queryset
    return queryset.filter(**{lookup: pais})


class PaisScopeMixin:
    """Mixin para CBVs que restringe get_queryset() al país del usuario."""

    pais_lookup = "empresa__pais"

    def get_queryset(self):
        queryset = super().get_queryset()
        return filter_by_pais(queryset, self.request.user, self.pais_lookup)


class ReadOnlyGlobalGuardMixin:
    """Bloquea operaciones de escritura (POST/PUT/PATCH/DELETE) para visores globales."""

    def dispatch(self, request, *args, **kwargs):
        if request.method not in ("GET", "HEAD", "OPTIONS") and is_global_viewer(request.user):
            raise PermissionDenied("El usuario visor global tiene acceso de solo lectura.")
        return super().dispatch(request, *args, **kwargs)
