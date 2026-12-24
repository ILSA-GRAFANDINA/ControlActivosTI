from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


def ruta_acta_entrega(instance, filename):
    codigo = instance.asignacion.codigo_asignacion if instance.asignacion_id else "sin-asignacion"
    tipo = (instance.tipo or "ENTREGA").lower()
    if instance.devolucion_id:
        return f"actas/{codigo}/{tipo}/{instance.devolucion.codigo_devolucion}/{filename}"
    return f"actas/{codigo}/{tipo}/{filename}"


class ActaEntrega(models.Model):
    class TipoActa(models.TextChoices):
        ENTREGA = "ENTREGA", "Entrega"
        RECEPCION = "RECEPCION", "Recepcion"

    asignacion = models.ForeignKey(
        "asignaciones.Asignacion",
        on_delete=models.CASCADE,
        related_name="actas",
    )
    devolucion = models.ForeignKey(
        "asignaciones.Devolucion",
        on_delete=models.CASCADE,
        related_name="actas",
        null=True,
        blank=True,
    )
    tipo = models.CharField(
        max_length=10,
        choices=TipoActa.choices,
        default=TipoActa.ENTREGA,
        db_index=True,
    )
    archivo = models.FileField(upload_to=ruta_acta_entrega, blank=True, null=True)
    nombre_archivo = models.CharField(max_length=255, blank=True)
    version_plantilla = models.CharField(max_length=20, default="2.0")
    instantanea_datos = models.JSONField(default=dict, blank=True)
    checksum_sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    emitida = models.BooleanField(default=False, db_index=True)
    usuario_generador = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="actas_generadas",
    )
    fecha_generacion = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Acta de entrega"
        verbose_name_plural = "Actas de entrega"
        ordering = ["-fecha_generacion", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["asignacion", "tipo"],
                condition=models.Q(tipo="ENTREGA", devolucion__isnull=True),
                name="unique_acta_entrega_por_asignacion",
            ),
            models.UniqueConstraint(
                fields=["devolucion", "tipo"],
                condition=models.Q(tipo="RECEPCION", devolucion__isnull=False),
                name="unique_acta_recepcion_por_devolucion",
            ),
        ]

    def __str__(self):
        if self.devolucion_id:
            codigo = self.devolucion.codigo_devolucion
        else:
            codigo = self.asignacion.codigo_asignacion if self.asignacion_id else "SIN-CODIGO"
        return f"Acta {self.get_tipo_display()} - {codigo}"


class ConfiguracionActas(models.Model):
    """Configuración global del motor de actas/convenios (editable solo por Admin Global)."""

    usar_convenio_entrega_pdf = models.BooleanField(
        "Usar Convenio PDF (.docx → .pdf) por defecto",
        default=False,
        help_text=(
            "Si está activo, las actas de entrega usan la plantilla Word (.docx) "
            "convertida automáticamente a PDF. Si está desactivado, usa el formato Excel clásico."
        ),
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="configuraciones_actas_actualizadas",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Configuración de actas"
        verbose_name_plural = "Configuración de actas"

    @classmethod
    def obtener(cls):
        obj = cls.objects.order_by("pk").first()
        if obj is None:
            obj = cls.objects.create(usar_convenio_entrega_pdf=False)
        return obj

    def __str__(self):
        modo = "Convenio PDF (.docx)" if self.usar_convenio_entrega_pdf else "Excel clásico"
        return f"Configuración global de actas ({modo})"


def ruta_plantilla_convenio(instance, filename):
    tipo = (instance.tipo or ActaEntrega.TipoActa.ENTREGA).lower()
    if instance.empresa_id:
        scope = f"empresa-{instance.empresa_id}"
    elif instance.pais_id:
        scope = f"pais-{instance.pais_id}"
    else:
        scope = "global"
    return f"plantillas_actas/{tipo}/{scope}/{filename}"


class PlantillaConvenio(models.Model):
    """Plantilla Word (.docx) reutilizable por empresa, país o de forma global."""

    nombre = models.CharField(max_length=150)
    tipo = models.CharField(
        max_length=10,
        choices=ActaEntrega.TipoActa.choices,
        default=ActaEntrega.TipoActa.ENTREGA,
        db_index=True,
    )
    pais = models.ForeignKey(
        "catalogos.Pais",
        on_delete=models.PROTECT,
        related_name="plantillas_convenio",
        null=True,
        blank=True,
        help_text="Opcional. Aplica a todas las empresas del país que no tengan plantilla propia.",
    )
    empresa = models.ForeignKey(
        "catalogos.Empresa",
        on_delete=models.PROTECT,
        related_name="plantillas_convenio",
        null=True,
        blank=True,
        help_text="Opcional. Tiene prioridad sobre la plantilla del país y la global.",
    )
    archivo = models.FileField(
        upload_to=ruta_plantilla_convenio,
        help_text="Archivo Word (.docx) con marcadores {{ variable }}.",
    )
    version = models.CharField(max_length=20, default="1.0")
    activa = models.BooleanField(default=True, db_index=True)
    notas = models.TextField(blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="plantillas_convenio_subidas",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Plantilla de convenio (.docx)"
        verbose_name_plural = "Plantillas de convenio (.docx)"
        ordering = ["-activa", "-updated_at", "-id"]

    def clean(self):
        super().clean()
        if self.empresa_id and self.pais_id and self.empresa.pais_id != self.pais_id:
            raise ValidationError(
                {"empresa": "La empresa seleccionada no pertenece al país indicado."}
            )
        if self.empresa_id and not self.pais_id and self.empresa.pais_id:
            self.pais_id = self.empresa.pais_id
        if self.archivo:
            nombre_archivo = (getattr(self.archivo, "name", "") or "").lower()
            if not nombre_archivo.endswith(".docx"):
                raise ValidationError(
                    {"archivo": "La plantilla debe ser un archivo Microsoft Word (.docx)."}
                )
            size = getattr(self.archivo, "size", 0) or 0
            if size > 10 * 1024 * 1024:
                raise ValidationError({"archivo": "La plantilla .docx no puede superar los 10 MB."})

    @property
    def alcance_label(self):
        if self.empresa_id:
            return f"Empresa: {self.empresa.nombre}"
        if self.pais_id:
            return f"País: {self.pais.nombre}"
        return "Global (todos los países)"

    def __str__(self):
        return f"{self.nombre} v{self.version} ({self.alcance_label})"
