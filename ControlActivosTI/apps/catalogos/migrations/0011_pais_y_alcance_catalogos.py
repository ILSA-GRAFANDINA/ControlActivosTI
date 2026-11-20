import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("catalogos", "0010_ubicacionfisicaactivo"),
        ("activos", "0018_activo_ubicacion_fisica"),
    ]

    operations = [
        migrations.CreateModel(
            name="Pais",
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
                ("codigo", models.CharField(max_length=10, unique=True)),
                ("nombre", models.CharField(max_length=100, unique=True)),
                ("moneda_codigo", models.CharField(default="USD", max_length=10)),
                ("moneda_simbolo", models.CharField(default="$", max_length=10)),
                ("longitud_documento_persona", models.PositiveSmallIntegerField(default=10)),
                ("longitud_ruc", models.PositiveSmallIntegerField(default=13)),
                ("vida_util_meses", models.PositiveIntegerField(default=36)),
                ("activo", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "País",
                "verbose_name_plural": "Países",
                "ordering": ["nombre"],
            },
        ),
        migrations.AlterField(
            model_name="area",
            name="nombre",
            field=models.CharField(max_length=100),
        ),
        migrations.AlterField(
            model_name="empresa",
            name="nombre",
            field=models.CharField(max_length=100),
        ),
        migrations.AlterField(
            model_name="ubicacion",
            name="nombre",
            field=models.CharField(max_length=100),
        ),
        migrations.AlterField(
            model_name="ubicacionfisicaactivo",
            name="nombre",
            field=models.CharField(max_length=100),
        ),
        migrations.AddField(
            model_name="area",
            name="pais",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="areas",
                to="catalogos.pais",
            ),
        ),
        migrations.AddField(
            model_name="empresa",
            name="pais",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="empresas",
                to="catalogos.pais",
            ),
        ),
        migrations.AddField(
            model_name="ubicacion",
            name="pais",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="ubicaciones",
                to="catalogos.pais",
            ),
        ),
        migrations.AddField(
            model_name="ubicacionfisicaactivo",
            name="pais",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="ubicaciones_fisicas",
                to="catalogos.pais",
            ),
        ),
        migrations.AddConstraint(
            model_name="area",
            constraint=models.UniqueConstraint(
                fields=("pais", "nombre"),
                name="unique_area_por_pais",
            ),
        ),
        migrations.AddConstraint(
            model_name="empresa",
            constraint=models.UniqueConstraint(
                fields=("pais", "nombre"),
                name="unique_empresa_por_pais",
            ),
        ),
        migrations.AddConstraint(
            model_name="ubicacion",
            constraint=models.UniqueConstraint(
                fields=("pais", "nombre"),
                name="unique_ubicacion_por_pais",
            ),
        ),
        migrations.AddConstraint(
            model_name="ubicacionfisicaactivo",
            constraint=models.UniqueConstraint(
                fields=("pais", "nombre"),
                name="unique_ubicacion_fisica_por_pais",
            ),
        ),
    ]
