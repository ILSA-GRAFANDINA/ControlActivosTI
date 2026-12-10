from django.contrib import admin

from apps.accounts.scope import get_user_pais
from apps.activos.models import Activo

from .models import EquipoAgente
from .services import filter_equipos_agente_by_pais


@admin.register(EquipoAgente)
class EquipoAgenteAdmin(admin.ModelAdmin):
    list_display = (
        "hostname",
        "serial",
        "marca",
        "modelo",
        "ram_texto",
        "sistema_operativo",
        "usuario_actual",
        "tag",
        "estado_conciliacion",
        "activo",
        "ultimo_reporte",
    )
    list_filter = ("estado_conciliacion", "tag", "marca")
    search_fields = ("hostname", "serial", "device_id", "usuario_actual", "ip_principal")
    readonly_fields = ("primer_reporte", "ultimo_reporte", "total_reportes")

    def get_queryset(self, request):
        return filter_equipos_agente_by_pais(super().get_queryset(request), request.user)

    def _belongs_to_user_pais(self, request, obj):
        if obj is None or get_user_pais(request.user) is None:
            return True
        return filter_equipos_agente_by_pais(
            EquipoAgente.objects.filter(pk=obj.pk), request.user
        ).exists()

    def has_view_permission(self, request, obj=None):
        if obj is not None and not self._belongs_to_user_pais(request, obj):
            return False
        return super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        if obj is not None and not self._belongs_to_user_pais(request, obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and not self._belongs_to_user_pais(request, obj):
            return False
        return super().has_delete_permission(request, obj)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        pais = get_user_pais(request.user)
        if pais is not None and db_field.name == "activo":
            kwargs["queryset"] = Activo.objects.filter(empresa__pais=pais)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)
