from django.core.exceptions import PermissionDenied
from django.db.models import Q

from apps.catalogos.models import Pais

from .models import PerfilUsuario


def get_user_profile(user):
    """Retorna el PerfilUsuario si el usuario está autenticado, o None."""
    if not user or not getattr(user, "is_authenticated", False):
        return None
    return PerfilUsuario.objects.select_related("pais").filter(user=user).first()


def get_user_pais(user):
    """Retorna el País asignado al usuario, o None si es visor global puro o superuser sin país."""
    if not user or not getattr(user, "is_authenticated", False):
        return None
    profile = get_user_profile(user)
    if profile is not None:
        if profile.pais_id:
            return profile.pais
        if profile.es_visor_global:
            return None
    if getattr(user, "is_superuser", False):
        return None
    return Pais.objects.filter(codigo="EC").first()


def is_global_viewer(user):
    """True si el usuario es visor global puro de solo lectura (sin país operativo asignado)."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return False
    profile = get_user_profile(user)
    return bool(profile and profile.es_visor_global and not profile.pais_id)


def can_access_global_viewer(user):
    """True si el usuario puede abrir la pestaña Visor global (Admin Global o habilitado)."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    profile = get_user_profile(user)
    return bool(profile and profile.es_visor_global)


def filter_by_pais(queryset, user, lookup="empresa__pais"):
    """Filtra un queryset al país del usuario cuando tiene país asignado."""
    pais = get_user_pais(user)
    if pais is None:
        return queryset
    return queryset.filter(Q(**{lookup: pais}) | Q(**{f"{lookup}__isnull": True}))


class PaisScopeMixin:
    """Mixin para CBVs que restringe get_queryset() al país del usuario."""

    pais_lookup = "empresa__pais"

    def get_queryset(self):
        queryset = super().get_queryset()
        return filter_by_pais(queryset, self.request.user, self.pais_lookup)


class ReadOnlyGlobalGuardMixin:
    """Bloquea vistas y acciones de escritura para visores globales."""

    def dispatch(self, request, *args, **kwargs):
        if is_global_viewer(request.user):
            raise PermissionDenied("El usuario visor global tiene acceso de solo lectura.")
        return super().dispatch(request, *args, **kwargs)


class PaisScopeAdminMixin:
    """Restringe un ModelAdmin de Django Admin al país del usuario cuando tiene país asignado.

    Un Admin Global (is_superuser=True sin país) conserva visibilidad de todos los países.
    Un Admin de país (ej. Admin_PE / Admin_EC) solo ve, crea, edita y elimina registros de su país.
    """

    pais_lookup = "pais"
    pais_field_name = None

    def _get_scoped_pais(self, request):
        return get_user_pais(request.user)

    def _resolve_obj_pais(self, obj):
        if obj is None or not self.pais_lookup:
            return None
        current = obj
        for part in self.pais_lookup.split("__"):
            current = getattr(current, part, None)
            if current is None:
                return None
        return current

    def _obj_belongs_to_user_pais(self, request, obj) -> bool:
        if obj is None:
            return True
        pais = self._get_scoped_pais(request)
        if pais is None:
            return True
        obj_pais = self._resolve_obj_pais(obj)
        return obj_pais is not None and obj_pais.pk == pais.pk

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        pais = self._get_scoped_pais(request)
        if pais is not None and self.pais_lookup:
            return queryset.filter(**{self.pais_lookup: pais})
        return queryset

    def has_view_permission(self, request, obj=None):
        if obj is not None and not self._obj_belongs_to_user_pais(request, obj):
            return False
        return super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        if obj is not None and not self._obj_belongs_to_user_pais(request, obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and not self._obj_belongs_to_user_pais(request, obj):
            return False
        return super().has_delete_permission(request, obj)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        pais = self._get_scoped_pais(request)
        if pais is not None:
            from apps.activos.models import Activo
            from apps.asignaciones.models import Asignacion, Devolucion
            from apps.catalogos.models import (
                Area,
                CentroCosto,
                Empresa,
                Ubicacion,
                UbicacionFisicaActivo,
            )
            from apps.colaboradores.models import Colaborador
            from apps.facturas.models import FacturaCompra
            from apps.proveedores.models import Proveedor

            fk_querysets = {
                "pais": Pais.objects.filter(pk=pais.pk),
                "pais_operacion": Pais.objects.filter(pk=pais.pk),
                "empresa": Empresa.objects.filter(pais=pais),
                "area": Area.objects.filter(pais=pais),
                "ubicacion": Ubicacion.objects.filter(pais=pais),
                "ubicacion_fisica": UbicacionFisicaActivo.objects.filter(pais=pais),
                "centro_costo": CentroCosto.objects.filter(empresa__pais=pais),
                "padre": CentroCosto.objects.filter(empresa__pais=pais),
                "colaborador": Colaborador.objects.filter(empresa__pais=pais),
                "activo": Activo.objects.filter(empresa__pais=pais),
                "proveedor": Proveedor.objects.filter(pais_operacion=pais),
                "proveedor_propietario": Proveedor.objects.filter(pais_operacion=pais),
                "factura_compra": FacturaCompra.objects.filter(empresa__pais=pais),
                "asignacion": Asignacion.objects.filter(colaborador__empresa__pais=pais),
                "devolucion": Devolucion.objects.filter(
                    asignacion__colaborador__empresa__pais=pais
                ),
            }
            if db_field.name in fk_querysets:
                kwargs["queryset"] = fk_querysets[db_field.name]

        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if pais is not None and formfield is not None and db_field.name in {
            "pais",
            "pais_operacion",
        }:
            formfield.empty_label = None
            formfield.initial = pais.pk
        return formfield

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        pais = self._get_scoped_pais(request)
        if pais is not None and db_field.name == "departamentos":
            from apps.catalogos.models import DepartamentoEmpresa

            kwargs["queryset"] = DepartamentoEmpresa.objects.filter(empresa__pais=pais)
        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        pais = self._get_scoped_pais(request)
        if pais is not None and self.pais_field_name:
            setattr(obj, self.pais_field_name, pais)
        super().save_model(request, obj, form, change)
