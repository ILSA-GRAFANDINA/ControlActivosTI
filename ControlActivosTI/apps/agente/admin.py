from django.contrib import admin

from .models import EquipoAgente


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
