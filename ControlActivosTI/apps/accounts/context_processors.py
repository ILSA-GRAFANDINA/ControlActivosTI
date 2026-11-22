from apps.catalogos.models import Empresa

from .models import PerfilUsuario


def current_user_profile(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {
            "current_user_profile": None,
            "usuario_pais": None,
            "usuario_empresas_titulo": "",
            "es_visor_global": False,
            "puede_editar_tenant": False,
        }

    profile = PerfilUsuario.objects.select_related("pais").filter(user=request.user).first()
    visor_global = bool(profile and profile.es_visor_global)
    usuario_pais = None if visor_global else (profile.pais if profile else None)
    empresas_titulo = ""
    if usuario_pais is not None:
        empresas = list(
            Empresa.objects.filter(pais=usuario_pais, activo=True)
            .order_by("nombre")
            .values_list("nombre", flat=True)
        )
        empresas_titulo = " / ".join(empresas) if empresas else usuario_pais.nombre
    return {
        "current_user_profile": profile,
        "usuario_pais": usuario_pais,
        "usuario_empresas_titulo": empresas_titulo,
        "es_visor_global": visor_global,
        "puede_editar_tenant": not visor_global,
    }
