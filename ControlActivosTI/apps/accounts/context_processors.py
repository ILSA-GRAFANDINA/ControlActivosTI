from apps.catalogos.models import Empresa

from .models import PerfilUsuario
from .scope import can_access_global_viewer, get_user_pais, is_global_viewer


def current_user_profile(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {
            "current_user_profile": None,
            "usuario_pais": None,
            "usuario_empresas_titulo": "",
            "es_visor_global": False,
            "puede_ver_visor_global": False,
            "puede_editar_tenant": False,
        }

    profile = PerfilUsuario.objects.select_related("pais").filter(user=request.user).first()
    visor_solo_lectura = is_global_viewer(request.user)
    puede_ver_global = can_access_global_viewer(request.user)
    usuario_pais = get_user_pais(request.user)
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
        "es_visor_global": visor_solo_lectura,
        "puede_ver_visor_global": puede_ver_global,
        "puede_editar_tenant": not visor_solo_lectura,
    }
