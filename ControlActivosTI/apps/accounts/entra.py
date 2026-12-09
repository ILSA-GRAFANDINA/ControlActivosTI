"""Integración de inicio de sesión con Microsoft Entra ID (OIDC / MSAL)."""

import logging

import msal
from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .models import PerfilUsuario

logger = logging.getLogger("controlactivos")

ENTRA_SCOPES = ["User.Read"]
SESSION_FLOW_KEY = "entra_auth_flow"
SESSION_NEXT_KEY = "entra_next_url"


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


def resolve_user_from_entra_claims(claims: dict):
    """Resuelve un usuario pre-autorizado de Django a partir de los claims de Entra ID."""
    User = get_user_model()
    oid = str(claims.get("oid") or "").strip()
    emails = _extract_candidate_emails(claims)

    if not oid and not emails:
        raise EntraAuthError("La cuenta de Microsoft no incluye identificador ni correo válido.")

    if oid:
        perfil = PerfilUsuario.objects.select_related("user").filter(entra_oid=oid).first()
        if perfil is not None:
            user = perfil.user
            if not user.is_active:
                raise EntraAuthError(
                    "Tu cuenta está inactiva en ControlActivosTI. Contacta al administrador de TI."
                )
            return user

    user = None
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
        logger.info("Intento de acceso Entra ID sin usuario local registrado: %s", emails)
        raise EntraAuthError(
            "Tu cuenta de Microsoft no está registrada en ControlActivosTI. "
            "Solicita acceso al administrador de TI."
        )

    if not user.is_active:
        raise EntraAuthError(
            "Tu cuenta está inactiva en ControlActivosTI. Contacta al administrador de TI."
        )

    if oid:
        perfil, _ = PerfilUsuario.objects.get_or_create(user=user)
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

    return user
