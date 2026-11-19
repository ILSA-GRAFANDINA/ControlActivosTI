from django.contrib import admin

from .models import PerfilUsuario


@admin.register(PerfilUsuario)
class PerfilUsuarioAdmin(admin.ModelAdmin):
    list_display = ("user", "pais", "es_visor_global", "telefono", "cargo_visible", "updated_at")
    list_filter = ("pais", "es_visor_global")
    search_fields = (
        "user__username",
        "user__first_name",
        "user__last_name",
        "telefono",
        "cargo_visible",
    )
