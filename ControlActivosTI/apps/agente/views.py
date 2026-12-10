import base64
import json
import secrets

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import DetailView, ListView

from apps.accounts.scope import ReadOnlyGlobalGuardMixin, filter_by_pais
from apps.activos.models import Activo

from .models import EquipoAgente
from .services import (
    calcular_diferencias_hardware,
    filter_equipos_agente_by_pais,
    parsear_solicitud_agente,
    procesar_inventario_glpi,
    sincronizar_hardware_a_activo,
)


def _autenticar_agente(request) -> bool:
    token_esperado = getattr(settings, "GLPI_AGENT_TOKEN", "")
    user_esperado = getattr(settings, "GLPI_AGENT_USERNAME", "")
    pass_esperado = getattr(settings, "GLPI_AGENT_PASSWORD", "")

    if not token_esperado and not pass_esperado:
        return not getattr(settings, "IS_PRODUCTION", False)

    header_token = request.headers.get("X-Agent-Token", "").strip()
    if token_esperado and header_token and secrets.compare_digest(header_token, token_esperado):
        return True

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Basic "):
        try:
            decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
            username, _, password = decoded.partition(":")
        except (ValueError, UnicodeDecodeError):
            return False
        if token_esperado and secrets.compare_digest(password, token_esperado):
            return True
        if pass_esperado and secrets.compare_digest(password, pass_esperado):
            if not user_esperado or secrets.compare_digest(username, user_esperado):
                return True
    return False


@method_decorator(csrf_exempt, name="dispatch")
class GlpiAgentEndpointView(View):
    """Endpoint compatible con GLPI-Agent (protocolo JSON y XML)."""

    def get(self, request):
        return JsonResponse(
            {
                "status": "ok",
                "service": "ControlActivosTI GLPI-Agent Receiver",
                "protocols": ["json", "xml"],
            }
        )

    def post(self, request):
        if not _autenticar_agente(request):
            # Consumir el cuerpo antes de responder 401 para evitar que Gunicorn cierre
            # la conexion mientras Apache (mod_proxy) aun transmite un inventario grande (502).
            try:
                _ = request.body
            except Exception:
                pass
            response = JsonResponse({"status": "error", "message": "Unauthorized"}, status=401)
            response["WWW-Authenticate"] = 'Basic realm="ControlActivosTI-Agent"'
            return response

        try:
            formato, action, payload = parsear_solicitud_agente(
                request.body,
                content_encoding=request.META.get("HTTP_CONTENT_ENCODING", ""),
                content_type=request.content_type or "",
            )
        except ValueError as exc:
            return JsonResponse({"status": "error", "message": str(exc)}, status=400)
        except Exception as exc:
            return JsonResponse(
                {"status": "error", "message": f"Payload invalido: {exc}"}, status=400
            )

        freq = int(getattr(settings, "GLPI_AGENT_PROLOG_FREQ", 24))

        if action in {"contact", "prolog"}:
            if formato == "json":
                return JsonResponse(
                    {
                        "status": "ok",
                        "expiration": str(freq),
                        "tasks": {
                            "inventory": {
                                "server": "glpi",
                            }
                        },
                    }
                )
            xml_reply = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                f"<REPLY><PROLOG_FREQ>{freq}</PROLOG_FREQ><RESPONSE>SEND</RESPONSE></REPLY>"
            )
            return HttpResponse(xml_reply, content_type="application/xml")

        if action == "inventory" or "content" in payload:
            try:
                equipo = procesar_inventario_glpi(payload)
            except ValueError as exc:
                return JsonResponse({"status": "error", "message": str(exc)}, status=400)

            if formato == "json":
                return JsonResponse(
                    {
                        "status": "ok",
                        "message": "Inventory received",
                        "equipo_id": equipo.pk,
                        "estado_conciliacion": equipo.estado_conciliacion,
                    }
                )
            xml_reply = '<?xml version="1.0" encoding="UTF-8"?><REPLY><RESPONSE>ACCOUNT_UPDATE</RESPONSE></REPLY>'
            return HttpResponse(xml_reply, content_type="application/xml")

        return JsonResponse(
            {"status": "ok", "message": f"Accion '{action or 'desconocida'}' ignorada."}
        )


class EquipoAgenteListView(LoginRequiredMixin, ListView):
    model = EquipoAgente
    template_name = "agente/lista.html"
    context_object_name = "equipos"

    def get_queryset(self):
        qs = filter_equipos_agente_by_pais(
            EquipoAgente.objects.select_related("activo", "activo__empresa").all(),
            self.request.user,
        )
        estado = (self.request.GET.get("estado") or "").strip().upper()
        if estado in EquipoAgente.EstadoConciliacion.values:
            qs = qs.filter(estado_conciliacion=estado)
        busqueda = (self.request.GET.get("q") or "").strip()
        if busqueda:
            qs = qs.filter(
                Q(hostname__icontains=busqueda)
                | Q(serial__icontains=busqueda)
                | Q(marca__icontains=busqueda)
                | Q(modelo__icontains=busqueda)
                | Q(usuario_actual__icontains=busqueda)
                | Q(tag__icontains=busqueda)
                | Q(ip_principal__icontains=busqueda)
            )
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        todos = filter_equipos_agente_by_pais(EquipoAgente.objects.all(), self.request.user)
        context["total_equipos"] = todos.count()
        context["total_vinculados"] = todos.filter(
            estado_conciliacion=EquipoAgente.EstadoConciliacion.VINCULADO
        ).count()
        context["total_descubiertos"] = todos.filter(
            estado_conciliacion=EquipoAgente.EstadoConciliacion.DESCUBIERTO
        ).count()
        context["total_ignorados"] = todos.filter(
            estado_conciliacion=EquipoAgente.EstadoConciliacion.IGNORADO
        ).count()
        context["estado_filtro"] = (self.request.GET.get("estado") or "").strip().upper()
        context["busqueda"] = (self.request.GET.get("q") or "").strip()
        context["endpoint_url"] = self.request.build_absolute_uri("/api/agente/")
        return context


class EquipoAgenteDetailView(LoginRequiredMixin, DetailView):
    model = EquipoAgente
    template_name = "agente/detalle.html"
    context_object_name = "equipo"

    def get_queryset(self):
        return filter_equipos_agente_by_pais(
            EquipoAgente.objects.select_related("activo", "activo__empresa").all(),
            self.request.user,
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        payload = self.object.payload_raw or {}
        content = payload.get("content") if isinstance(payload, dict) else {}
        if not isinstance(content, dict):
            content = {}
        softwares = content.get("softwares") or []
        if isinstance(softwares, dict):
            softwares = [softwares]
        storages = content.get("storages") or []
        if isinstance(storages, dict):
            storages = [storages]
        networks = content.get("networks") or []
        if isinstance(networks, dict):
            networks = [networks]
        monitors = content.get("monitors") or []
        if isinstance(monitors, dict):
            monitors = [monitors]

        context["softwares"] = softwares[:100]
        context["storages"] = storages
        context["networks"] = networks
        context["monitors"] = monitors
        context["payload_pretty"] = json.dumps(payload, indent=2, ensure_ascii=False)
        context["diferencias_hardware"] = (
            calcular_diferencias_hardware(self.object, self.object.activo)
            if self.object.activo_id
            else []
        )
        return context


class EquipoAgenteIgnorarView(LoginRequiredMixin, ReadOnlyGlobalGuardMixin, View):
    def post(self, request, pk):
        equipo = get_object_or_404(
            filter_equipos_agente_by_pais(EquipoAgente.objects.all(), request.user),
            pk=pk,
        )
        if equipo.activo_id:
            messages.warning(
                request,
                "Este equipo está vinculado a un activo. Desvincúlalo primero si deseas ignorarlo.",
            )
            return redirect("agente:detalle", pk=equipo.pk)

        if equipo.estado_conciliacion == EquipoAgente.EstadoConciliacion.IGNORADO:
            equipo.estado_conciliacion = EquipoAgente.EstadoConciliacion.DESCUBIERTO
            equipo.save(update_fields=["estado_conciliacion", "ultimo_reporte"])
            messages.success(
                request,
                f"El equipo {equipo.hostname or equipo.device_id} volvió al estado Descubierto.",
            )
        else:
            equipo.estado_conciliacion = EquipoAgente.EstadoConciliacion.IGNORADO
            equipo.save(update_fields=["estado_conciliacion", "ultimo_reporte"])
            messages.info(
                request,
                f"El equipo {equipo.hostname or equipo.device_id} fue marcado como Ignorado.",
            )
        return redirect(request.POST.get("next") or reverse("agente:lista"))


class EquipoAgenteVincularView(LoginRequiredMixin, ReadOnlyGlobalGuardMixin, View):
    template_name = "agente/vincular.html"

    def _activos_disponibles(self, request, busqueda=""):
        qs = (
            filter_by_pais(
                Activo.objects.select_related("tipo_activo", "empresa", "estado_activo")
                .filter(activo=True, equipo_agente__isnull=True)
                .order_by("-created_at", "codigo"),
                request.user,
                "empresa__pais",
            )
        )
        if busqueda:
            qs = qs.filter(
                Q(codigo__icontains=busqueda)
                | Q(serie__icontains=busqueda)
                | Q(marca__icontains=busqueda)
                | Q(modelo__icontains=busqueda)
                | Q(codigo_sap__icontains=busqueda)
            )
        return qs[:50]

    def get(self, request, pk):
        equipo = get_object_or_404(
            filter_equipos_agente_by_pais(EquipoAgente.objects.all(), request.user),
            pk=pk,
        )
        busqueda = (request.GET.get("q") or "").strip()
        return render(
            request,
            self.template_name,
            {
                "equipo": equipo,
                "busqueda": busqueda,
                "activos": self._activos_disponibles(request, busqueda),
            },
        )

    def post(self, request, pk):
        equipo = get_object_or_404(
            filter_equipos_agente_by_pais(EquipoAgente.objects.all(), request.user),
            pk=pk,
        )
        activo_id = (request.POST.get("activo_id") or "").strip()
        if not activo_id.isdigit():
            messages.error(request, "Debes seleccionar un activo válido para vincular.")
            return redirect("agente:vincular", pk=equipo.pk)

        activo = get_object_or_404(
            filter_by_pais(
                Activo.objects.filter(activo=True, equipo_agente__isnull=True),
                request.user,
                "empresa__pais",
            ),
            pk=int(activo_id),
        )
        equipo.activo = activo
        equipo.estado_conciliacion = EquipoAgente.EstadoConciliacion.VINCULADO
        equipo.save(update_fields=["activo", "estado_conciliacion", "ultimo_reporte"])

        sincronizados = []
        if request.POST.get("sincronizar_hardware") == "1":
            sincronizados = sincronizar_hardware_a_activo(equipo, activo)

        if sincronizados:
            messages.success(
                request,
                f"Equipo vinculado a {activo.codigo} y sincronizado ({', '.join(sincronizados)}).",
            )
        else:
            messages.success(request, f"Equipo vinculado correctamente al activo {activo.codigo}.")
        return redirect("activos:detalle", pk=activo.pk)


class EquipoAgenteDesvincularView(LoginRequiredMixin, ReadOnlyGlobalGuardMixin, View):
    def post(self, request, pk):
        equipo = get_object_or_404(
            filter_equipos_agente_by_pais(EquipoAgente.objects.all(), request.user),
            pk=pk,
        )
        codigo = equipo.activo.codigo if equipo.activo_id else ""
        equipo.activo = None
        equipo.estado_conciliacion = EquipoAgente.EstadoConciliacion.DESCUBIERTO
        equipo.save(update_fields=["activo", "estado_conciliacion", "ultimo_reporte"])
        messages.info(
            request,
            f"Se desvinculó el equipo {equipo.hostname or equipo.device_id}"
            + (f" del activo {codigo}." if codigo else "."),
        )
        return redirect(request.POST.get("next") or reverse("agente:detalle", args=[equipo.pk]))


class EquipoAgenteSincronizarActivoView(LoginRequiredMixin, ReadOnlyGlobalGuardMixin, View):
    def post(self, request, pk):
        equipo = get_object_or_404(
            filter_equipos_agente_by_pais(
                EquipoAgente.objects.select_related("activo"),
                request.user,
            ),
            pk=pk,
        )
        if not equipo.activo_id:
            messages.warning(request, "Este equipo todavía no está vinculado a ningún activo.")
            return redirect("agente:detalle", pk=equipo.pk)

        activo = get_object_or_404(
            filter_by_pais(Activo.objects.all(), request.user, "empresa__pais"),
            pk=equipo.activo_id,
        )
        actualizados = sincronizar_hardware_a_activo(equipo, activo)
        if actualizados:
            messages.success(
                request,
                f"Especificaciones sincronizadas en {activo.codigo}: {', '.join(actualizados)}.",
            )
        else:
            messages.info(
                request,
                f"El activo {activo.codigo} ya tiene las especificaciones sincronizadas con el agente.",
            )
        return redirect(request.POST.get("next") or reverse("activos:detalle", args=[activo.pk]))
