import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


def crear_configuraciones_por_pais(apps, schema_editor):
    Pais = apps.get_model("catalogos", "Pais")
    ConfiguracionAlertasDepreciacion = apps.get_model(
        "depreciacion", "ConfiguracionAlertasDepreciacion"
    )
    base = ConfiguracionAlertasDepreciacion.objects.filter(pk=1).first()
    alerta_previa = base.alerta_previa_meses if base else 3
    frecuencia = base.frecuencia_recordatorio_meses if base else 6
    mostrar_residual = base.mostrar_valor_residual if base else False

    for pais in Pais.objects.all():
        ConfiguracionAlertasDepreciacion.objects.get_or_create(
            pais=pais,
            defaults={
                "vida_util_meses": pais.vida_util_meses,
                "alerta_previa_meses": alerta_previa,
                "frecuencia_recordatorio_meses": frecuencia,
                "mostrar_valor_residual": mostrar_residual,
            },
        )


class Migration(migrations.Migration):

    dependencies = [
        ("depreciacion", "0003_alter_configuracionalertasdepreciacion_options_and_more"),
        ("catalogos", "0012_poblar_paises_y_asignar_ecuador"),
    ]

    operations = [
        migrations.AddField(
            model_name="configuracionalertasdepreciacion",
            name="pais",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="configuracion_depreciacion",
                to="catalogos.pais",
            ),
        ),
        migrations.AddField(
            model_name="configuracionalertasdepreciacion",
            name="vida_util_meses",
            field=models.PositiveIntegerField(
                default=36,
                help_text="Meses de vida útil para el cálculo de depreciación.",
                validators=[django.core.validators.MinValueValidator(1)],
            ),
        ),
        migrations.AlterField(
            model_name="configuracionalertasdepreciacion",
            name="alerta_previa_meses",
            field=models.PositiveIntegerField(
                default=3,
                help_text="Meses calendario antes de cumplir la vida útil.",
            ),
        ),
        migrations.RunPython(
            crear_configuraciones_por_pais,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
