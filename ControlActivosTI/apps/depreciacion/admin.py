from django.contrib import admin

from apps.accounts.scope import PaisScopeAdminMixin

from .models import ConfiguracionAlertasDepreciacion, EventoNotificacionDepreciacion


@admin.register(ConfiguracionAlertasDepreciacion)
class ConfiguracionAlertasDepreciacionAdmin(PaisScopeAdminMixin, admin.ModelAdmin):
    pais_lookup = "pais"
    pais_field_name = "pais"
    list_display = (
        "pais",
        "alerta_previa_meses",
        "frecuencia_recordatorio_meses",
        "mostrar_valor_residual",
        "updated_at",
    )

    def has_add_permission(self, request):
        pais = self._get_scoped_pais(request)
        if pais is not None:
            return not ConfiguracionAlertasDepreciacion.objects.filter(pais=pais).exists()
        return super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EventoNotificacionDepreciacion)
class EventoNotificacionDepreciacionAdmin(PaisScopeAdminMixin, admin.ModelAdmin):
    pais_lookup = "activo__empresa__pais"
    list_display = (
        "activo",
        "tipo",
        "fecha_programada",
        "destinatarios",
        "omitido",
        "created_at",
    )
    list_filter = ("tipo", "omitido", "fecha_programada")
    search_fields = ("activo__codigo",)
    readonly_fields = tuple(field.name for field in EventoNotificacionDepreciacion._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
