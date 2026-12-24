import shutil
import tempfile
import uuid
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse
from docx import Document
from PIL import Image as PILImage

from apps.accounts.models import PerfilUsuario
from apps.actas.docx_services import (
    generar_plantilla_base_docx,
    inspeccionar_plantilla_docx,
    renderizar_convenio_docx,
    resolver_modo_acta_entrega,
    resolver_plantilla_convenio,
)
from apps.actas.models import ActaEntrega, ConfiguracionActas, PlantillaConvenio
from apps.actas.services import TIPO_ENTREGA, generar_o_actualizar_acta
from apps.activos.models import Activo
from apps.asignaciones.models import Asignacion, AsignacionDetalle
from apps.catalogos.models import (
    Area,
    Cargo,
    CentroCosto,
    Empresa,
    EstadoActivo,
    ModoActaEntrega,
    Pais,
    TipoActivo,
    Ubicacion,
    UbicacionFisicaActivo,
)
from apps.colaboradores.models import Colaborador

User = get_user_model()
FAKE_PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


def _make_png_bytes() -> bytes:
    buf = BytesIO()
    img = PILImage.new("RGB", (160, 60), color=(14, 116, 144))
    img.save(buf, format="PNG")
    return buf.getvalue()


class ConvenioEntregaPdfTests(TestCase):
    def setUp(self):
        self.media_root = Path(tempfile.mkdtemp(prefix=f"convenio-{uuid.uuid4().hex}-"))
        self.override = override_settings(MEDIA_ROOT=self.media_root)
        self.override.enable()

        self.pais_ec, _ = Pais.objects.get_or_create(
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
        self.pais_pe, _ = Pais.objects.get_or_create(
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

        self.empresa_ec = Empresa.objects.create(
            pais=self.pais_ec,
            nombre="ILSA",
            razon_social="Industrias Lácteas S.A.",
            ruc="0990012345001",
            direccion="Av. Principal Km 5.5",
            ciudad="Guayaquil",
            telefono="+593 4 200-0000",
            representante_legal="Ing. María Gómez",
            cargo_representante="Gerente General",
            documento_representante="0912345678",
            logo=SimpleUploadedFile("logo_ilsa.png", _make_png_bytes(), content_type="image/png"),
        )
        self.empresa_pe = Empresa.objects.create(
            pais=self.pais_pe,
            nombre="Cartavio Perú",
            razon_social="Cartavio Rum Company S.A.C.",
            ruc="20123456789",
            direccion="Av. Industrial 450",
            ciudad="Lima",
            representante_legal="Lic. Carlos Ruiz",
            cargo_representante="Director de Operaciones",
        )

        self.area_pe = Area.objects.create(pais=self.pais_pe, nombre="TI Perú")
        self.cargo = Cargo.objects.create(nombre="Analista TI")
        self.ub_pe = Ubicacion.objects.create(pais=self.pais_pe, nombre="Sede Lima")
        self.ub_fisica_pe = UbicacionFisicaActivo.objects.create(
            pais=self.pais_pe, nombre="Bodega TI Lima"
        )
        self.ceco_pe = CentroCosto.objects.create(
            codigo="CECO-PE-10", nombre="TI Lima", empresa=self.empresa_pe
        )
        self.tipo_laptop, _ = TipoActivo.objects.get_or_create(
            nombre="Laptop", defaults={"naturaleza": TipoActivo.Naturaleza.TANGIBLE}
        )
        self.estado_disp, _ = EstadoActivo.objects.get_or_create(
            nombre="Disponible", defaults={"permite_asignacion": True}
        )
        EstadoActivo.objects.get_or_create(
            nombre="Asignado", defaults={"permite_asignacion": False}
        )

        self.admin_global = User.objects.create_superuser(
            username="admin_global", email="global@ilsa.la", password="pwd"
        )
        PerfilUsuario.objects.create(user=self.admin_global, pais=None, es_visor_global=True)

        self.admin_pe = User.objects.create_user(
            username="admin_pe", password="pwd", is_staff=True
        )
        PerfilUsuario.objects.create(user=self.admin_pe, pais=self.pais_pe)
        for app_label, codename in (
            ("actas", "view_actaentrega"),
            ("asignaciones", "view_asignacion"),
        ):
            perm = Permission.objects.get(content_type__app_label=app_label, codename=codename)
            self.admin_pe.user_permissions.add(perm)

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def _crear_asignacion_pe(self):
        colaborador = Colaborador.objects.create(
            nombres="Lucía",
            apellidos="Mendoza",
            cedula="45678912",
            correo_corporativo="lucia@cartavio.pe",
            empresa=self.empresa_pe,
            cargo=self.cargo,
            area=self.area_pe,
            ubicacion=self.ub_pe,
            centro_costo=self.ceco_pe,
            fecha_ingreso=date(2026, 1, 10),
        )
        a1 = Activo.objects.create(
            naturaleza=Activo.Naturaleza.TANGIBLE,
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa_pe,
            ubicacion_fisica=self.ub_fisica_pe,
            marca="Dell",
            modelo="Latitude 5440",
            serie="SN-PE-001",
            valor=Decimal("1200.00"),
            estado_activo=self.estado_disp,
        )
        a2 = Activo.objects.create(
            naturaleza=Activo.Naturaleza.TANGIBLE,
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa_pe,
            ubicacion_fisica=self.ub_fisica_pe,
            marca="Lenovo",
            modelo="ThinkPad T14",
            serie="SN-PE-002",
            valor=Decimal("1400.00"),
            estado_activo=self.estado_disp,
        )
        asig = Asignacion.objects.create(
            colaborador=colaborador,
            usuario_responsable=self.admin_pe,
            observaciones_entrega="Entrega de equipos iniciales",
        )
        AsignacionDetalle.objects.create(asignacion=asig, activo=a1, orden=1)
        AsignacionDetalle.objects.create(asignacion=asig, activo=a2, orden=2)
        return asig

    def test_herencia_modo_entrega_empresa_pais_global(self):
        cfg = ConfiguracionActas.obtener()
        self.assertFalse(cfg.usar_convenio_entrega_pdf)
        self.assertEqual(resolver_modo_acta_entrega(self.empresa_ec), ModoActaEntrega.EXCEL)
        self.assertEqual(resolver_modo_acta_entrega(self.empresa_pe), ModoActaEntrega.EXCEL)

        # Activar solo para Perú
        self.pais_pe.modo_acta_entrega = ModoActaEntrega.CONVENIO_PDF
        self.pais_pe.save(update_fields=["modo_acta_entrega"])
        self.empresa_pe.refresh_from_db()
        self.assertEqual(resolver_modo_acta_entrega(self.empresa_pe), ModoActaEntrega.CONVENIO_PDF)
        self.assertEqual(resolver_modo_acta_entrega(self.empresa_ec), ModoActaEntrega.EXCEL)

        # Override a nivel de empresa gana sobre el país
        self.empresa_pe.modo_acta_entrega = ModoActaEntrega.EXCEL
        self.empresa_pe.save(update_fields=["modo_acta_entrega"])
        self.assertEqual(resolver_modo_acta_entrega(self.empresa_pe), ModoActaEntrega.EXCEL)

        # Activar global cambia las que heredan
        cfg.usar_convenio_entrega_pdf = True
        cfg.save(update_fields=["usar_convenio_entrega_pdf"])
        self.assertEqual(resolver_modo_acta_entrega(self.empresa_ec), ModoActaEntrega.CONVENIO_PDF)
        self.assertEqual(resolver_modo_acta_entrega(self.empresa_pe), ModoActaEntrega.EXCEL)

    def test_resolucion_cascada_plantillas_empresa_pais_global(self):
        base = generar_plantilla_base_docx()
        pl_global = PlantillaConvenio.objects.create(
            nombre="Global",
            version="1.0",
            archivo=SimpleUploadedFile("g.docx", base),
            activa=True,
        )
        self.assertEqual(resolver_plantilla_convenio(self.empresa_pe), pl_global)

        pl_pe = PlantillaConvenio.objects.create(
            nombre="Perú",
            version="1.0",
            pais=self.pais_pe,
            archivo=SimpleUploadedFile("pe.docx", base),
            activa=True,
        )
        self.assertEqual(resolver_plantilla_convenio(self.empresa_pe), pl_pe)
        self.assertEqual(resolver_plantilla_convenio(self.empresa_ec), pl_global)

        pl_emp = PlantillaConvenio.objects.create(
            nombre="Cartavio",
            version="2.0",
            pais=self.pais_pe,
            empresa=self.empresa_pe,
            archivo=SimpleUploadedFile("emp.docx", base),
            activa=True,
        )
        self.assertEqual(resolver_plantilla_convenio(self.empresa_pe), pl_emp)

        # Si se desactiva la de empresa, cae a la de país
        pl_emp.activa = False
        pl_emp.save(update_fields=["activa"])
        self.assertEqual(resolver_plantilla_convenio(self.empresa_pe), pl_pe)

    def test_inspeccion_y_renderizado_docx_con_logo_y_runs_fragmentados(self):
        base_bytes = generar_plantilla_base_docx()
        info = inspeccionar_plantilla_docx(base_bytes)
        self.assertTrue(info["tiene_logo"])
        self.assertTrue(info["tiene_tabla_activos"])
        self.assertEqual(info["desconocidos"], [])

        # Probar documento con marcador dividido en múltiples runs (caso común de Word)
        doc = Document()
        p = doc.add_paragraph()
        p.add_run("RUC: {{ ")
        p.add_run("empresa_ruc")
        p.add_run(" }} - {{ empresa_razon_social }}")
        p_logo = doc.add_paragraph("{{ empresa_logo }}")
        t = doc.add_table(rows=2, cols=2)
        t.rows[0].cells[0].text = "Código"
        t.rows[0].cells[1].text = "Serie"
        t.rows[1].cells[0].text = "{{ activo_codigo }}"
        t.rows[1].cells[1].text = "{{ activo_serie }}"
        buf = BytesIO()
        doc.save(buf)

        rendered = renderizar_convenio_docx(
            buf.getvalue(),
            {"empresa_ruc": "0990012345001", "empresa_razon_social": "ILSA S.A."},
            [
                {"activo_codigo": "LP-001", "activo_serie": "SN-1"},
                {"activo_codigo": "LP-002", "activo_serie": "SN-2"},
            ],
            logo_bytes=_make_png_bytes(),
        )
        out_doc = Document(BytesIO(rendered))
        self.assertEqual(out_doc.paragraphs[0].text, "RUC: 0990012345001 - ILSA S.A.")
        self.assertEqual(len(out_doc.inline_shapes), 1)
        self.assertEqual(len(out_doc.tables[0].rows), 3)
        self.assertEqual(out_doc.tables[0].rows[1].cells[0].text, "LP-001")
        self.assertEqual(out_doc.tables[0].rows[2].cells[1].text, "SN-2")

    @patch("apps.actas.docx_services.convertir_docx_a_pdf", return_value=FAKE_PDF)
    def test_generar_acta_entrega_en_modo_convenio_pdf_y_descargar(self, mock_pdf):
        self.pais_pe.modo_acta_entrega = ModoActaEntrega.CONVENIO_PDF
        self.pais_pe.save(update_fields=["modo_acta_entrega"])

        PlantillaConvenio.objects.create(
            nombre="Convenio Perú",
            version="1.2",
            pais=self.pais_pe,
            archivo=SimpleUploadedFile("convenio_pe.docx", generar_plantilla_base_docx()),
            activa=True,
        )

        asig = self._crear_asignacion_pe()
        acta = generar_o_actualizar_acta(asig, self.admin_pe, tipo=TIPO_ENTREGA, forzar=True)
        self.assertTrue(mock_pdf.called)
        self.assertTrue(acta.nombre_archivo.endswith(".pdf"))
        self.assertEqual(acta.version_plantilla, "PDF-1.2")
        self.assertEqual(acta.instantanea_datos["formato"], "PDF")

        self.client.force_login(self.admin_pe)
        url = reverse("actas:descargar_por_asignacion", args=[asig.pk, "ENTREGA"])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "application/pdf")
        body = b"".join(resp.streaming_content)
        self.assertTrue(body.startswith(b"%PDF"))

    def test_validacion_ruc_por_pais_en_empresa(self):
        emp_bad = Empresa(pais=self.pais_pe, nombre="Bad PE", ruc="1234567890123")  # 13 dígitos en PE
        with self.assertRaises(ValidationError):
            emp_bad.full_clean()

        emp_ok = Empresa(pais=self.pais_pe, nombre="Good PE", ruc="20999888777")  # 11 dígitos en PE
        emp_ok.full_clean()

    @patch("apps.actas.docx_services.convertir_docx_a_pdf", return_value=FAKE_PDF)
    def test_admin2_convenios_permisos_subida_modos_y_probar_pdf(self, mock_pdf):
        # Admin de país no puede entrar a /admin2/convenios/ ni lo ve en el menú de /admin2/
        self.client.force_login(self.admin_pe)
        self.assertEqual(self.client.get(reverse("admin2-convenios")).status_code, 403)
        resp_home_pe = self.client.get(reverse("admin2-inicio"))
        self.assertEqual(resp_home_pe.status_code, 200)
        self.assertNotContains(resp_home_pe, "/admin2/convenios/")

        # Admin de país sí puede editar empresa de su país, pero sin ver modo_acta_entrega
        edit_url = reverse("admin2-catalogo-editar", args=["empresas", self.empresa_pe.pk])
        resp_emp = self.client.get(edit_url)
        self.assertEqual(resp_emp.status_code, 200)
        self.assertNotIn("modo_acta_entrega", resp_emp.context["form"].fields)
        self.assertIn("logo", resp_emp.context["form"].fields)

        # Admin Global sí ve Convenios y Actas en /admin2/ y conserva Resumen en el menú de /admin2/convenios/
        self.client.force_login(self.admin_global)
        resp_home_global = self.client.get(reverse("admin2-inicio"))
        self.assertEqual(resp_home_global.status_code, 200)
        self.assertContains(resp_home_global, "/admin2/convenios/")
        url = reverse("admin2-convenios")
        resp_conv = self.client.get(url)
        self.assertEqual(resp_conv.status_code, 200)
        self.assertContains(resp_conv, "Resumen")
        self.assertContains(resp_conv, "/admin2/#admin2-resumen")

        # Descargar plantilla base .docx
        resp_base = self.client.get(reverse("admin2-convenio-plantilla-base"))
        self.assertEqual(resp_base.status_code, 200)
        self.assertIn(".docx", resp_base["Content-Disposition"])

        # Guardar check global y override de país
        resp_save = self.client.post(
            url,
            {
                "accion": "guardar_modos",
                "usar_convenio_entrega_pdf": "on",
                f"pais_modo_{self.pais_ec.pk}": ModoActaEntrega.EXCEL,
                f"pais_modo_{self.pais_pe.pk}": ModoActaEntrega.CONVENIO_PDF,
                f"empresa_modo_{self.empresa_ec.pk}": ModoActaEntrega.HEREDAR,
                f"empresa_modo_{self.empresa_pe.pk}": ModoActaEntrega.HEREDAR,
            },
        )
        self.assertEqual(resp_save.status_code, 302)
        self.assertTrue(ConfiguracionActas.obtener().usar_convenio_entrega_pdf)
        self.pais_ec.refresh_from_db()
        self.assertEqual(self.pais_ec.modo_acta_entrega, ModoActaEntrega.EXCEL)

        # Subir plantilla .docx
        resp_up = self.client.post(
            url,
            {
                "accion": "subir_plantilla",
                "nombre": "Convenio Corporativo",
                "version": "1.0",
                "pais": str(self.pais_pe.pk),
                "activa": "on",
                "archivo": SimpleUploadedFile(
                    "convenio.docx",
                    generar_plantilla_base_docx(),
                    content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            },
        )
        self.assertEqual(resp_up.status_code, 302)
        pl = PlantillaConvenio.objects.get(nombre="Convenio Corporativo")

        # Probar PDF
        resp_pdf = self.client.get(
            reverse("admin2-convenio-probar-pdf", args=[pl.pk]) + f"?empresa={self.empresa_pe.pk}"
        )
        self.assertEqual(resp_pdf.status_code, 200)
        self.assertEqual(resp_pdf["Content-Type"], "application/pdf")
        self.assertTrue(resp_pdf.content.startswith(b"%PDF"))
