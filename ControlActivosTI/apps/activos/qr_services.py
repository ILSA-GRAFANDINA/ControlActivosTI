"""Generación de códigos QR y URLs de acceso rápido para activos TI."""

from io import BytesIO

import qrcode
import qrcode.constants
import qrcode.image.svg
from django.conf import settings
from django.urls import reverse


def build_activo_qr_url(activo, request=None) -> str:
    """Construye la URL absoluta de detalle del activo para codificar en el QR.

    Si SITE_BASE_URL está configurado (recomendado en producción con dominio HTTPS),
    se usa siempre esa base para que las etiquetas físicas no dependan de la IP o host local.
    """
    path = reverse("activos:detalle", args=[activo.pk])
    base_url = getattr(settings, "SITE_BASE_URL", "").strip().rstrip("/")
    if base_url:
        return f"{base_url}{path}"
    if request is not None:
        return request.build_absolute_uri(path)
    return path


def generar_qr_svg(data: str) -> bytes:
    """Genera un QR vectorial SVG limpio y escalable para pantalla e impresión."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buffer = BytesIO()
    img.save(buffer)
    return buffer.getvalue()


def generar_qr_png(data: str, box_size: int = 10) -> bytes:
    """Genera un QR en formato PNG de alta resolución listo para descargar o imprimir."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="white")
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


def nombre_archivo_qr(activo, formato: str = "png") -> str:
    codigo_limpio = "".join(
        c for c in (activo.codigo or f"activo-{activo.pk}") if c.isalnum() or c in {"-", "_"}
    )
    ext = "svg" if formato == "svg" else "png"
    return f"QR_{codigo_limpio}.{ext}"
