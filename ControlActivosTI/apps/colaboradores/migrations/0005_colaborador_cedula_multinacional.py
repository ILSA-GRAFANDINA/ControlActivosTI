from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("colaboradores", "0004_alter_colaborador_centro_costo"),
    ]

    operations = [
        migrations.AlterField(
            model_name="colaborador",
            name="cedula",
            field=models.CharField(db_index=True, max_length=20, unique=True),
        ),
    ]
