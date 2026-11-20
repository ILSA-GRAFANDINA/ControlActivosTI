import re
import unicodedata

from django.core.exceptions import ValidationError
from django.db import models


def normalizar_identificacion(valor):
    """Conserva solo letras y numeros para comparar identificaciones de forma estable."""
    return re.sub(r"[^A-Za-z0-9]", "", valor or "").upper()


def es_ecuador(pais):
    valor = unicodedata.normalize("NFKD", pais or "")
    valor = "".join(c for c in valor if not unicodedata.combining(c))
    return valor.strip().casefold() in {"ecuador", "ec", "ecu"}


class Proveedor(models.Model):
    class TipoProveedor(models.TextChoices):
        PERSONA = "persona", "Persona"
        EMPRESA = "empresa", "Empresa"

    class TipoIdentificacion(models.TextChoices):
        CEDULA = "cedula", "Cedula"
        RUC = "ruc", "RUC"
        EXTRANJERA = "extranjera", "Identificacion extranjera"

    pais_operacion = models.ForeignKey(
        "catalogos.Pais",
        on_delete=models.PROTECT,
        related_name="proveedores",
        null=True,
        blank=True,
    )
    tipo_proveedor = models.CharField(max_length=10, choices=TipoProveedor.choices)
    tipo_identificacion = models.CharField(max_length=12, choices=TipoIdentificacion.choices)
    identificacion = models.CharField(max_length=40, db_index=True)
    razon_social = models.CharField(max_length=180)
    nombre_comercial = models.CharField(max_length=180, blank=True)
    nombre_contacto = models.CharField(max_length=180, blank=True)
    correo_electronico = models.EmailField(blank=True)
    telefono = models.CharField(max_length=40, blank=True)
    direccion = models.CharField(max_length=250, blank=True)
    ciudad = models.CharField(max_length=120, blank=True)
    pais = models.CharField(max_length=100, default="Ecuador")
    activo = models.BooleanField(default=True, db_index=True)
    observaciones = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["razon_social", "identificacion"]
        verbose_name = "Proveedor"
        verbose_name_plural = "Proveedores"
        permissions = [
            ("change_proveedor_status", "Puede activar o desactivar proveedores"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["pais_operacion", "identificacion"],
                name="unique_proveedor_identificacion_por_pais",
            )
        ]

    @property
    def nombre_visible(self):
        return self.nombre_comercial.strip() or self.razon_social

    @property
    def iniciales(self):
        palabras = self.nombre_visible.split()
        if len(palabras) >= 2:
            return f"{palabras[0][0]}{palabras[1][0]}".upper()
        return self.nombre_visible[:2].upper()

    def __str__(self):
        return self.nombre_visible

    def clean(self):
        super().clean()
        self.identificacion = normalizar_identificacion(self.identificacion)
        self.razon_social = (self.razon_social or "").strip()
        self.nombre_comercial = (self.nombre_comercial or "").strip()
        self.pais = (self.pais or "").strip()

        errores = {}
        if not self.identificacion:
            errores["identificacion"] = "La identificacion es obligatoria."
        else:
            duplicado = type(self).objects.filter(
                pais_operacion=self.pais_operacion,
                identificacion=self.identificacion,
            )
            if self.pk:
                duplicado = duplicado.exclude(pk=self.pk)
            if duplicado.exists():
                errores["identificacion"] = "Ya existe un proveedor con esa identificacion."
        if not self.razon_social:
            errores["razon_social"] = "La razon social es obligatoria."

        if self.pais_operacion_id:
            longitud_ruc = self.pais_operacion.longitud_ruc
            longitud_doc = self.pais_operacion.longitud_documento_persona
            nombre_pais = self.pais_operacion.nombre
        elif es_ecuador(self.pais):
            longitud_ruc = 13
            longitud_doc = 10
            nombre_pais = "ecuatoriana"
        else:
            longitud_ruc = None
            longitud_doc = None
            nombre_pais = None

        if longitud_ruc and self.tipo_identificacion == self.TipoIdentificacion.RUC:
            if not re.fullmatch(rf"\d{{{longitud_ruc}}}", self.identificacion):
                errores["identificacion"] = (
                    f"El RUC ({nombre_pais}) debe contener exactamente {longitud_ruc} digitos."
                )
        elif longitud_doc and self.tipo_identificacion == self.TipoIdentificacion.CEDULA:
            if not re.fullmatch(rf"\d{{{longitud_doc}}}", self.identificacion):
                errores["identificacion"] = (
                    f"El documento ({nombre_pais}) debe contener exactamente {longitud_doc} digitos."
                )

        if errores:
            raise ValidationError(errores)

    def save(self, *args, **kwargs):
        self.identificacion = normalizar_identificacion(self.identificacion)
        self.full_clean()
        return super().save(*args, **kwargs)
