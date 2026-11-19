import django.db.models.deletion
from django.db import migrations, models


def asignar_ecuador_a_proveedores_existentes(apps, schema_editor):
    Pais = apps.get_model("catalogos", "Pais")
    Proveedor = apps.get_model("proveedores", "Proveedor")
    ecuador = Pais.objects.filter(codigo="EC").first()
    if ecuador is not None:
        Proveedor.objects.filter(pais_operacion__isnull=True).update(pais_operacion=ecuador)


class Migration(migrations.Migration):

    dependencies = [
        ("proveedores", "0001_initial"),
        ("catalogos", "0012_poblar_paises_y_asignar_ecuador"),
    ]

    operations = [
        migrations.AddField(
            model_name="proveedor",
            name="pais_operacion",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="proveedores",
                to="catalogos.pais",
            ),
        ),
        migrations.AlterField(
            model_name="proveedor",
            name="identificacion",
            field=models.CharField(db_index=True, max_length=40),
        ),
        migrations.AddConstraint(
            model_name="proveedor",
            constraint=models.UniqueConstraint(
                fields=("pais_operacion", "identificacion"),
                name="unique_proveedor_identificacion_por_pais",
            ),
        ),
        migrations.RunPython(
            asignar_ecuador_a_proveedores_existentes,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
