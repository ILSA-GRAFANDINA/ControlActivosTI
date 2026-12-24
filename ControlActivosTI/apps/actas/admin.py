from django.contrib import admin

from apps.accounts.scope import PaisScopeAdminMixin, get_user_pais

from .models import ActaEntrega, ConfiguracionActas, PlantillaConvenio


class AdminGlobalOnlyMixin:
    def _es_admin_global(self, request):
        return bool(
            request.user.is_authenticated
            and request.user.is_superuser
            and get_user_pais(request.user) is None
        )

    def has_module_permission(self, request):
        return self._es_admin_global(request)

    def has_view_permission(self, request, obj=None):
        return self._es_admin_global(request)

    def has_add_permission(self, request):
        return self._es_admin_global(request)

    def has_change_permission(self, request, obj=None):
        return self._es_admin_global(request)

    def has_delete_permission(self, request, obj=None):
        return self._es_admin_global(request)


@admin.register(ConfiguracionActas)
class ConfiguracionActasAdmin(AdminGlobalOnlyMixin, admin.ModelAdmin):
    list_display = ("__str__", "usar_convenio_entrega_pdf", "updated_by", "updated_at")
    readonly_fields = ("updated_by", "updated_at")

    def has_add_permission(self, request):
        return super().has_add_permission(request) and not ConfiguracionActas.objects.exists()

    def save_model(self, request, obj, form, change):
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(PlantillaConvenio)
class PlantillaConvenioAdmin(PaisScopeAdminMixin, admin.ModelAdmin):
    pais_lookup = "pais"
    pais_field_name = "pais"
    list_display = ("nombre", "tipo", "version", "pais", "empresa", "activa", "updated_at")
    list_filter = ("tipo", "activa", "pais")
    search_fields = ("nombre", "version", "empresa__nombre", "pais__nombre")
    readonly_fields = ("uploaded_by", "created_at", "updated_at")

    def save_model(self, request, obj, form, change):
        if not obj.uploaded_by_id:
            obj.uploaded_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(ActaEntrega)
class ActaEntregaAdmin(PaisScopeAdminMixin, admin.ModelAdmin):
    pais_lookup = "asignacion__colaborador__empresa__pais"
    list_display = (
        "asignacion",
        "devolucion",
        "tipo",
        "nombre_archivo",
        "version_plantilla",
        "usuario_generador",
        "fecha_generacion",
    )
    search_fields = (
        "asignacion__codigo_asignacion",
        "asignacion__detalles__activo__codigo",
        "asignacion__detalles__activo__serie",
        "asignacion__colaborador__nombres",
        "asignacion__colaborador__apellidos",
        "nombre_archivo",
    )
    list_filter = ("tipo", "version_plantilla", "fecha_generacion")
    list_select_related = ("asignacion", "devolucion", "usuario_generador")
