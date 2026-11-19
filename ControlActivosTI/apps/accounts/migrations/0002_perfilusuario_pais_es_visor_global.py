import django.db.models.deletion
from django.db import migrations, models


def asignar_ecuador_a_perfiles_existentes(apps, schema_editor):
    Pais = apps.get_model("catalogos", "Pais")
    PerfilUsuario = apps.get_model("accounts", "PerfilUsuario")
    ecuador = Pais.objects.filter(codigo="EC").first()
    if ecuador is not None:
        PerfilUsuario.objects.filter(pais__isnull=True, es_visor_global=False).update(
            pais=ecuador
        )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0001_initial"),
        ("catalogos", "0012_poblar_paises_y_asignar_ecuador"),
    ]

    operations = [
        migrations.AddField(
            model_name="perfilusuario",
            name="es_visor_global",
            field=models.BooleanField(
                default=False,
                help_text="Permite visualizar en modo solo lectura la información de todos los países.",
            ),
        ),
        migrations.AddField(
            model_name="perfilusuario",
            name="pais",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="usuarios",
                to="catalogos.pais",
            ),
        ),
        migrations.RunPython(
            asignar_ecuador_a_perfiles_existentes,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
