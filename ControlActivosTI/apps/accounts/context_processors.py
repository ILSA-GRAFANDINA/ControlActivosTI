from .models import PerfilUsuario


def current_user_profile(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {
            "current_user_profile": None,
            "usuario_pais": None,
            "es_visor_global": False,
            "puede_editar_tenant": False,
        }

    profile = PerfilUsuario.objects.select_related("pais").filter(user=request.user).first()
    visor_global = bool(profile and profile.es_visor_global)
    return {
        "current_user_profile": profile,
        "usuario_pais": None if visor_global else (profile.pais if profile else None),
        "es_visor_global": visor_global,
        "puede_editar_tenant": not visor_global,
    }
