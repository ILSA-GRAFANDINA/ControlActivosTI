"""Integración de inicio de sesión con Microsoft Entra ID (OIDC / MSAL)."""

import logging
import re

import msal
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import transaction
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from apps.catalogos.models import Pais

from .models import PerfilUsuario

logger = logging.getLogger("controlactivos")

ENTRA_SCOPES = ["User.Read"]
SESSION_FLOW_KEY = "entra_auth_flow"
SESSION_NEXT_KEY = "entra_next_url"

GROUP_ADMIN_PAIS = "Entra_AdminPais"
GROUP_OPERADOR = "Entra_Operador"
GROUP_VISOR_GLOBAL = "Entra_VisorGlobal"

ADMIN_PAIS_PERMISSIONS = (
    ("catalogos", "view_pais"),
    ("catalogos", "view_area"),
    ("catalogos", "add_area"),
    ("catalogos", "change_area"),
    ("catalogos", "delete_area"),
    ("catalogos", "view_cargo"),
    ("catalogos", "add_cargo"),
    ("catalogos", "change_cargo"),
    ("catalogos", "delete_cargo"),
    ("catalogos", "view_empresa"),
    ("catalogos", "add_empresa"),
    ("catalogos", "change_empresa"),
    ("catalogos", "delete_empresa"),
    ("catalogos", "view_departamentoempresa"),
    ("catalogos", "add_departamentoempresa"),
    ("catalogos", "change_departamentoempresa"),
    ("catalogos", "delete_departamentoempresa"),
    ("catalogos", "view_ubicacion"),
    ("catalogos", "add_ubicacion"),
    ("catalogos", "change_ubicacion"),
    ("catalogos", "delete_ubicacion"),
    ("catalogos", "view_ubicacionfisicaactivo"),
    ("catalogos", "add_ubicacionfisicaactivo"),
    ("catalogos", "change_ubicacionfisicaactivo"),
    ("catalogos", "delete_ubicacionfisicaactivo"),
    ("catalogos", "view_centrocosto"),
    ("catalogos", "add_centrocosto"),
    ("catalogos", "change_centrocosto"),
    ("catalogos", "delete_centrocosto"),
    ("catalogos", "view_estadoactivo"),
    ("catalogos", "add_estadoactivo"),
    ("catalogos", "change_estadoactivo"),
    ("catalogos", "delete_estadoactivo"),
    ("catalogos", "view_tipoeventoactivo"),
    ("catalogos", "add_tipoeventoactivo"),
    ("catalogos", "change_tipoeventoactivo"),
    ("catalogos", "delete_tipoeventoactivo"),
    ("activos", "view_activo"),
    ("activos", "add_activo"),
    ("activos", "change_activo"),
    ("activos", "delete_activo"),
    ("activos", "change_asset_type_controlled"),
    ("activos", "view_eventoactivo"),
    ("activos", "add_eventoactivo"),
    ("activos", "change_eventoactivo"),
    ("activos", "delete_eventoactivo"),
    ("activos", "view_fotoactivo"),
    ("activos", "add_fotoactivo"),
    ("activos", "change_fotoactivo"),
    ("activos", "delete_fotoactivo"),
    ("activos", "view_valoratributoactivo"),
    ("activos", "add_valoratributoactivo"),
    ("activos", "change_valoratributoactivo"),
    ("activos", "delete_valoratributoactivo"),
    ("colaboradores", "view_colaborador"),
    ("colaboradores", "add_colaborador"),
    ("colaboradores", "change_colaborador"),
    ("colaboradores", "delete_colaborador"),
    ("asignaciones", "view_asignacion"),
    ("asignaciones", "add_asignacion"),
    ("asignaciones", "change_asignacion"),
    ("asignaciones", "delete_asignacion"),
    ("asignaciones", "view_asignaciondetalle"),
    ("asignaciones", "add_asignaciondetalle"),
    ("asignaciones", "change_asignaciondetalle"),
    ("asignaciones", "delete_asignaciondetalle"),
    ("asignaciones", "view_devolucion"),
    ("asignaciones", "add_devolucion"),
    ("asignaciones", "change_devolucion"),
    ("asignaciones", "delete_devolucion"),
    ("asignaciones", "view_devoluciondetalle"),
    ("asignaciones", "add_devoluciondetalle"),
    ("asignaciones", "change_devoluciondetalle"),
    ("asignaciones", "delete_devoluciondetalle"),
    ("asignaciones", "view_evidenciaentrega"),
    ("asignaciones", "add_evidenciaentrega"),
    ("asignaciones", "change_evidenciaentrega"),
    ("asignaciones", "delete_evidenciaentrega"),
    ("asignaciones", "view_evidenciadevolucion"),
    ("asignaciones", "add_evidenciadevolucion"),
    ("asignaciones", "change_evidenciadevolucion"),
    ("asignaciones", "delete_evidenciadevolucion"),
    ("actas", "view_actaentrega"),
    ("actas", "add_actaentrega"),
    ("actas", "change_actaentrega"),
    ("facturas", "view_facturacompra"),
    ("facturas", "add_facturacompra"),
    ("facturas", "change_facturacompra"),
    ("facturas", "delete_facturacompra"),
    ("facturas", "associate_facturacompra"),
    ("facturas", "download_facturacompra"),
    ("facturas", "replace_facturacompra"),
    ("facturas", "archive_facturacompra"),
    ("facturas", "view_eventofactura"),
    ("facturas", "view_reemplazodocumentofactura"),
    ("proveedores", "view_proveedor"),
    ("proveedores", "add_proveedor"),
    ("proveedores", "change_proveedor"),
    ("proveedores", "delete_proveedor"),
    ("proveedores", "change_proveedor_status"),
    ("depreciacion", "view_configuracionalertasdepreciacion"),
    ("depreciacion", "add_configuracionalertasdepreciacion"),
    ("depreciacion", "change_configuracionalertasdepreciacion"),
    ("depreciacion", "configure_alertas_depreciacion"),
    ("depreciacion", "view_eventonotificaciondepreciacion"),
    ("agente", "view_equipoagente"),
    ("agente", "add_equipoagente"),
    ("agente", "change_equipoagente"),
    ("agente", "delete_equipoagente"),
)

OPERADOR_PERMISSIONS = (
    ("actas", "view_actaentrega"),
    ("asignaciones", "view_asignacion"),
    ("asignaciones", "view_devolucion"),
    ("activos", "view_activo"),
    ("activos", "add_activo"),
    ("activos", "change_activo"),
    ("proveedores", "view_proveedor"),
    ("proveedores", "add_proveedor"),
    ("proveedores", "change_proveedor"),
    ("proveedores", "change_proveedor_status"),
    ("facturas", "view_facturacompra"),
    ("facturas", "add_facturacompra"),
    ("facturas", "change_facturacompra"),
    ("facturas", "associate_facturacompra"),
    ("facturas", "download_facturacompra"),
    ("facturas", "archive_facturacompra"),
    ("facturas", "replace_facturacompra"),
)

VISOR_GLOBAL_PERMISSIONS = (
    ("actas", "view_actaentrega"),
    ("asignaciones", "view_asignacion"),
    ("asignaciones", "view_devolucion"),
    ("activos", "view_activo"),
    ("proveedores", "view_proveedor"),
    ("facturas", "view_facturacompra"),
    ("facturas", "download_facturacompra"),
)


class EntraAuthError(Exception):
    """Error controlado durante el flujo de autenticación con Microsoft Entra ID."""


def is_entra_configured() -> bool:
    return bool(
        getattr(settings, "ENTRA_ENABLED", False)
        and getattr(settings, "ENTRA_TENANT_ID", "")
        and getattr(settings, "ENTRA_CLIENT_ID", "")
        and getattr(settings, "ENTRA_CLIENT_SECRET", "")
    )


def is_local_login_enabled() -> bool:
    if not is_entra_configured():
        return True
    return bool(getattr(settings, "ENTRA_LOCAL_LOGIN_ENABLED", True))


def get_entra_authority() -> str:
    return f"https://login.microsoftonline.com/{settings.ENTRA_TENANT_ID}"


def get_entra_redirect_uri(request) -> str:
    configured = getattr(settings, "ENTRA_REDIRECT_URI", "").strip()
    if configured:
        return configured
    return request.build_absolute_uri(reverse("accounts:microsoft-callback"))


def build_msal_app() -> msal.ConfidentialClientApplication:
    return msal.ConfidentialClientApplication(
        client_id=settings.ENTRA_CLIENT_ID,
        authority=get_entra_authority(),
        client_credential=settings.ENTRA_CLIENT_SECRET,
    )


def _sanitize_next_url(request, next_url: str) -> str:
    candidate = (next_url or "").strip()
    if candidate and url_has_allowed_host_and_scheme(
        url=candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return ""


def initiate_entra_auth_flow(request, next_url: str = "") -> str:
    """Inicia el Authorization Code Flow con Entra ID y guarda el estado en sesión."""
    if not is_entra_configured():
        raise EntraAuthError("El inicio de sesión con Microsoft Entra ID no está configurado.")

    try:
        app = build_msal_app()
        flow = app.initiate_auth_code_flow(
            scopes=ENTRA_SCOPES,
            redirect_uri=get_entra_redirect_uri(request),
        )
    except Exception as exc:
        logger.exception("Error iniciando flujo OIDC con Microsoft Entra ID.")
        raise EntraAuthError(
            "No se pudo conectar con Microsoft Entra ID. Verifica la configuración."
        ) from exc

    auth_uri = flow.get("auth_uri")
    if not auth_uri:
        logger.warning("MSAL no devolvió auth_uri: %s", flow)
        raise EntraAuthError("No se pudo iniciar la autenticación con Microsoft.")

    request.session[SESSION_FLOW_KEY] = flow
    request.session[SESSION_NEXT_KEY] = _sanitize_next_url(request, next_url)
    return auth_uri


def complete_entra_auth_flow(request) -> tuple[dict, str]:
    """Valida el callback de Microsoft, intercambia el código y retorna (claims, next_url)."""
    if not is_entra_configured():
        raise EntraAuthError("El inicio de sesión con Microsoft Entra ID no está configurado.")

    auth_flow = request.session.pop(SESSION_FLOW_KEY, None)
    next_url = request.session.pop(SESSION_NEXT_KEY, "")

    if not isinstance(auth_flow, dict):
        raise EntraAuthError(
            "La sesión de inicio de sesión con Microsoft expiró o no es válida. Inténtalo de nuevo."
        )

    auth_response = {key: value for key, value in request.GET.items()}
    if "error" in auth_response:
        error_code = auth_response.get("error", "")
        error_desc = auth_response.get("error_description", "")
        logger.warning("Entra ID devolvió error en callback: %s - %s", error_code, error_desc)
        if error_code == "access_denied":
            raise EntraAuthError("Acceso cancelado o no autorizado en Microsoft Entra ID.")
        raise EntraAuthError(
            "Microsoft Entra ID rechazó el inicio de sesión. Verifica tus permisos con TI."
        )

    try:
        app = build_msal_app()
        result = app.acquire_token_by_auth_code_flow(auth_flow, auth_response)
    except ValueError as exc:
        logger.warning("Error de validación de estado OIDC en callback de Entra ID: %s", exc)
        raise EntraAuthError(
            "La respuesta de Microsoft no pudo validarse. Intenta iniciar sesión nuevamente."
        ) from exc
    except Exception as exc:
        logger.exception("Error intercambiando código de autorización con Microsoft Entra ID.")
        raise EntraAuthError(
            "No se pudo completar la autenticación con Microsoft. Inténtalo nuevamente."
        ) from exc

    if not isinstance(result, dict) or "error" in result:
        logger.warning(
            "MSAL error al adquirir token: %s - %s",
            result.get("error") if isinstance(result, dict) else "unknown",
            result.get("error_description") if isinstance(result, dict) else "",
        )
        raise EntraAuthError(
            "No se pudo validar tu identidad con Microsoft Entra ID. Inténtalo nuevamente."
        )

    claims = result.get("id_token_claims") or {}
    if not isinstance(claims, dict) or not claims:
        raise EntraAuthError("Microsoft no devolvió los datos de identidad esperados.")

    expected_tid = settings.ENTRA_TENANT_ID.lower()
    token_tid = str(claims.get("tid") or "").strip().lower()
    if not token_tid or token_tid != expected_tid:
        logger.warning("Token Entra ID con tid inesperado: %s", token_tid)
        raise EntraAuthError("La cuenta de Microsoft no pertenece a la organización autorizada.")

    if getattr(settings, "ENTRA_REQUIRE_MFA_CLAIM", False):
        amr = claims.get("amr") or []
        if isinstance(amr, str):
            amr = [amr]
        if "mfa" not in [str(item).lower() for item in amr]:
            logger.warning(
                "Login Entra ID rechazado por ausencia de claim MFA (oid=%s, amr=%s)",
                claims.get("oid"),
                amr,
            )
            raise EntraAuthError(
                "El acceso requiere autenticación multifactor (MFA) verificada en Microsoft."
            )

    return claims, _sanitize_next_url(request, next_url)


def _extract_candidate_emails(claims: dict) -> list[str]:
    candidates = []
    for key in ("email", "preferred_username", "upn"):
        value = str(claims.get(key) or "").strip().lower()
        if value and "@" in value and value not in candidates:
            candidates.append(value)
    return candidates


def _extract_names(claims: dict) -> tuple[str, str]:
    first_name = str(claims.get("given_name") or "").strip()
    last_name = str(claims.get("family_name") or "").strip()
    if not first_name and not last_name:
        full_name = str(claims.get("name") or "").strip()
        if full_name:
            parts = full_name.split(None, 1)
            first_name = parts[0]
            last_name = parts[1] if len(parts) > 1 else ""
    return first_name[:150], last_name[:150]


def _extract_entra_roles(claims: dict) -> list[str]:
    raw_roles = claims.get("roles") or []
    if isinstance(raw_roles, str):
        raw_roles = [raw_roles]
    roles = []
    for item in raw_roles:
        value = str(item or "").strip()
        if value:
            roles.append(value)
    return roles


def _parse_entra_roles(roles: list[str]) -> tuple[str, str | None]:
    """Interpreta los App Roles de Entra ID y retorna (rol_funcional, codigo_pais | None).

    Soporta tanto roles separados (ej. ['Operador', 'Pais_EC'], ['Admin', 'Pais_CO'])
    como roles combinados (ej. ['Operador_EC'], ['Admin_EC'], ['Admin_Global'], ['VisorGlobal']).
    Si VisorGlobal aparece mezclado con otro rol, prevalece VisorGlobal por seguridad (solo lectura).
    """
    es_visor = False
    es_admin = False
    es_operador = False
    pais_codigo = None

    for raw in roles:
        normalized = raw.strip().lower().replace("-", "_").replace(".", "_")
        if normalized in {"visorglobal", "visor_global"}:
            es_visor = True
        elif normalized in {"admin", "admin_global", "administrador"}:
            es_admin = True
        elif normalized.startswith("admin_"):
            es_admin = True
            suffix = normalized.split("_", 1)[1].strip().upper()
            if suffix and suffix != "GLOBAL":
                pais_codigo = suffix
        elif normalized == "operador":
            es_operador = True
        elif normalized.startswith("operador_"):
            es_operador = True
            suffix = normalized.split("_", 1)[1].strip().upper()
            if suffix:
                pais_codigo = suffix
        elif normalized.startswith("pais_"):
            suffix = normalized.split("_", 1)[1].strip().upper()
            if suffix:
                pais_codigo = suffix

    if es_visor:
        if es_admin or es_operador:
            logger.warning(
                "Usuario Entra ID tiene VisorGlobal mezclado con roles de escritura (%s); "
                "se aplica VisorGlobal (solo lectura) por seguridad.",
                roles,
            )
        return "visor_global", None
    if es_admin:
        return "admin", pais_codigo
    return "operador", pais_codigo


def _ensure_permission_group(group_name: str, perm_specs: tuple[tuple[str, str], ...]) -> Group:
    group, _ = Group.objects.get_or_create(name=group_name)
    desired_perms = []
    for app_label, codename in perm_specs:
        perm = Permission.objects.filter(
            content_type__app_label=app_label,
            codename=codename,
        ).first()
        if perm is not None:
            desired_perms.append(perm)
    group.permissions.set(desired_perms)
    return group


def _resolve_pais_por_codigo(codigo: str | None) -> Pais | None:
    if codigo:
        pais = Pais.objects.filter(codigo__iexact=codigo, activo=True).first()
        if pais is not None:
            return pais
        logger.warning("No se encontró un país activo con código '%s' para rol Entra ID.", codigo)
    default_code = getattr(settings, "ENTRA_DEFAULT_PAIS_CODIGO", "EC").strip().upper()
    if default_code:
        return Pais.objects.filter(codigo__iexact=default_code, activo=True).first()
    return None


def _apply_entra_role_to_user(user, perfil: PerfilUsuario, roles: list[str], *, is_new_user: bool):
    """Aplica el rol funcional, grupo de permisos y país al usuario Django."""
    if not roles and not is_new_user:
        logger.info(
            "Token Entra ID sin claim 'roles' para usuario existente %s; "
            "se conservan sus permisos actuales.",
            user.get_username(),
        )
        return

    rol_funcional, pais_codigo = _parse_entra_roles(roles)
    managed_groups = list(
        Group.objects.filter(name__in=[GROUP_ADMIN_PAIS, GROUP_OPERADOR, GROUP_VISOR_GLOBAL])
    )
    if managed_groups:
        user.groups.remove(*managed_groups)

    if rol_funcional == "visor_global":
        user.is_staff = False
        user.is_superuser = False
        user.save(update_fields=["is_staff", "is_superuser"])
        visor_group = _ensure_permission_group(GROUP_VISOR_GLOBAL, VISOR_GLOBAL_PERMISSIONS)
        user.groups.add(visor_group)
        perfil.es_visor_global = True
        perfil.pais = None
        perfil.save(update_fields=["es_visor_global", "pais", "updated_at"])
        return

    if rol_funcional == "admin":
        if pais_codigo:
            user.is_staff = True
            user.is_superuser = False
            user.save(update_fields=["is_staff", "is_superuser"])
            admin_pais_group = _ensure_permission_group(GROUP_ADMIN_PAIS, ADMIN_PAIS_PERMISSIONS)
            user.groups.add(admin_pais_group)
            perfil.es_visor_global = False
            perfil.pais = _resolve_pais_por_codigo(pais_codigo)
            perfil.save(update_fields=["es_visor_global", "pais", "updated_at"])
            return

        user.is_staff = True
        user.is_superuser = True
        user.save(update_fields=["is_staff", "is_superuser"])
        perfil.es_visor_global = False
        perfil.pais = None
        perfil.save(update_fields=["es_visor_global", "pais", "updated_at"])
        return

    # Rol Operador (por defecto para usuarios JIT sin rol explícito o con rol Operador / Pais_XX)
    user.is_staff = False
    user.is_superuser = False
    user.save(update_fields=["is_staff", "is_superuser"])
    operador_group = _ensure_permission_group(GROUP_OPERADOR, OPERADOR_PERMISSIONS)
    user.groups.add(operador_group)
    perfil.es_visor_global = False
    perfil.pais = _resolve_pais_por_codigo(pais_codigo)
    perfil.save(update_fields=["es_visor_global", "pais", "updated_at"])


def _build_unique_username(email: str, oid: str) -> str:
    User = get_user_model()
    local_part = email.split("@", 1)[0] if email else (oid or "usuario")
    base = re.sub(r"[^A-Za-z0-9_.+-]", "", local_part)[:140] or "usuario"
    candidate = base
    counter = 2
    while User.objects.filter(username__iexact=candidate).exists():
        suffix = f"-{counter}"
        candidate = f"{base[: 150 - len(suffix)]}{suffix}"
        counter += 1
    return candidate


def _create_jit_user(claims: dict, oid: str, emails: list[str]):
    User = get_user_model()
    primary_email = emails[0] if emails else ""
    first_name, last_name = _extract_names(claims)
    username = _build_unique_username(primary_email, oid)

    user = User(
        username=username,
        email=primary_email,
        first_name=first_name,
        last_name=last_name,
        is_active=True,
        is_staff=False,
        is_superuser=False,
    )
    user.set_unusable_password()
    user.save()

    perfil = PerfilUsuario.objects.create(user=user, entra_oid=oid or None)
    logger.info(
        "Usuario creado automáticamente desde Microsoft Entra ID: username=%s email=%s",
        user.username,
        user.email,
    )
    return user, perfil


def _sync_basic_profile_fields(user, claims: dict, emails: list[str]):
    updated_fields = []
    primary_email = emails[0] if emails else ""
    if primary_email and user.email.lower() != primary_email:
        user.email = primary_email
        updated_fields.append("email")
    first_name, last_name = _extract_names(claims)
    if first_name and user.first_name != first_name:
        user.first_name = first_name
        updated_fields.append("first_name")
    if last_name and user.last_name != last_name:
        user.last_name = last_name
        updated_fields.append("last_name")
    if updated_fields:
        user.save(update_fields=updated_fields)


@transaction.atomic
def resolve_user_from_entra_claims(claims: dict):
    """Resuelve o crea (si JIT está activo) un usuario de Django a partir de Entra ID."""
    User = get_user_model()
    oid = str(claims.get("oid") or "").strip()
    emails = _extract_candidate_emails(claims)
    roles = _extract_entra_roles(claims)

    if not oid and not emails:
        raise EntraAuthError("La cuenta de Microsoft no incluye identificador ni correo válido.")

    user = None
    perfil = None
    is_new_user = False

    if oid:
        perfil = PerfilUsuario.objects.select_related("user").filter(entra_oid=oid).first()
        if perfil is not None:
            user = perfil.user

    if user is None:
        for email in emails:
            matches = list(User.objects.filter(email__iexact=email)[:2])
            if len(matches) > 1:
                logger.warning("Múltiples usuarios Django comparten el correo %s", email)
                raise EntraAuthError(
                    "Existen múltiples cuentas con este correo en ControlActivosTI. Contacta a TI."
                )
            if len(matches) == 1:
                user = matches[0]
                break

    if user is None:
        for email in emails:
            matches = list(User.objects.filter(username__iexact=email)[:2])
            if len(matches) == 1:
                user = matches[0]
                break

    if user is None:
        if not getattr(settings, "ENTRA_AUTO_CREATE_USERS", False):
            logger.info("Intento de acceso Entra ID sin usuario local registrado: %s", emails)
            raise EntraAuthError(
                "Tu cuenta de Microsoft no está registrada en ControlActivosTI. "
                "Solicita acceso al administrador de TI."
            )
        user, perfil = _create_jit_user(claims, oid, emails)
        is_new_user = True
    else:
        if not user.is_active:
            raise EntraAuthError(
                "Tu cuenta está inactiva en ControlActivosTI. Contacta al administrador de TI."
            )
        perfil, _ = PerfilUsuario.objects.get_or_create(user=user)
        if oid:
            if perfil.entra_oid and perfil.entra_oid != oid:
                logger.warning(
                    "Conflicto de entra_oid para usuario %s (actual=%s, recibido=%s)",
                    user.get_username(),
                    perfil.entra_oid,
                    oid,
                )
                raise EntraAuthError(
                    "Esta cuenta ya está vinculada a otro identificador de Microsoft. Contacta a TI."
                )
            if not perfil.entra_oid:
                perfil.entra_oid = oid
                perfil.save(update_fields=["entra_oid", "updated_at"])

    if is_new_user or getattr(settings, "ENTRA_SYNC_ROLES", False):
        if not is_new_user:
            _sync_basic_profile_fields(user, claims, emails)
        _apply_entra_role_to_user(user, perfil, roles, is_new_user=is_new_user)

    return user
