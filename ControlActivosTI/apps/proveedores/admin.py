from django.contrib import admin

from apps.accounts.scope import PaisScopeAdminMixin

from .models import Proveedor


@admin.register(Proveedor)
class ProveedorAdmin(PaisScopeAdminMixin, admin.ModelAdmin):
    pais_lookup = "pais_operacion"
    pais_field_name = "pais_operacion"
    list_display = (
        "identificacion",
        "razon_social",
        "nombre_comercial",
        "nombre_contacto",
        "pais_operacion",
        "pais",
        "activo",
    )
    search_fields = ("identificacion", "razon_social", "nombre_comercial", "nombre_contacto")
    list_filter = ("activo", "tipo_proveedor", "tipo_identificacion", "pais_operacion", "pais")
    readonly_fields = ("created_at", "updated_at")

    def save_model(self, request, obj, form, change):
        pais = self._get_scoped_pais(request)
        if pais is not None:
            obj.pais_operacion = pais
            if not obj.pais or obj.pais == "Ecuador":
                obj.pais = pais.nombre
        super().save_model(request, obj, form, change)
