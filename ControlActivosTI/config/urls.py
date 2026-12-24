from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.agente.views import GlpiAgentEndpointView

from .admin2_views import (
    Admin2AtributoFormView,
    Admin2AtributoListView,
    Admin2AuditoriaView,
    Admin2CatalogCreateView,
    Admin2CatalogListView,
    Admin2CatalogosView,
    Admin2CatalogUpdateView,
    Admin2ConfiguracionAtributoDesactivarView,
    Admin2ConfiguracionAtributoFormView,
    Admin2ConfiguracionAtributoListView,
    Admin2ConvenioPlantillaBaseView,
    Admin2ConvenioProbarPdfView,
    Admin2ConveniosView,
    Admin2ConvenioTogglePlantillaView,
    Admin2CriterioBusquedaActivoView,
    Admin2HomeView,
    Admin2InventarioView,
    Admin2ReportesView,
    Admin2SeguridadView,
    Admin2UsuariosView,
)
from .views import HealthView, InicioView, ProtectedImageView, VisorGlobalView

admin.site.site_header = "ControlActivosTI"
admin.site.site_title = "ControlActivosTI Admin"
admin.site.index_title = "Administración interna"

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("admin/", admin.site.urls),
    path("admin2/", Admin2HomeView.as_view(), name="admin2-inicio"),
    path("admin2/usuarios/", Admin2UsuariosView.as_view(), name="admin2-usuarios"),
    path("admin2/catalogos/", Admin2CatalogosView.as_view(), name="admin2-catalogos"),
    path(
        "admin2/atributos-activos/", Admin2AtributoListView.as_view(), name="admin2-atributos-lista"
    ),
    path(
        "admin2/atributos-activos/nuevo/",
        Admin2AtributoFormView.as_view(),
        name="admin2-atributo-crear",
    ),
    path(
        "admin2/atributos-activos/<int:pk>/editar/",
        Admin2AtributoFormView.as_view(),
        name="admin2-atributo-editar",
    ),
    path(
        "admin2/atributos-por-tipo/",
        Admin2ConfiguracionAtributoListView.as_view(),
        name="admin2-configuraciones-atributos-lista",
    ),
    path(
        "admin2/atributos-por-tipo/nuevo/",
        Admin2ConfiguracionAtributoFormView.as_view(),
        name="admin2-configuracion-atributo-crear",
    ),
    path(
        "admin2/atributos-por-tipo/<int:pk>/editar/",
        Admin2ConfiguracionAtributoFormView.as_view(),
        name="admin2-configuracion-atributo-editar",
    ),
    path(
        "admin2/atributos-por-tipo/<int:pk>/desactivar/",
        Admin2ConfiguracionAtributoDesactivarView.as_view(),
        name="admin2-configuracion-atributo-desactivar",
    ),
    path(
        "admin2/criterios-busqueda-activos/",
        Admin2CriterioBusquedaActivoView.as_view(),
        name="admin2-criterios-busqueda-activos",
    ),
    path(
        "admin2/catalogos/<slug:catalog_slug>/",
        Admin2CatalogListView.as_view(),
        name="admin2-catalogo-lista",
    ),
    path(
        "admin2/catalogos/<slug:catalog_slug>/nuevo/",
        Admin2CatalogCreateView.as_view(),
        name="admin2-catalogo-crear",
    ),
    path(
        "admin2/catalogos/<slug:catalog_slug>/<int:pk>/editar/",
        Admin2CatalogUpdateView.as_view(),
        name="admin2-catalogo-editar",
    ),
    path("admin2/seguridad/", Admin2SeguridadView.as_view(), name="admin2-seguridad"),
    path("admin2/reportes/", Admin2ReportesView.as_view(), name="admin2-reportes"),
    path("admin2/inventario/", Admin2InventarioView.as_view(), name="admin2-inventario"),
    path("admin2/auditoria/", Admin2AuditoriaView.as_view(), name="admin2-auditoria"),
    path("admin2/convenios/", Admin2ConveniosView.as_view(), name="admin2-convenios"),
    path(
        "admin2/convenios/plantilla-base/",
        Admin2ConvenioPlantillaBaseView.as_view(),
        name="admin2-convenio-plantilla-base",
    ),
    path(
        "admin2/convenios/plantillas/<int:pk>/estado/",
        Admin2ConvenioTogglePlantillaView.as_view(),
        name="admin2-convenio-plantilla-estado",
    ),
    path(
        "admin2/convenios/plantillas/<int:pk>/probar-pdf/",
        Admin2ConvenioProbarPdfView.as_view(),
        name="admin2-convenio-probar-pdf",
    ),
    path("", InicioView.as_view(), name="inicio-raiz"),
    path("dashboard/", InicioView.as_view(), name="dashboard-inicio"),
    path("dashboard/visor-global/", VisorGlobalView.as_view(), name="dashboard-visor-global"),
    path("cuentas/", include("apps.accounts.urls")),
    path("activos/", include("apps.activos.urls")),
    path("colaboradores/", include("apps.colaboradores.urls")),
    path("proveedores/", include("apps.proveedores.urls")),
    path("facturas/", include("apps.facturas.urls")),
    path("asignaciones/", include("apps.asignaciones.urls")),
    path("notificaciones/", include("apps.notificaciones.urls")),
    path("depreciacion/", include("apps.depreciacion.urls")),
    path("actas/", include("apps.actas.urls")),
    path("agente/", include("apps.agente.urls")),
    path("importacion/", include("apps.importacion.urls")),
    path("api/agente/", GlpiAgentEndpointView.as_view(), name="glpi-agent-endpoint"),
    path("media/<path:path>", ProtectedImageView.as_view(), name="protected-image"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler400 = "config.error_views.error_400"
handler403 = "config.error_views.error_403"
handler404 = "config.error_views.error_404"
handler500 = "config.error_views.error_500"
