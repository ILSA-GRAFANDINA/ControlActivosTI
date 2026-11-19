from django.db import migrations


def poblar_paises_y_asignar_ecuador(apps, schema_editor):
    Pais = apps.get_model("catalogos", "Pais")
    Area = apps.get_model("catalogos", "Area")
    Empresa = apps.get_model("catalogos", "Empresa")
    Ubicacion = apps.get_model("catalogos", "Ubicacion")
    UbicacionFisicaActivo = apps.get_model("catalogos", "UbicacionFisicaActivo")

    ecuador, _ = Pais.objects.get_or_create(
        codigo="EC",
        defaults={
            "nombre": "Ecuador",
            "moneda_codigo": "USD",
            "moneda_simbolo": "$",
            "longitud_documento_persona": 10,
            "longitud_ruc": 13,
            "vida_util_meses": 36,
            "activo": True,
        },
    )
    Pais.objects.get_or_create(
        codigo="PE",
        defaults={
            "nombre": "Perú",
            "moneda_codigo": "PEN",
            "moneda_simbolo": "S/",
            "longitud_documento_persona": 8,
            "longitud_ruc": 11,
            "vida_util_meses": 48,
            "activo": True,
        },
    )

    Area.objects.filter(pais__isnull=True).update(pais=ecuador)
    Empresa.objects.filter(pais__isnull=True).update(pais=ecuador)
    Ubicacion.objects.filter(pais__isnull=True).update(pais=ecuador)
    UbicacionFisicaActivo.objects.filter(pais__isnull=True).update(pais=ecuador)


class Migration(migrations.Migration):

    dependencies = [
        ("catalogos", "0011_pais_y_alcance_catalogos"),
    ]

    operations = [
        migrations.RunPython(
            poblar_paises_y_asignar_ecuador,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
