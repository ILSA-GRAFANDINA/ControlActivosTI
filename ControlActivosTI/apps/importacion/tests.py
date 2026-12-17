from datetime import date
from io import BytesIO

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import load_workbook

from apps.accounts.models import PerfilUsuario
from apps.activos.models import Activo
from apps.auditoria.models import RegistroAuditoria
from apps.catalogos.models import (
    Area,
    Cargo,
    CentroCosto,
    Empresa,
    EstadoActivo,
    Pais,
    TipoActivo,
    Ubicacion,
    UbicacionFisicaActivo,
)
from apps.colaboradores.models import Colaborador
from apps.proveedores.models import Proveedor

from .services import build_template_workbook

User = get_user_model()


def _fill_template_rows(slug: str, pais: Pais, rows: list[list], filename: str = "carga.xlsx") -> SimpleUploadedFile:
    """Genera la plantilla oficial del país, llena filas a partir de la fila 2 y retorna un UploadedFile."""
    raw_bytes, _ = build_template_workbook(slug, pais)
    wb = load_workbook(BytesIO(raw_bytes))
    ws = wb.active
    for row_idx, row_values in enumerate(rows, start=2):
        for col_idx, val in enumerate(row_values, start=1):
            ws.cell(row=row_idx, column=col_idx, value=val)
    out = BytesIO()
    wb.save(out)
    return SimpleUploadedFile(
        filename,
        out.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


class ImportacionMasivaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.pais_ec, _ = Pais.objects.get_or_create(
            codigo="EC",
            defaults={
                "nombre": "Ecuador",
                "moneda_codigo": "USD",
                "moneda_simbolo": "$",
                "longitud_documento_persona": 10,
                "longitud_ruc": 13,
                "vida_util_meses": 36,
            },
        )
        cls.pais_pe, _ = Pais.objects.get_or_create(
            codigo="PE",
            defaults={
                "nombre": "Perú",
                "moneda_codigo": "PEN",
                "moneda_simbolo": "S/",
                "longitud_documento_persona": 8,
                "longitud_ruc": 11,
                "vida_util_meses": 48,
            },
        )

        # Catálogos Ecuador
        cls.empresa_ec = Empresa.objects.create(pais=cls.pais_ec, nombre="ILSA Ecuador")
        cls.area_ec = Area.objects.create(pais=cls.pais_ec, nombre="Sistemas EC")
        cls.ubicacion_ec = Ubicacion.objects.create(pais=cls.pais_ec, nombre="Matriz Guayaquil")
        cls.ub_fisica_ec = UbicacionFisicaActivo.objects.create(
            pais=cls.pais_ec, nombre="Bodega TI EC"
        )
        cls.ceco_ec = CentroCosto.objects.create(
            codigo="CECO-EC-01", nombre="TI Ecuador", empresa=cls.empresa_ec
        )
        cls.prov_ec = Proveedor.objects.create(
            pais_operacion=cls.pais_ec,
            tipo_proveedor=Proveedor.TipoProveedor.EMPRESA,
            tipo_identificacion=Proveedor.TipoIdentificacion.RUC,
            identificacion="0991234567001",
            razon_social="Tech Ecuador S.A.",
            pais="Ecuador",
        )

        # Catálogos Perú
        cls.empresa_pe = Empresa.objects.create(pais=cls.pais_pe, nombre="Cartavio Perú")
        cls.area_pe = Area.objects.create(pais=cls.pais_pe, nombre="Operaciones PE")
        cls.ubicacion_pe = Ubicacion.objects.create(pais=cls.pais_pe, nombre="Planta Lima")
        cls.ub_fisica_pe = UbicacionFisicaActivo.objects.create(
            pais=cls.pais_pe, nombre="Almacén TI PE"
        )
        cls.ceco_pe = CentroCosto.objects.create(
            codigo="CECO-PE-01", nombre="TI Perú", empresa=cls.empresa_pe
        )
        cls.prov_pe = Proveedor.objects.create(
            pais_operacion=cls.pais_pe,
            tipo_proveedor=Proveedor.TipoProveedor.EMPRESA,
            tipo_identificacion=Proveedor.TipoIdentificacion.RUC,
            identificacion="20123456789",
            razon_social="Soluciones Lima S.A.C.",
            pais="Perú",
        )

        # Catálogos globales
        cls.cargo = Cargo.objects.create(nombre="Analista TI")
        cls.tipo_laptop, _ = TipoActivo.objects.get_or_create(
            nombre="Laptop",
            defaults={
                "naturaleza": TipoActivo.Naturaleza.TANGIBLE,
            },
        )
        cls.tipo_licencia, _ = TipoActivo.objects.get_or_create(
            nombre="Licencia Software",
            defaults={
                "naturaleza": TipoActivo.Naturaleza.INTANGIBLE,
            },
        )
        cls.estado_disp, _ = EstadoActivo.objects.get_or_create(
            nombre="Disponible",
            defaults={"permite_asignacion": True},
        )

        add_activo_perm = Permission.objects.get(
            content_type__app_label="activos", codename="add_activo"
        )

        # Usuarios
        cls.user_ec = User.objects.create_user(username="admin_ec", password="pwd")
        cls.user_ec.user_permissions.add(add_activo_perm)
        PerfilUsuario.objects.create(user=cls.user_ec, pais=cls.pais_ec)

        cls.user_pe = User.objects.create_user(username="admin_pe", password="pwd")
        cls.user_pe.user_permissions.add(add_activo_perm)
        PerfilUsuario.objects.create(user=cls.user_pe, pais=cls.pais_pe)

        cls.user_sin_perm_activos = User.objects.create_user(username="solo_colab", password="pwd")
        PerfilUsuario.objects.create(user=cls.user_sin_perm_activos, pais=cls.pais_ec)

        cls.user_visor = User.objects.create_user(username="visor_global", password="pwd")
        PerfilUsuario.objects.create(
            user=cls.user_visor, pais=None, es_visor_global=True
        )

        cls.user_global = User.objects.create_superuser(
            username="admin_global", email="global@ilsa.la", password="pwd"
        )
        PerfilUsuario.objects.create(user=cls.user_global, pais=None, es_visor_global=True)

    def test_plantilla_aisla_catalogos_por_pais_y_formato_texto(self):
        self.client.force_login(self.user_pe)
        url = reverse("importacion:plantilla", kwargs={"tipo": "colaboradores"})
        # Aunque pase ?pais=<EC>, el usuario de Perú solo recibe catálogos de Perú
        resp = self.client.get(f"{url}?pais={self.pais_ec.pk}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("plantilla_colaboradores_pe.xlsx", resp["Content-Disposition"])

        wb = load_workbook(BytesIO(resp.content))
        self.assertIn("_Catalogos", wb.sheetnames)
        self.assertIn("Instrucciones", wb.sheetnames)
        ws_cat = wb["_Catalogos"]
        self.assertEqual(ws_cat.sheet_state, "hidden")

        # Verificar que empresas y áreas en _Catalogos son solo de Perú
        cat_values = [
            cell.value
            for row in ws_cat.iter_rows(min_row=2)
            for cell in row
            if cell.value is not None
        ]
        self.assertIn("Cartavio Perú", cat_values)
        self.assertIn("Operaciones PE", cat_values)
        self.assertNotIn("ILSA Ecuador", cat_values)
        self.assertNotIn("Sistemas EC", cat_values)

        # Columna C (Cédula / DNI *) debe tener formato texto '@'
        ws_main = wb["Colaboradores"]
        self.assertEqual(ws_main["C2"].number_format, "@")

    def test_colaboradores_ec_dry_run_y_confirmacion_permite_correo_compartido(self):
        self.client.force_login(self.user_ec)
        excel = _fill_template_rows(
            "colaboradores",
            self.pais_ec,
            [
                [
                    "Ana",
                    "Pérez",
                    "0912345678",
                    "compartido@ilsa.la",
                    "ILSA Ecuador",
                    "Analista TI",
                    "Sistemas EC",
                    "Matriz Guayaquil",
                    "CECO-EC-01",
                    "ACTIVO",
                    "2026-01-15",
                    "Ingreso inicial",
                ],
                [
                    "Luis",
                    "Gómez",
                    "0987654321",
                    "compartido@ilsa.la",  # Correo compartido permitido
                    "ILSA Ecuador",
                    "Analista TI",
                    "Sistemas EC",
                    "",
                    "",
                    "",
                    "2026-02-01",
                    "",
                ],
            ],
            filename="colab_ec.xlsx",
        )
        panel_url = reverse("importacion:panel", kwargs={"tipo": "colaboradores"})
        resp = self.client.post(panel_url, {"archivo": excel})
        self.assertEqual(resp.status_code, 200)
        preview = resp.context["preview"]
        self.assertTrue(preview["puede_confirmar"])
        self.assertEqual(preview["total_validas"], 2)
        self.assertEqual(preview["total_errores"], 0)
        # Dry-Run no debe crear registros aún
        self.assertEqual(Colaborador.objects.count(), 0)

        token = resp.context["confirm_token"]
        confirm_url = reverse("importacion:confirmar", kwargs={"tipo": "colaboradores"})
        resp_confirm = self.client.post(confirm_url, {"confirm_token": token})
        self.assertEqual(resp_confirm.status_code, 302)
        self.assertEqual(Colaborador.objects.count(), 2)
        self.assertTrue(Colaborador.objects.filter(cedula="0912345678", empresa=self.empresa_ec).exists())
        self.assertTrue(
            RegistroAuditoria.objects.filter(
                entidad="ImportacionMasiva",
                objeto_id="colaboradores",
                accion=RegistroAuditoria.Accion.MIGRAR,
            ).exists()
        )

    def test_colaboradores_pe_rechaza_dni_invalido_y_empresa_otro_pais(self):
        self.client.force_login(self.user_pe)
        excel = _fill_template_rows(
            "colaboradores",
            self.pais_pe,
            [
                [
                    "Carlos",
                    "Rojas",
                    "1234567890",  # 10 dígitos: inválido para Perú (espera 8)
                    "carlos@cartavio.pe",
                    "ILSA Ecuador",  # Empresa de otro país
                    "Analista TI",
                    "Operaciones PE",
                    "Planta Lima",
                    "",
                    "ACTIVO",
                    "2026-01-10",
                    "",
                ],
            ],
        )
        panel_url = reverse("importacion:panel", kwargs={"tipo": "colaboradores"})
        resp = self.client.post(panel_url, {"archivo": excel})
        self.assertEqual(resp.status_code, 200)
        preview = resp.context["preview"]
        self.assertFalse(preview["puede_confirmar"])
        self.assertEqual(preview["total_errores"], 1)
        errores = " | ".join(preview["filas_preview"][0]["errores"])
        self.assertIn("8 dígitos", errores)
        self.assertIn("ILSA Ecuador", errores)
        self.assertEqual(Colaborador.objects.count(), 0)

    def test_activos_tangibles_dry_run_y_confirmacion(self):
        self.client.force_login(self.user_ec)
        excel = _fill_template_rows(
            "activos-tangibles",
            self.pais_ec,
            [
                [
                    "ILSA Ecuador",
                    "Laptop",
                    "Dell",
                    "Latitude 5440",
                    "SN-EC-001",
                    "SAP-EC-9001",
                    "Bodega TI EC",
                    "Disponible",
                    "ARRENDADO",
                    "Tech Ecuador S.A.",
                    "Tech Ecuador S.A.",
                    "2026-01-20",
                    "1350.50",
                    "",  # default True en tangibles
                    "Core i7",
                    "16 GB",
                    "512 GB SSD",
                    "Windows 11 Pro",
                    "Equipo nuevo",
                ],
            ],
        )
        panel_url = reverse("importacion:panel", kwargs={"tipo": "activos-tangibles"})
        resp = self.client.post(panel_url, {"archivo": excel})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["preview"]["puede_confirmar"])

        confirm_url = reverse("importacion:confirmar", kwargs={"tipo": "activos-tangibles"})
        resp_confirm = self.client.post(
            confirm_url, {"confirm_token": resp.context["confirm_token"]}
        )
        self.assertEqual(resp_confirm.status_code, 302)
        activo = Activo.objects.get(serie="SN-EC-001")
        self.assertEqual(activo.empresa, self.empresa_ec)
        self.assertEqual(activo.ubicacion_fisica, self.ub_fisica_ec)
        self.assertTrue(activo.incluir_en_depreciacion)
        self.assertEqual(activo.modalidad_tenencia, Activo.ModalidadTenencia.ARRENDADO)
        self.assertEqual(activo.proveedor_propietario, self.prov_ec)
        self.assertTrue(bool(activo.codigo))

    def test_activos_tangibles_exige_ubicacion_fisica_y_proveedor_arrendado(self):
        self.client.force_login(self.user_ec)
        excel = _fill_template_rows(
            "activos-tangibles",
            self.pais_ec,
            [
                [
                    "ILSA Ecuador",
                    "Laptop",
                    "HP",
                    "ProBook 450",
                    "SN-ERR-01",
                    "",
                    "",  # Falta ubicación física
                    "Disponible",
                    "ARRENDADO",
                    "",
                    "",  # Falta proveedor propietario
                    "2026-01-20",
                    "900",
                    "Sí",
                    "",
                    "",
                    "",
                    "",
                    "",
                ],
            ],
        )
        panel_url = reverse("importacion:panel", kwargs={"tipo": "activos-tangibles"})
        resp = self.client.post(panel_url, {"archivo": excel})
        preview = resp.context["preview"]
        self.assertFalse(preview["puede_confirmar"])
        errores = " | ".join(preview["filas_preview"][0]["errores"])
        self.assertIn("Ubicación física es obligatoria", errores)
        self.assertIn("Proveedor propietario es obligatorio", errores)

    def test_activos_intangibles_default_sin_depreciacion_y_valida_vencimiento(self):
        self.client.force_login(self.user_pe)
        panel_url = reverse("importacion:panel", kwargs={"tipo": "activos-intangibles"})

        # Caso 1: fecha vencimiento menor a fecha compra -> error
        excel_bad = _fill_template_rows(
            "activos-intangibles",
            self.pais_pe,
            [
                [
                    "Cartavio Perú",
                    "Licencia Software",
                    "Microsoft",
                    "M365 E3",
                    "LIC-BAD",
                    "Disponible",
                    "Soluciones Lima S.A.C.",
                    "2026-06-01",
                    "2026-05-01",
                    "320.00",
                    "",
                    "",
                ]
            ],
        )
        resp_bad = self.client.post(panel_url, {"archivo": excel_bad})
        self.assertFalse(resp_bad.context["preview"]["puede_confirmar"])

        # Caso 2: válido -> incluir_en_depreciacion queda False por defecto
        excel_ok = _fill_template_rows(
            "activos-intangibles",
            self.pais_pe,
            [
                [
                    "Cartavio Perú",
                    "Licencia Software",
                    "Microsoft",
                    "M365 E3",
                    "LIC-PE-001",
                    "Disponible",
                    "Soluciones Lima S.A.C.",
                    "2026-01-01",
                    "2027-01-01",
                    "320.00",
                    "",  # default False en intangibles
                    "Anual",
                ]
            ],
        )
        resp_ok = self.client.post(panel_url, {"archivo": excel_ok})
        self.assertTrue(resp_ok.context["preview"]["puede_confirmar"])
        confirm_url = reverse("importacion:confirmar", kwargs={"tipo": "activos-intangibles"})
        self.client.post(confirm_url, {"confirm_token": resp_ok.context["confirm_token"]})

        lic = Activo.objects.get(serie="LIC-PE-001")
        self.assertEqual(lic.naturaleza, Activo.Naturaleza.INTANGIBLE)
        self.assertIsNone(lic.ubicacion_fisica)
        self.assertFalse(lic.incluir_en_depreciacion)
        self.assertEqual(lic.fecha_vencimiento, date(2027, 1, 1))

    def test_visor_global_bloqueado_y_permiso_activos_respetado(self):
        self.client.force_login(self.user_visor)
        for url in (
            reverse("importacion:inicio"),
            reverse("importacion:panel", kwargs={"tipo": "colaboradores"}),
            reverse("importacion:plantilla", kwargs={"tipo": "colaboradores"}),
        ):
            self.assertEqual(self.client.get(url).status_code, 403)

        self.client.force_login(self.user_sin_perm_activos)
        self.assertEqual(
            self.client.get(
                reverse("importacion:panel", kwargs={"tipo": "colaboradores"})
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("importacion:panel", kwargs={"tipo": "activos-tangibles"})
            ).status_code,
            403,
        )

    def test_admin_global_puede_elegir_pais_destino(self):
        self.client.force_login(self.user_global)
        panel_url = reverse("importacion:panel", kwargs={"tipo": "colaboradores"})
        excel_pe = _fill_template_rows(
            "colaboradores",
            self.pais_pe,
            [
                [
                    "Lucía",
                    "Torres",
                    "87654321",
                    "lucia@cartavio.pe",
                    "Cartavio Perú",
                    "Analista TI",
                    "Operaciones PE",
                    "Planta Lima",
                    "CECO-PE-01",
                    "ACTIVO",
                    "2026-03-01",
                    "",
                ]
            ],
        )
        resp = self.client.post(
            f"{panel_url}?pais={self.pais_pe.pk}",
            {"pais_id": str(self.pais_pe.pk), "archivo": excel_pe},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["preview"]["puede_confirmar"])
        self.assertEqual(resp.context["pais_destino"], self.pais_pe)

        confirm_url = reverse("importacion:confirmar", kwargs={"tipo": "colaboradores"})
        self.client.post(
            confirm_url,
            {"pais_id": str(self.pais_pe.pk), "confirm_token": resp.context["confirm_token"]},
        )
        self.assertTrue(
            Colaborador.objects.filter(cedula="87654321", empresa=self.empresa_pe).exists()
        )

    def test_rollback_atomico_si_hay_conflicto_entre_dry_run_y_confirmacion(self):
        self.client.force_login(self.user_ec)
        excel = _fill_template_rows(
            "colaboradores",
            self.pais_ec,
            [
                [
                    "Uno",
                    "Primero",
                    "0911111111",
                    "uno@ilsa.la",
                    "ILSA Ecuador",
                    "Analista TI",
                    "Sistemas EC",
                    "",
                    "",
                    "ACTIVO",
                    "2026-01-01",
                    "",
                ],
                [
                    "Dos",
                    "Segundo",
                    "0922222222",
                    "dos@ilsa.la",
                    "ILSA Ecuador",
                    "Analista TI",
                    "Sistemas EC",
                    "",
                    "",
                    "ACTIVO",
                    "2026-01-01",
                    "",
                ],
            ],
        )
        panel_url = reverse("importacion:panel", kwargs={"tipo": "colaboradores"})
        resp = self.client.post(panel_url, {"archivo": excel})
        self.assertTrue(resp.context["preview"]["puede_confirmar"])

        # Simular creación concurrente de la segunda cédula antes de confirmar
        Colaborador.objects.create(
            nombres="Previo",
            apellidos="Existente",
            cedula="0922222222",
            correo_corporativo="previo@ilsa.la",
            empresa=self.empresa_ec,
            cargo=self.cargo,
            area=self.area_ec,
            fecha_ingreso=date(2025, 1, 1),
        )

        confirm_url = reverse("importacion:confirmar", kwargs={"tipo": "colaboradores"})
        resp_confirm = self.client.post(
            confirm_url, {"confirm_token": resp.context["confirm_token"]}
        )
        self.assertEqual(resp_confirm.status_code, 302)
        # La fila 1 tampoco debe haberse guardado por la transacción atómica
        self.assertFalse(Colaborador.objects.filter(cedula="0911111111").exists())
        self.assertEqual(Colaborador.objects.count(), 1)
