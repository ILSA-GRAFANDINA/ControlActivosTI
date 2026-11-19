import mimetypes

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.files.storage import default_storage
from django.db import connection
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404, JsonResponse
from django.views import View
from django.views.generic import TemplateView

from apps.accounts.scope import filter_by_pais, is_global_viewer
from apps.activos.models import Activo
from apps.asignaciones.models import Asignacion, AsignacionDetalle
from apps.colaboradores.models import Colaborador

mimetypes.add_type("image/webp", ".webp")

ASIGNACIONES_ABIERTAS = [
    Asignacion.EstadoAsignacion.ACTIVA,
    Asignacion.EstadoAsignacion.PARCIAL,
]

ACTIVO_VIGENTE_Q = Q(activo=True)
ESTADO_ASIGNABLE_Q = (
    ACTIVO_VIGENTE_Q
    & Q(estado_activo__permite_asignacion=True)
    & ~Q(estado_activo__nombre__icontains="repar")
    & ~Q(estado_activo__nombre__icontains="cuarentena")
)

ESTADO_ASIGNADO_Q = ACTIVO_VIGENTE_Q & Q(estado_activo__nombre__iexact="Asignado")


class HealthView(View):
    """Sonda minima; deliberadamente no expone configuracion ni excepciones."""

    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception:
            return JsonResponse({"status": "unavailable", "database": "unavailable"}, status=503)
        return JsonResponse({"status": "ok", "database": "ok", "version": "1.0"})


class ProtectedImageView(LoginRequiredMixin, View):
    """Entrega solo imagenes funcionales; nunca documentos del MEDIA_ROOT."""

    allowed_prefixes = ("activos/", "perfiles/", "actas/")

    def get(self, request, path):
        normalized = path.replace("\\", "/").lstrip("/")
        if ".." in normalized.split("/") or not normalized.startswith(self.allowed_prefixes):
            raise Http404
        content_type, _ = mimetypes.guess_type(normalized)
        if (
            not content_type
            or not content_type.startswith("image/")
            or not default_storage.exists(normalized)
        ):
            raise Http404
        response = FileResponse(default_storage.open(normalized, "rb"), content_type=content_type)
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, max-age=3600"
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        activos_vigentes = filter_by_pais(
            Activo.objects.filter(activo=True), self.request.user, "empresa__pais"
        )
        activos_propios_vigentes = activos_vigentes.filter(
            modalidad_tenencia=Activo.ModalidadTenencia.PROPIO
        )
        total_activos = activos_vigentes.count()
        total_activos_arrendados = activos_vigentes.filter(
            modalidad_tenencia=Activo.ModalidadTenencia.ARRENDADO
        ).count()
        colaboradores_qs = filter_by_pais(
            Colaborador.objects.all(), self.request.user, "empresa__pais"
        )
        asignaciones_qs = filter_by_pais(
            Asignacion.objects.all(), self.request.user, "colaborador__empresa__pais"
        )
        total_colaboradores = colaboradores_qs.count()
        total_colaboradores_activos = colaboradores_qs.filter(
            estado=Colaborador.EstadoColaborador.ACTIVO
        ).count()
        asignaciones_activas = asignaciones_qs.filter(
            estado_asignacion__in=ASIGNACIONES_ABIERTAS
        ).count()
        activos_disponibles = activos_vigentes.filter(ESTADO_ASIGNABLE_Q).count()
        activos_asignados = activos_vigentes.filter(ESTADO_ASIGNADO_Q).count()
        valor_total_activos = (
            activos_propios_vigentes.aggregate(total=Sum("valor")).get("total") or 0
        )
        totales_moneda = [
            {
                "codigo": item["empresa__pais__moneda_codigo"] or "USD",
                "simbolo": item["empresa__pais__moneda_simbolo"] or "$",
                "total": item["total"] or 0,
            }
            for item in (
                activos_propios_vigentes.values(
                    "empresa__pais__moneda_codigo",
                    "empresa__pais__moneda_simbolo",
                )
                .annotate(total=Sum("valor"))
                .order_by("empresa__pais__moneda_codigo")
            )
            if item["total"] is not None
        ]

        activos_por_estado = list(
            activos_vigentes.values("estado_activo_id", "estado_activo__nombre")
            .annotate(total=Count("id"))
            .order_by("-total", "estado_activo__nombre")
        )
        activos_por_tipo = list(
            activos_vigentes.values("tipo_activo__nombre")
            .annotate(total=Count("id"))
            .order_by("-total", "tipo_activo__nombre")[:8]
        )
        activos_por_tipo_resumen = list(
            activos_vigentes.values("tipo_activo__nombre")
            .annotate(
                total=Count("id"),
                disponibles=Count("id", filter=ESTADO_ASIGNABLE_Q),
                asignados=Count("id", filter=ESTADO_ASIGNADO_Q),
            )
            .order_by("tipo_activo__nombre")
        )
        activos_por_ceco = list(
            filter_by_pais(
                AsignacionDetalle.objects.filter(
                    activa=True,
                    asignacion__estado_asignacion__in=ASIGNACIONES_ABIERTAS,
                    activo__activo=True,
                ),
                self.request.user,
                "activo__empresa__pais",
            )
            .values(
                "asignacion__centro_costo__codigo",
                "asignacion__centro_costo__nombre",
            )
            .annotate(total=Count("id"))
            .order_by("-total", "asignacion__centro_costo__codigo")[:10]
        )
        activos_por_empresa = list(
            activos_vigentes.values("empresa__nombre")
            .annotate(total=Count("id"))
            .order_by("-total", "empresa__nombre")[:8]
        )

        ultimas_asignaciones = (
            asignaciones_qs.select_related(
                "colaborador",
                "usuario_responsable",
            )
            .prefetch_related("detalles__activo")
            .order_by("-fecha_asignacion", "-id")[:5]
        )

        alertas = [
            {
                "titulo": "Activos listos para asignación",
                "valor": activos_disponibles,
                "tono": "emerald",
                "detalle": "Equipos que pueden entregarse de inmediato.",
            },
            {
                "titulo": "Activos actualmente asignados",
                "valor": activos_asignados,
                "tono": "cyan",
                "detalle": "Inventario que ya está en manos de colaboradores.",
            },
            {
                "titulo": "Colaboradores no activos",
                "valor": total_colaboradores - total_colaboradores_activos,
                "tono": "amber",
                "detalle": "Registros para revisar antes de nuevas asignaciones.",
            },
            {
                "titulo": "Asignaciones activas",
                "valor": asignaciones_activas,
                "tono": "rose",
                "detalle": "Procesos abiertos pendientes de devolución o seguimiento.",
            },
        ]

        context.update(
            {
                "total_activos": total_activos,
                "total_activos_arrendados": total_activos_arrendados,
                "total_colaboradores": total_colaboradores,
                "total_colaboradores_activos": total_colaboradores_activos,
                "asignaciones_activas": asignaciones_activas,
                "activos_disponibles": activos_disponibles,
                "activos_asignados": activos_asignados,
                "valor_total_activos": valor_total_activos,
                "totales_moneda": totales_moneda,
                "es_visor_global": is_global_viewer(self.request.user),
                "ultimas_asignaciones": ultimas_asignaciones,
                "alertas": alertas,
                "activos_estado_labels": [
                    item["estado_activo__nombre"] or "Sin estado" for item in activos_por_estado
                ],
                "activos_estado_data": [item["total"] for item in activos_por_estado],
                "activos_estado_ids": [item["estado_activo_id"] for item in activos_por_estado],
                "activos_tipo_labels": [item["tipo_activo__nombre"] for item in activos_por_tipo],
                "activos_tipo_data": [item["total"] for item in activos_por_tipo],
                "activos_tipo_resumen": activos_por_tipo_resumen,
                "cecos_labels": [self._formatear_ceco_label(item) for item in activos_por_ceco],
                "cecos_data": [item["total"] for item in activos_por_ceco],
                "activos_empresa_labels": [
                    item["empresa__nombre"] or "Sin empresa" for item in activos_por_empresa
                ],
                "activos_empresa_data": [item["total"] for item in activos_por_empresa],
            }
        )
        return context

    def _formatear_ceco_label(self, item):
        codigo = item["asignacion__centro_costo__codigo"] or "Sin CECO"
        nombre = item["asignacion__centro_costo__nombre"]
        return f"{codigo} - {nombre}" if nombre else codigo


# El contexto del dashboard se conserva separado de la entrega protegida de
# imágenes. La clase se declara aquí porque sus consultas están implementadas
# arriba y se reutilizan sin duplicar lógica.
class InicioView(ProtectedImageView, TemplateView):
    template_name = "dashboard/inicio.html"

    def get(self, request, *args, **kwargs):
        return TemplateView.get(self, request, *args, **kwargs)
