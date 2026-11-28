from django.db import models


class EquipoAgente(models.Model):
    class EstadoConciliacion(models.TextChoices):
        DESCUBIERTO = "DESCUBIERTO", "Descubierto (sin vincular)"
        VINCULADO = "VINCULADO", "Vinculado a activo"
        IGNORADO = "IGNORADO", "Ignorado"

    device_id = models.CharField(max_length=255, unique=True, db_index=True)
    hostname = models.CharField(max_length=150, blank=True, db_index=True)
    tag = models.CharField(max_length=100, blank=True, db_index=True)
    serial = models.CharField(max_length=120, blank=True, db_index=True)
    uuid = models.CharField(max_length=120, blank=True, db_index=True)
    marca = models.CharField(max_length=120, blank=True)
    modelo = models.CharField(max_length=120, blank=True)
    cpu = models.CharField(max_length=200, blank=True)
    ram_mb = models.PositiveIntegerField(null=True, blank=True)
    ram_texto = models.CharField(max_length=50, blank=True)
    disco_texto = models.CharField(max_length=150, blank=True)
    sistema_operativo = models.CharField(max_length=150, blank=True)
    usuario_actual = models.CharField(max_length=150, blank=True)
    ip_principal = models.CharField(max_length=64, blank=True)
    mac_principal = models.CharField(max_length=64, blank=True)
    version_agente = models.CharField(max_length=60, blank=True)
    total_software = models.PositiveIntegerField(default=0)
    activo = models.OneToOneField(
        "activos.Activo",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="equipo_agente",
    )
    estado_conciliacion = models.CharField(
        max_length=20,
        choices=EstadoConciliacion.choices,
        default=EstadoConciliacion.DESCUBIERTO,
        db_index=True,
    )
    payload_raw = models.JSONField(default=dict, blank=True)
    primer_reporte = models.DateTimeField(auto_now_add=True)
    ultimo_reporte = models.DateTimeField(auto_now=True)
    total_reportes = models.PositiveIntegerField(default=1)

    class Meta:
        verbose_name = "Equipo reportado por agente"
        verbose_name_plural = "Equipos reportados por agente"
        ordering = ["-ultimo_reporte", "-id"]

    def __str__(self):
        etiqueta = self.hostname or self.device_id
        return f"{etiqueta} ({self.serial or 'S/N'})"
