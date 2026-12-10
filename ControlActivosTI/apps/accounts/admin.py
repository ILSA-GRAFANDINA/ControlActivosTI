from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import PerfilUsuario

User = get_user_model()


class PerfilUsuarioInline(admin.StackedInline):
    model = PerfilUsuario
    can_delete = False
    verbose_name_plural = "Alcance por país / Perfil"
    fields = ("pais", "es_visor_global", "entra_oid", "telefono", "cargo_visible", "foto", "bio")


class CustomUserAdmin(BaseUserAdmin):
    inlines = (PerfilUsuarioInline,)
    list_display = BaseUserAdmin.list_display + ("pais_asignado", "es_visor_global_activo")

    @admin.display(description="País")
    def pais_asignado(self, obj):
        perfil = getattr(obj, "perfil", None)
        if not perfil:
            return "-"
        if perfil.pais_id:
            return perfil.pais.nombre
        if perfil.es_visor_global:
            return "Todos (Solo lectura)"
        return "-"

    @admin.display(boolean=True, description="Visor global")
    def es_visor_global_activo(self, obj):
        perfil = getattr(obj, "perfil", None)
        return bool(perfil and perfil.es_visor_global)


try:
    admin.site.unregister(User)
except admin.sites.NotRegistered:
    pass
admin.site.register(User, CustomUserAdmin)


@admin.register(PerfilUsuario)
class PerfilUsuarioAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "pais",
        "es_visor_global",
        "entra_oid",
        "telefono",
        "cargo_visible",
        "updated_at",
    )
    list_filter = ("pais", "es_visor_global")
    search_fields = (
        "user__username",
        "user__first_name",
        "user__last_name",
        "user__email",
        "entra_oid",
        "telefono",
        "cargo_visible",
    )
