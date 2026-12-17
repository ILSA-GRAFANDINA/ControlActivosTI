import secrets

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View

from apps.accounts.scope import ReadOnlyGlobalGuardMixin, get_user_pais, is_global_viewer
from apps.catalogos.models import Pais

from .services import (
    IMPORT_TABS,
    IMPORT_TABS_BY_SLUG,
    ImportacionError,
    analizar_archivo_importacion,
    build_template_workbook,
    confirmar_importacion,
)

PENDING_IMPORT_SESSION_KEY = "importacion_masiva_pendiente"


class ImportacionAccessMixin(LoginRequiredMixin, ReadOnlyGlobalGuardMixin):
    """Controla autenticación, bloqueo de visor global, permisos y país destino."""

    def get_slug(self) -> str:
        slug = (self.kwargs.get("tipo") or IMPORT_TABS[0]["slug"]).strip().lower()
        if slug not in IMPORT_TABS_BY_SLUG:
            raise Http404("Tipo de importación no encontrado.")
        return slug

    def get_spec(self) -> dict:
        return IMPORT_TABS_BY_SLUG[self.get_slug()]

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if is_global_viewer(request.user):
            raise PermissionDenied("El usuario visor global tiene acceso de solo lectura.")
        spec = self.get_spec()
        required_perm = spec.get("required_perm")
        if required_perm and not request.user.has_perm(required_perm):
            raise PermissionDenied("No tienes permisos para importar este tipo de registros.")
        return super().dispatch(request, *args, **kwargs)

    def resolve_target_pais(self) -> tuple[Pais | None, bool]:
        user_pais = get_user_pais(self.request.user)
        if user_pais is not None:
            return user_pais, False

        paises = list(Pais.objects.filter(activo=True).order_by("nombre"))
        if not paises:
            return None, True

        raw_pais = (
            self.request.POST.get("pais_id")
            or self.request.GET.get("pais")
            or ""
        ).strip()

        selected = None
        if raw_pais:
            if raw_pais.isdigit():
                selected = next((p for p in paises if p.pk == int(raw_pais)), None)
            else:
                selected = next(
                    (p for p in paises if p.codigo.upper() == raw_pais.upper()),
                    None,
                )

        if selected is None:
            selected = next((p for p in paises if p.codigo == "EC"), paises[0])
        return selected, True

    def build_panel_url(self, slug: str, pais: Pais | None, es_admin_global: bool) -> str:
        url = reverse("importacion:panel", kwargs={"tipo": slug})
        if es_admin_global and pais is not None:
            return f"{url}?pais={pais.pk}"
        return url

    def build_context(
        self,
        *,
        slug: str,
        pais_destino: Pais | None,
        es_admin_global: bool,
        preview: dict | None = None,
        confirm_token: str = "",
        upload_error: str = "",
    ) -> dict:
        spec = IMPORT_TABS_BY_SLUG[slug]
        paises_disponibles = (
            list(Pais.objects.filter(activo=True).order_by("nombre"))
            if es_admin_global
            else ([pais_destino] if pais_destino else [])
        )

        tabs = []
        for idx, tab in enumerate(IMPORT_TABS, start=1):
            req_perm = tab.get("required_perm")
            allowed = True if not req_perm else self.request.user.has_perm(req_perm)
            tabs.append(
                {
                    "orden": idx,
                    "slug": tab["slug"],
                    "title": tab["title"],
                    "description": tab["description"],
                    "active": tab["slug"] == slug,
                    "allowed": allowed,
                    "url": self.build_panel_url(tab["slug"], pais_destino, es_admin_global),
                }
            )

        plantilla_url = reverse("importacion:plantilla", kwargs={"tipo": slug})
        confirmar_url = reverse("importacion:confirmar", kwargs={"tipo": slug})
        if es_admin_global and pais_destino is not None:
            plantilla_url = f"{plantilla_url}?pais={pais_destino.pk}"

        doc_label = "DNI" if pais_destino and pais_destino.codigo == "PE" else "Cédula"

        return {
            "tabs": tabs,
            "spec": spec,
            "slug": slug,
            "pais_destino": pais_destino,
            "es_admin_global": es_admin_global,
            "paises_disponibles": paises_disponibles,
            "plantilla_url": plantilla_url,
            "confirmar_url": confirmar_url,
            "panel_url": self.build_panel_url(slug, pais_destino, es_admin_global),
            "preview": preview,
            "confirm_token": confirm_token,
            "upload_error": upload_error,
            "doc_label": doc_label,
        }


class ImportacionInicioView(ImportacionAccessMixin, View):
    """Redirige al primer importador disponible."""

    def get(self, request, *args, **kwargs):
        pais_destino, es_admin_global = self.resolve_target_pais()
        return redirect(self.build_panel_url(IMPORT_TABS[0]["slug"], pais_destino, es_admin_global))


class ImportacionPanelView(ImportacionAccessMixin, View):
    """Muestra la pestaña de importación (paso 1 y 2) y procesa el Dry-Run."""

    template_name = "importacion/panel.html"

    def get(self, request, *args, **kwargs):
        slug = self.get_slug()
        pais_destino, es_admin_global = self.resolve_target_pais()
        context = self.build_context(
            slug=slug,
            pais_destino=pais_destino,
            es_admin_global=es_admin_global,
        )
        return render(request, self.template_name, context)

    def post(self, request, *args, **kwargs):
        slug = self.get_slug()
        pais_destino, es_admin_global = self.resolve_target_pais()
        request.session.pop(PENDING_IMPORT_SESSION_KEY, None)

        if pais_destino is None:
            context = self.build_context(
                slug=slug,
                pais_destino=None,
                es_admin_global=es_admin_global,
                upload_error="No existe ningún país activo configurado para realizar la importación.",
            )
            return render(request, self.template_name, context)

        archivo = request.FILES.get("archivo")
        if not archivo:
            context = self.build_context(
                slug=slug,
                pais_destino=pais_destino,
                es_admin_global=es_admin_global,
                upload_error="Selecciona un archivo Excel (.xlsx) antes de analizar.",
            )
            return render(request, self.template_name, context)

        try:
            preview = analizar_archivo_importacion(slug, archivo, pais_destino)
        except ImportacionError as exc:
            context = self.build_context(
                slug=slug,
                pais_destino=pais_destino,
                es_admin_global=es_admin_global,
                upload_error=str(exc),
            )
            return render(request, self.template_name, context)

        confirm_token = ""
        if preview["puede_confirmar"]:
            confirm_token = secrets.token_urlsafe(24)
            request.session[PENDING_IMPORT_SESSION_KEY] = {
                "token": confirm_token,
                "slug": slug,
                "pais_id": pais_destino.pk,
                "archivo": preview["archivo"],
                "registros_validos": preview["registros_validos"],
            }

        context = self.build_context(
            slug=slug,
            pais_destino=pais_destino,
            es_admin_global=es_admin_global,
            preview=preview,
            confirm_token=confirm_token,
        )
        return render(request, self.template_name, context)


class ImportacionPlantillaView(ImportacionAccessMixin, View):
    """Descarga la plantilla .xlsx dinámica con catálogos del país destino."""

    def get(self, request, *args, **kwargs):
        slug = self.get_slug()
        pais_destino, _ = self.resolve_target_pais()
        if pais_destino is None:
            raise Http404("No hay un país activo disponible para generar la plantilla.")

        content, filename = build_template_workbook(slug, pais_destino)
        response = HttpResponse(
            content,
            content_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response


class ImportacionConfirmarView(ImportacionAccessMixin, View):
    """Paso 3: confirma y guarda atómicamente los registros validados en el Dry-Run."""

    def post(self, request, *args, **kwargs):
        slug = self.get_slug()
        pais_destino, es_admin_global = self.resolve_target_pais()
        panel_url = self.build_panel_url(slug, pais_destino, es_admin_global)

        pending = request.session.pop(PENDING_IMPORT_SESSION_KEY, None)
        token = (request.POST.get("confirm_token") or "").strip()

        if (
            not pending
            or not token
            or not secrets.compare_digest(str(pending.get("token", "")), token)
            or pending.get("slug") != slug
            or pais_destino is None
            or pending.get("pais_id") != pais_destino.pk
        ):
            messages.error(
                request,
                "La previsualización expiró o no coincide con el país/tipo seleccionado. "
                "Vuelve a subir el archivo para analizarlo.",
            )
            return redirect(panel_url)

        try:
            resultado = confirmar_importacion(
                slug,
                pending["registros_validos"],
                pais=pais_destino,
                user=request.user,
                archivo=pending["archivo"],
            )
        except ImportacionError as exc:
            messages.error(request, str(exc))
            return redirect(panel_url)

        messages.success(
            request,
            f"Importación completada: se crearon {resultado['total_creados']} registro(s) "
            f"de {resultado['titulo']} en {resultado['pais_nombre']}.",
        )
        return redirect(panel_url)
