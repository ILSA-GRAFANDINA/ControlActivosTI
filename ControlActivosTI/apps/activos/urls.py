from django.urls import path

from .views import (
    ActivoBaseSelectView,
    ActivoCreateView,
    ActivoDetailView,
    ActivoExportView,
    ActivoListView,
    ActivoQrEtiquetaView,
    ActivoQrEtiquetasMasivoView,
    ActivoQrImageView,
    ActivoVigenciaView,
    FacturasProveedorJsonView,
    TipoActivoAtributosJsonView,
)

app_name = "activos"

urlpatterns = [
    path("", ActivoListView.as_view(), name="lista"),
    path("exportar/", ActivoExportView.as_view(), name="exportar"),
    path("qr/etiquetas/", ActivoQrEtiquetasMasivoView.as_view(), name="qr-etiquetas-masivo"),
    path("nuevo/", ActivoCreateView.as_view(), name="nuevo"),
    path("nuevo/seleccionar-base/", ActivoBaseSelectView.as_view(), name="seleccionar-base"),
    path(
        "atributos/tipo/<int:tipo_id>/",
        TipoActivoAtributosJsonView.as_view(),
        name="atributos-tipo-json",
    ),
    path(
        "facturas/proveedor/",
        FacturasProveedorJsonView.as_view(),
        name="facturas-proveedor-json",
    ),
    path("<int:pk>/qr/", ActivoQrImageView.as_view(), name="qr-imagen"),
    path("<int:pk>/qr/etiqueta/", ActivoQrEtiquetaView.as_view(), name="qr-etiqueta"),
    path(
        "<int:pk>/<str:accion>/",
        ActivoVigenciaView.as_view(),
        name="vigencia",
    ),
    path("<int:pk>/", ActivoDetailView.as_view(), name="detalle"),
]
