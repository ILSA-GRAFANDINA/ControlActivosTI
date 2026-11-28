import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("activos", "0022_alter_activo_verificado_ti"),
    ]

    operations = [
        migrations.CreateModel(
            name="EquipoAgente",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("device_id", models.CharField(db_index=True, max_length=255, unique=True)),
                ("hostname", models.CharField(blank=True, db_index=True, max_length=150)),
                ("tag", models.CharField(blank=True, db_index=True, max_length=100)),
                ("serial", models.CharField(blank=True, db_index=True, max_length=120)),
                ("uuid", models.CharField(blank=True, db_index=True, max_length=120)),
                ("marca", models.CharField(blank=True, max_length=120)),
                ("modelo", models.CharField(blank=True, max_length=120)),
                ("cpu", models.CharField(blank=True, max_length=200)),
                ("ram_mb", models.PositiveIntegerField(blank=True, null=True)),
                ("ram_texto", models.CharField(blank=True, max_length=50)),
                ("disco_texto", models.CharField(blank=True, max_length=150)),
                ("sistema_operativo", models.CharField(blank=True, max_length=150)),
                ("usuario_actual", models.CharField(blank=True, max_length=150)),
                ("ip_principal", models.CharField(blank=True, max_length=64)),
                ("mac_principal", models.CharField(blank=True, max_length=64)),
                ("version_agente", models.CharField(blank=True, max_length=60)),
                ("total_software", models.PositiveIntegerField(default=0)),
                (
                    "estado_conciliacion",
                    models.CharField(
                        choices=[
                            ("DESCUBIERTO", "Descubierto (sin vincular)"),
                            ("VINCULADO", "Vinculado a activo"),
                            ("IGNORADO", "Ignorado"),
                        ],
                        db_index=True,
                        default="DESCUBIERTO",
                        max_length=20,
                    ),
                ),
                ("payload_raw", models.JSONField(blank=True, default=dict)),
                ("primer_reporte", models.DateTimeField(auto_now_add=True)),
                ("ultimo_reporte", models.DateTimeField(auto_now=True)),
                ("total_reportes", models.PositiveIntegerField(default=1)),
                (
                    "activo",
                    models.OneToOneField(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="equipo_agente",
                        to="activos.activo",
                    ),
                ),
            ],
            options={
                "verbose_name": "Equipo reportado por agente",
                "verbose_name_plural": "Equipos reportados por agente",
                "ordering": ["-ultimo_reporte", "-id"],
            },
        ),
    ]
