import shutil
import tempfile
import uuid
from datetime import date, datetime
from datetime import timezone as dt_timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse
from openpyxl import load_workbook
from PIL import Image

from apps.activos.admin import ActivoAdminForm, EventoActivoAdminForm, FotoActivoInlineForm
from apps.activos.forms import FotoActivoCreateFormSet
from apps.activos.models import Activo, EventoActivo, FotoActivo, ValorAtributoActivo
from apps.asignaciones.models import Asignacion, AsignacionDetalle
from apps.catalogos.models import (
    Area,
    AtributoActivo,
    Cargo,
    CentroCosto,
    Empresa,
    EstadoActivo,
    TipoActivo,
    TipoActivoAtributo,
    TipoEventoActivo,
    Ubicacion,
    UbicacionFisicaActivo,
)
from apps.colaboradores.models import Colaborador
from apps.depreciacion.services import DepreciationService
from apps.facturas.models import FacturaCompra
from apps.notificaciones.models import Notificacion
from apps.proveedores.models import Proveedor

User = get_user_model()


def make_test_image_file(name="activo.jpg", size=(2200, 1400), color=(36, 99, 235)):
    buffer = BytesIO()
    image = Image.new("RGB", size, color=color)
    image.save(buffer, format="JPEG", quality=95)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/jpeg")


def make_test_pdf_file(name="factura.pdf"):
    return SimpleUploadedFile(name, b"%PDF-1.4\n%test\n", content_type="application/pdf")


def crear_proveedor(nombre, identificacion):
    return Proveedor.objects.create(
        tipo_proveedor=Proveedor.TipoProveedor.EMPRESA,
        tipo_identificacion=Proveedor.TipoIdentificacion.EXTRANJERA,
        identificacion=identificacion,
        razon_social=nombre,
        pais="Colombia",
    )


def crear_factura(proveedor, empresa, usuario, numero):
    return FacturaCompra.objects.create(
        proveedor=proveedor,
        empresa=empresa,
        numero_factura=numero,
        fecha_emision=date(2026, 1, 10),
        archivo=make_test_pdf_file(f"{numero}.pdf"),
        nombre_original=f"{numero}.pdf",
        tamano_original=120,
        tamano_almacenado=120,
        checksum_sha256=uuid.uuid4().hex * 2,
        cargado_por=usuario,
    )


def make_test_media_root():
    return Path(tempfile.mkdtemp(prefix=f"{uuid.uuid4().hex}-"))


class ActivoAdminFormTests(TestCase):
    def setUp(self):
        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        self.tipo_mouse = TipoActivo.objects.create(nombre="Mouse")
        self.tipo_laptop = TipoActivo.objects.create(nombre="Laptop")
        self.tipo_pc = TipoActivo.objects.create(nombre="PC")
        self.empresa = Empresa.objects.create(nombre="Empresa Test")
        self.ubicacion_fisica = UbicacionFisicaActivo.objects.create(nombre="Administracion")
        self.proveedor_propietario = crear_proveedor("Proveedor Leasing", "LEASE-001")

    def _data_base(self, tipo_activo):
        return {
            "tipo_activo": tipo_activo.pk,
            "empresa": self.empresa.pk,
            "ubicacion_fisica": self.ubicacion_fisica.pk,
            "marca": "Logitech",
            "modelo": "MX",
            "serie": "S/N",
            "codigo_sap": "sap-001",
            "cpu": "Intel Core i5",
            "ram": "16 GB",
            "disco": "512 GB SSD",
            "sistema_operativo": "Windows",
            "fecha_compra": "",
            "valor": "",
            "estado_activo": self.estado.pk,
            "activo": "on",
            "modalidad_tenencia": Activo.ModalidadTenencia.PROPIO,
            "proveedor_propietario": "",
            "observaciones": "",
        }

    def test_limpia_especificaciones_tecnicas_si_no_aplican_al_tipo(self):
        form = ActivoAdminForm(data=self._data_base(self.tipo_mouse))

        self.assertTrue(form.is_valid(), form.errors)
        activo = form.save()

        self.assertEqual(activo.cpu, "")
        self.assertEqual(activo.ram, "")
        self.assertEqual(activo.disco, "")
        self.assertEqual(activo.sistema_operativo, "")
        self.assertIsNone(activo.codigo_sap)

    def test_conserva_especificaciones_tecnicas_para_laptops(self):
        form = ActivoAdminForm(data=self._data_base(self.tipo_laptop))

        self.assertTrue(form.is_valid(), form.errors)
        activo = form.save()

        self.assertEqual(activo.cpu, "Intel Core i5")
        self.assertEqual(activo.ram, "16 GB")
        self.assertEqual(activo.disco, "512 GB SSD")
        self.assertEqual(activo.sistema_operativo, "Windows")
        self.assertEqual(activo.codigo_sap, "SAP-001")

    def test_serie_aclara_identificador_unico(self):
        form = ActivoAdminForm()

        self.assertEqual(form.fields["serie"].label, "Serie / identificador unico")
        self.assertIn("identificador unico", form.fields["serie"].help_text)

    def test_codigo_sap_es_opcional_para_laptops_y_pc(self):
        data_laptop = self._data_base(self.tipo_laptop)
        data_laptop["codigo_sap"] = ""

        form_laptop = ActivoAdminForm(data=data_laptop)
        self.assertTrue(form_laptop.is_valid(), form_laptop.errors)
        activo_laptop = form_laptop.save()
        self.assertIsNone(activo_laptop.codigo_sap)

        data_pc = self._data_base(self.tipo_pc)
        data_pc["codigo_sap"] = "pc-sap-002"

        form_pc = ActivoAdminForm(data=data_pc)
        self.assertTrue(form_pc.is_valid(), form_pc.errors)
        activo_pc = form_pc.save()

        self.assertEqual(activo_pc.codigo_sap, "PC-SAP-002")

    def test_no_exige_codigo_sap_para_base_para_laptop(self):
        tipo_base = TipoActivo.objects.create(nombre="Base para Laptop")
        data_base = self._data_base(tipo_base)
        data_base["codigo_sap"] = ""

        form = ActivoAdminForm(data=data_base)

        self.assertTrue(form.is_valid(), form.errors)
        activo = form.save()
        self.assertIsNone(activo.codigo_sap)

    def test_acepta_valor_con_coma_de_miles(self):
        data = self._data_base(self.tipo_laptop)
        data["valor"] = "10,482.00"

        form = ActivoAdminForm(data=data)

        self.assertTrue(form.is_valid(), form.errors)
        activo = form.save()

        self.assertEqual(activo.valor, Decimal("10482.00"))
        self.assertEqual(form.fields["valor"].label, "Valor de Compra")
        self.assertIn("10,482.00", form.fields["valor"].help_text)

    def test_activo_nuevo_es_propio_por_defecto(self):
        activo = Activo.objects.create(
            tipo_activo=self.tipo_mouse,
            marca="Logitech",
            modelo="M185",
            serie="TEN-PROPIO-001",
            estado_activo=self.estado,
        )

        self.assertEqual(activo.modalidad_tenencia, Activo.ModalidadTenencia.PROPIO)
        self.assertIsNone(activo.proveedor_propietario)

    def test_activo_arrendado_exige_proveedor_propietario_en_formulario(self):
        data = self._data_base(self.tipo_mouse)
        data["modalidad_tenencia"] = Activo.ModalidadTenencia.ARRENDADO
        data["proveedor_propietario"] = ""

        form = ActivoAdminForm(data=data)

        self.assertFalse(form.is_valid())
        self.assertIn("proveedor_propietario", form.errors)

    def test_activo_propio_permite_proveedor_propietario_vacio(self):
        data = self._data_base(self.tipo_mouse)
        data["modalidad_tenencia"] = Activo.ModalidadTenencia.PROPIO
        data["proveedor_propietario"] = ""

        form = ActivoAdminForm(data=data)

        self.assertTrue(form.is_valid(), form.errors)
        activo = form.save()
        self.assertIsNone(activo.proveedor_propietario)

    def test_activo_arrendado_exige_proveedor_propietario_en_modelo(self):
        activo = Activo(
            tipo_activo=self.tipo_mouse,
            marca="HP",
            modelo="LaserJet",
            serie="TEN-ARR-SIN-PROV",
            estado_activo=self.estado,
            modalidad_tenencia=Activo.ModalidadTenencia.ARRENDADO,
        )

        with self.assertRaises(ValidationError):
            activo.full_clean()

    def test_activo_arrendado_no_deprecia_aunque_este_marcado_depreciable(self):
        activo = Activo.objects.create(
            tipo_activo=self.tipo_mouse,
            marca="HP",
            modelo="LaserJet",
            serie="TEN-ARR-DEP",
            estado_activo=self.estado,
            fecha_compra=date(2024, 1, 1),
            valor=Decimal("900.00"),
            modalidad_tenencia=Activo.ModalidadTenencia.ARRENDADO,
            proveedor_propietario=self.proveedor_propietario,
        )

        calculo = DepreciationService.calcular(activo, date(2025, 1, 1))

        self.assertEqual(calculo.estado, "No depreciable")
        self.assertFalse(calculo.configurado)

    def test_estado_dado_de_baja_se_ofrece_pero_no_es_asignable(self):
        estado_baja = EstadoActivo.objects.create(
            nombre="Dado de baja",
            permite_asignacion=True,
            activo=True,
        )

        form = ActivoAdminForm()

        self.assertTrue(estado_baja.activo)
        self.assertFalse(estado_baja.permite_asignacion)
        self.assertIn(
            estado_baja.pk,
            form.fields["estado_activo"].queryset.values_list("pk", flat=True),
        )


class ActivoCodigoTests(TestCase):
    def setUp(self):
        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)

    def test_prefijos_principales_del_inventario(self):
        casos = [
            ("Laptop", "LAP"),
            ("Mouse", "MOU"),
            ("MousePad", "MOUP"),
            ("Teclado", "TEC"),
            ("Base para Laptop", "BLP"),
            ("PC", "PC"),
        ]

        for indice, (nombre_tipo, prefijo) in enumerate(casos, start=1):
            tipo = TipoActivo.objects.create(nombre=nombre_tipo)
            activo = Activo.objects.create(
                tipo_activo=tipo,
                marca="Marca",
                modelo=f"Modelo {indice}",
                serie=f"SERIE-{indice}",
                codigo_sap=f"SAP-LOOP-{indice:03d}",
                estado_activo=self.estado,
            )

            self.assertTrue(activo.codigo.startswith(f"{prefijo}-"))

    def test_tipo_nuevo_extiende_prefijo_si_las_tres_primeras_letras_ya_existen(self):
        tipo_cable = TipoActivo.objects.create(nombre="Cable")
        primer_activo = Activo.objects.create(
            tipo_activo=tipo_cable,
            marca="Generico",
            modelo="USB",
            serie="CAB-001",
            estado_activo=self.estado,
        )
        segundo_activo = Activo.objects.create(
            tipo_activo=tipo_cable,
            marca="Generico",
            modelo="HDMI",
            serie="CAB-002",
            estado_activo=self.estado,
        )
        tipo_cabina = TipoActivo.objects.create(nombre="Cabina")
        activo_colision = Activo.objects.create(
            tipo_activo=tipo_cabina,
            marca="Generico",
            modelo="Audio",
            serie="CABI-001",
            estado_activo=self.estado,
        )

        self.assertEqual(primer_activo.codigo, "CAB-0001")
        self.assertEqual(segundo_activo.codigo, "CAB-0002")
        self.assertEqual(activo_colision.codigo, "CABI-0001")

    def test_tipo_nuevo_no_usa_prefijo_act(self):
        tipo = TipoActivo.objects.create(nombre="Activo especial")
        activo = Activo.objects.create(
            tipo_activo=tipo,
            marca="Generico",
            modelo="Especial",
            serie="ACT-ESPECIAL-001",
            estado_activo=self.estado,
        )

        self.assertEqual(activo.codigo, "ACTI-0001")


class FotoActivoInlineFormTests(TestCase):
    def test_imagen_no_es_obligatoria_en_el_form_inline(self):
        form = FotoActivoInlineForm()
        self.assertFalse(form.fields["imagen"].required)

    def test_conserva_imagen_existente_si_no_se_sube_otra(self):
        estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        tipo_mouse = TipoActivo.objects.create(nombre="Mouse")
        activo = Activo.objects.create(
            tipo_activo=tipo_mouse,
            marca="Logitech",
            modelo="MX",
            serie="S/N",
            estado_activo=estado,
        )
        foto = FotoActivo.objects.create(
            activo=activo,
            imagen="activos/MOU-0001/mouse.jpg",
            descripcion="Foto frontal",
            orden=1,
        )

        form = FotoActivoInlineForm(
            data={
                "activo": activo.pk,
                "descripcion": "Foto actualizada",
                "orden": 1,
            },
            instance=foto,
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["imagen"], foto.imagen)

    def test_formset_rechaza_mas_de_ocho_fotos(self):
        formset = FotoActivoCreateFormSet(
            data={
                "fotos-TOTAL_FORMS": "9",
                "fotos-INITIAL_FORMS": "0",
                "fotos-MIN_NUM_FORMS": "0",
                "fotos-MAX_NUM_FORMS": "8",
            },
            queryset=FotoActivo.objects.none(),
            prefix="fotos",
        )

        self.assertFalse(formset.is_valid())
        self.assertTrue(formset.non_form_errors())


class FotoActivoOptimizadaTests(TestCase):
    def setUp(self):
        self.media_root = make_test_media_root()
        self.override_media = override_settings(MEDIA_ROOT=self.media_root)
        self.override_media.enable()

        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        self.tipo = TipoActivo.objects.create(nombre="Laptop")
        self.activo = Activo.objects.create(
            tipo_activo=self.tipo,
            marca="Dell",
            modelo="Latitude",
            serie="IMG-001",
            codigo_sap="SAP-IMG-001",
            estado_activo=self.estado,
        )

    def tearDown(self):
        self.override_media.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def test_normaliza_imagen_y_crea_variantes_optimizada(self):
        foto = FotoActivo.objects.create(
            activo=self.activo,
            imagen=make_test_image_file(),
            descripcion="Frontal",
            orden=1,
        )

        foto.refresh_from_db()

        self.assertTrue(foto.imagen.name.endswith(".webp"))
        self.assertTrue(foto.imagen_thumb_url.endswith("_thumb.webp"))
        self.assertTrue(foto.imagen_medium_url.endswith("_medium.webp"))
        self.assertTrue(foto.imagen_large_url.endswith("_large.webp"))
        self.assertTrue(self.media_root.joinpath(foto.imagen.name).exists())
        self.assertTrue(self.media_root.joinpath(foto._variant_name("thumb")).exists())
        self.assertTrue(self.media_root.joinpath(foto._variant_name("medium")).exists())
        self.assertTrue(self.media_root.joinpath(foto._variant_name("large")).exists())


class EventoActivoAdminFormTests(TestCase):
    def test_labels_aclaran_valor_tecnico_y_costo(self):
        form = EventoActivoAdminForm()

        self.assertEqual(
            form.fields["valor_nuevo"].label,
            "Nuevo valor final del dato seleccionado",
        )
        self.assertIn("No es el precio", form.fields["valor_nuevo"].help_text)
        self.assertEqual(
            form.fields["costo_adicional"].label,
            "Costo del repuesto o mejora",
        )

    def test_permite_seleccionar_baja_como_estado_operativo_final(self):
        estado_baja = EstadoActivo.objects.create(nombre="Dado de baja")

        form = EventoActivoAdminForm()

        self.assertIn(
            estado_baja.pk,
            form.fields["nuevo_estado_activo"].queryset.values_list("pk", flat=True),
        )


class EventoActivoAdminViewTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="admin",
            password="testpass123",
            email="admin@example.com",
        )
        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        self.tipo_laptop = TipoActivo.objects.create(nombre="Laptop")
        self.empresa = Empresa.objects.create(nombre="Acme")
        self.ubicacion_fisica = UbicacionFisicaActivo.objects.create(nombre="Administracion")
        self.activo = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa,
            marca="Dell",
            modelo="Latitude",
            serie="LAP-100",
            codigo_sap="SAP-ADM-001",
            estado_activo=self.estado,
        )

    def test_add_view_prefills_active_from_querystring(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            reverse("admin:activos_eventoactivo_add"),
            {"activo": self.activo.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["adminform"].form.initial.get("activo"), self.activo.pk)
        self.assertContains(response, "Activo afectado")


class EventoActivoImpactoTests(TestCase):
    def setUp(self):
        self.usuario = User.objects.create_user(username="soporte", password="testpass123")
        self.estado_disponible = EstadoActivo.objects.create(
            nombre="Disponible",
            permite_asignacion=True,
        )
        self.estado_mantenimiento = EstadoActivo.objects.create(
            nombre="Mantenimiento",
            permite_asignacion=False,
        )
        self.tipo_laptop = TipoActivo.objects.create(nombre="Laptop")
        self.tipo_mouse = TipoActivo.objects.create(nombre="Mouse")
        self.empresa = Empresa.objects.create(nombre="Acme")
        self.tipo_evento = TipoEventoActivo.objects.create(nombre="Cambio de RAM")
        self.tipo_mantenimiento = TipoEventoActivo.objects.create(nombre="Mantenimiento")

    def test_evento_tecnico_actualiza_ram_y_suma_valor(self):
        activo = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            marca="Dell",
            modelo="Latitude",
            serie="ABC123",
            codigo_sap="SAP-EVT-001",
            ram="8 GB",
            valor=Decimal("500.00"),
            estado_activo=self.estado_disponible,
        )

        evento = EventoActivo.objects.create(
            activo=activo,
            tipo_evento=self.tipo_evento,
            detalle="Se instala modulo adicional de memoria.",
            campo_afectado=EventoActivo.CampoAfectado.RAM,
            valor_nuevo="16 GB",
            costo_adicional=Decimal("40.00"),
            sumar_costo_al_valor=True,
            usuario_responsable=self.usuario,
        )

        activo.refresh_from_db()
        evento.refresh_from_db()

        self.assertEqual(evento.valor_anterior, "8 GB")
        self.assertEqual(activo.ram, "16 GB")
        self.assertEqual(activo.valor, Decimal("540.00"))

    def test_evento_puede_actualizar_estado_del_activo(self):
        activo = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            marca="HP",
            modelo="ProBook",
            serie="DEF456",
            codigo_sap="SAP-EVT-002",
            ram="8 GB",
            estado_activo=self.estado_disponible,
        )

        EventoActivo.objects.create(
            activo=activo,
            tipo_evento=self.tipo_mantenimiento,
            detalle="Equipo pasa a revision preventiva.",
            nuevo_estado_activo=self.estado_mantenimiento,
            usuario_responsable=self.usuario,
        )

        activo.refresh_from_db()

        self.assertEqual(activo.estado_activo, self.estado_mantenimiento)

    def test_evento_informativo_no_modifica_ficha_del_activo(self):
        activo = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa,
            marca="Lenovo",
            modelo="ThinkPad",
            serie="GHI789",
            codigo_sap="SAP-EVT-003",
            ram="8 GB",
            valor=Decimal("600.00"),
            estado_activo=self.estado_disponible,
        )

        EventoActivo.objects.create(
            activo=activo,
            tipo_evento=self.tipo_mantenimiento,
            detalle="Limpieza general sin cambio de componentes.",
            usuario_responsable=self.usuario,
        )

        activo.refresh_from_db()

        self.assertEqual(activo.ram, "8 GB")
        self.assertEqual(activo.valor, Decimal("600.00"))

    def test_no_permite_evento_tecnico_en_activo_sin_especificaciones(self):
        activo = Activo.objects.create(
            tipo_activo=self.tipo_mouse,
            marca="Logitech",
            modelo="MX",
            serie="S/N",
            estado_activo=self.estado_disponible,
        )

        evento = EventoActivo(
            activo=activo,
            tipo_evento=self.tipo_evento,
            detalle="Intento de cambio tecnico no aplicable.",
            campo_afectado=EventoActivo.CampoAfectado.RAM,
            valor_nuevo="16 GB",
            usuario_responsable=self.usuario,
        )

        with self.assertRaises(ValidationError):
            evento.full_clean()


class ActivoListViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="inventario", password="testpass123")
        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        self.tipo_laptop = TipoActivo.objects.create(nombre="Laptop")
        self.tipo_mouse = TipoActivo.objects.create(nombre="Mouse")
        self.tipo_pc = TipoActivo.objects.create(nombre="PC")
        self.empresa_acme = Empresa.objects.create(nombre="Acme")
        self.empresa_globex = Empresa.objects.create(nombre="Globex")

        Activo.objects.create(
            tipo_activo=self.tipo_mouse,
            empresa=self.empresa_globex,
            marca="Logitech",
            modelo="M185",
            serie="MOU-001",
            estado_activo=self.estado,
        )
        Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa_acme,
            marca="Dell",
            modelo="Latitude",
            serie="LAP-001",
            codigo_sap="SAP-LST-001",
            estado_activo=self.estado,
        )
        Activo.objects.create(
            tipo_activo=self.tipo_mouse,
            empresa=self.empresa_globex,
            marca="HP",
            modelo="M100",
            serie="MOU-002",
            estado_activo=self.estado,
            activo=False,
        )
        Activo.objects.create(
            tipo_activo=self.tipo_pc,
            empresa=self.empresa_acme,
            marca="Lenovo",
            modelo="ThinkCentre",
            serie="PC-001",
            estado_activo=self.estado,
        )

    def test_list_view_shows_type_separators(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Laptop")
        self.assertContains(response, "Mouse")
        self.assertContains(response, "text-[11px] font-semibold uppercase")
        self.assertContains(response, "data-scroll-to-results")
        self.assertContains(response, "data-compact-filters")
        self.assertContains(response, 'id="resultados"')

    def test_list_view_shows_add_active_button(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("activos:nuevo"))
        self.assertContains(response, "Agregar activo")

    def test_asset_code_links_to_detail_without_action_column(self):
        self.client.force_login(self.user)
        activo = Activo.objects.get(serie="LAP-001")

        response = self.client.get(reverse("activos:lista"))
        detail_url = reverse("activos:detalle", args=[activo.pk])

        self.assertContains(response, f'href="{detail_url}"', count=1)
        self.assertContains(response, ">Código</th>")
        self.assertNotContains(response, ">Acción</th>")
        self.assertNotContains(response, ">Ver detalle</a>")

    def test_list_view_allows_search_by_codigo_sap(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"), {"q": "SAP-LST-001"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "SAP-LST-001")
        self.assertNotContains(response, "MOU-001")

    def test_list_view_searches_values_of_configured_attributes(self):
        procesador = AtributoActivo.objects.create(
            nombre="Procesador para busqueda",
            clave="procesador_busqueda_lista",
            tipo_dato=AtributoActivo.TipoDato.TEXTO_CORTO,
        )
        configuracion = TipoActivoAtributo.objects.create(
            tipo_activo=self.tipo_laptop,
            atributo=procesador,
            orden=1,
            filtrable=True,
        )
        laptop = Activo.objects.get(serie="LAP-001")
        ValorAtributoActivo.objects.create(
            activo=laptop,
            atributo=procesador,
            tipo_activo_origen=self.tipo_laptop,
            valor_texto="Intel Core i7 255U",
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"), {"q": "Core i7 255U"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, laptop.codigo)
        self.assertNotContains(response, "MOU-001")

        configuracion.filtrable = False
        configuracion.save(update_fields=("filtrable", "updated_at"))
        response = self.client.get(reverse("activos:lista"), {"q": "Core i7 255U"})
        self.assertNotContains(response, laptop.codigo)

    def test_list_view_never_searches_protected_attribute_values(self):
        secreto = AtributoActivo.objects.create(
            nombre="Secreto de soporte",
            clave="secreto_soporte_busqueda",
            tipo_dato=AtributoActivo.TipoDato.TEXTO_PROTEGIDO,
        )
        TipoActivoAtributo.objects.create(
            tipo_activo=self.tipo_laptop,
            atributo=secreto,
            orden=1,
            filtrable=True,
        )
        laptop = Activo.objects.get(serie="LAP-001")
        ValorAtributoActivo.objects.create(
            activo=laptop,
            atributo=secreto,
            tipo_activo_origen=self.tipo_laptop,
            valor_texto="TOKEN-ULTRASECRETO-987",
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"q": "TOKEN-ULTRASECRETO-987"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, laptop.codigo)

    def test_list_view_searches_numeric_attribute_values(self):
        memoria = AtributoActivo.objects.create(
            nombre="Memoria para busqueda numerica",
            clave="memoria_busqueda_numerica",
            tipo_dato=AtributoActivo.TipoDato.ENTERO,
            unidad="GB",
        )
        TipoActivoAtributo.objects.create(
            tipo_activo=self.tipo_laptop,
            atributo=memoria,
            orden=1,
            filtrable=True,
        )
        laptop = Activo.objects.get(serie="LAP-001")
        ValorAtributoActivo.objects.create(
            activo=laptop,
            atributo=memoria,
            tipo_activo_origen=self.tipo_laptop,
            valor_entero=32,
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"), {"q": "32"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, laptop.codigo)
        self.assertNotContains(response, "MOU-001")

    def test_list_view_hides_deleted_assets_by_default(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "LAP-001")
        self.assertNotContains(response, "MOU-002")

    def test_list_view_can_show_deleted_assets(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"mostrar_eliminados": "1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Incluye eliminados")
        self.assertContains(response, "MOU-002")

    def test_dado_de_baja_state_is_offered_as_filter(self):
        estado_baja = EstadoActivo.objects.create(nombre="Dado de baja")
        activo_baja = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa_acme,
            marca="Dell",
            modelo="Retirado",
            serie="BAJA-001",
            estado_activo=estado_baja,
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"estado": estado_baja.pk, "q": activo_baja.codigo},
        )

        estados = response.context["estados_activo"]
        self.assertTrue(estados.filter(nombre__iexact="Dado de baja").exists())
        self.assertContains(response, activo_baja.codigo)
        self.assertTrue(activo_baja.activo)
        self.assertFalse(estado_baja.permite_asignacion)

    def test_list_view_can_filter_by_multiple_operational_states(self):
        estado_asignado = EstadoActivo.objects.create(nombre="Asignado", permite_asignacion=False)
        estado_baja = EstadoActivo.objects.create(nombre="Dado de baja", permite_asignacion=False)
        activo_asignado = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa_acme,
            marca="Dell",
            modelo="Asignado",
            serie="EST-ASIGNADO",
            estado_activo=estado_asignado,
        )
        activo_baja = Activo.objects.create(
            tipo_activo=self.tipo_pc,
            empresa=self.empresa_globex,
            marca="Lenovo",
            modelo="Retirado",
            serie="EST-BAJA",
            estado_activo=estado_baja,
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"estado": [estado_asignado.pk, estado_baja.pk]},
        )

        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(
            response.context["estados_seleccionados"],
            [str(estado_asignado.pk), str(estado_baja.pk)],
        )
        self.assertContains(response, activo_asignado.codigo)
        self.assertContains(response, activo_baja.codigo)
        self.assertNotContains(response, "LAP-001")
        self.assertContains(response, "Estado: Asignado")
        self.assertContains(response, "Estado: Dado de baja")

    def test_multiple_states_group_by_type_and_state_with_available_first(self):
        estado_asignado = EstadoActivo.objects.create(nombre="Asignado", permite_asignacion=False)
        activo_asignado = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa_acme,
            marca="Dell",
            modelo="Asignado",
            serie="LAP-ESTADO-ASIGNADO",
            estado_activo=estado_asignado,
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"estado": [estado_asignado.pk, self.estado.pk], "tipo": [self.tipo_laptop.pk]},
        )

        self.assertEqual(response.status_code, 200)
        contenido = response.content.decode()
        self.assertContains(response, "Laptop (Disponible)")
        self.assertContains(response, "Laptop (Asignado)")
        self.assertLess(
            contenido.index("Laptop (Disponible)"), contenido.index("Laptop (Asignado)")
        )
        self.assertContains(response, activo_asignado.codigo)

    def test_new_filter_panel_does_not_offer_availability_controls(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Estado operativo")
        self.assertNotContains(response, 'data-filter-prefix="Disponibilidad"', html=False)

    def test_purchase_filters_offer_search_and_dependent_invoice_container(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-filter-option-search="proveedor"', html=False)
        self.assertContains(response, "data-invoice-filter-options", html=False)
        self.assertContains(response, reverse("activos:facturas-proveedor-json"))

    def test_multiple_filters_persist_until_reset(self):
        estado_baja = EstadoActivo.objects.create(nombre="Dado de baja", permite_asignacion=False)
        self.client.force_login(self.user)
        self.client.get(
            reverse("activos:lista"),
            {"estado": [self.estado.pk, estado_baja.pk], "empresa": [self.empresa_acme.pk]},
        )

        remembered_response = self.client.get(reverse("activos:lista"))

        self.assertCountEqual(
            remembered_response.context["estados_seleccionados"],
            [str(self.estado.pk), str(estado_baja.pk)],
        )
        self.assertEqual(
            remembered_response.context["empresas_seleccionadas"], [str(self.empresa_acme.pk)]
        )
        self.client.get(reverse("activos:lista"), {"reset": "1"})
        cleared_response = self.client.get(reverse("activos:lista"))
        self.assertEqual(cleared_response.context["estados_seleccionados"], [])
        self.assertEqual(cleared_response.context["empresas_seleccionadas"], [])

    def test_list_view_can_order_assets_by_most_recent(self):
        activos = list(Activo.objects.order_by("pk"))
        for index, activo in enumerate(activos):
            Activo.objects.filter(pk=activo.pk).update(
                created_at=datetime(2026, 1, index + 1, tzinfo=dt_timezone.utc)
            )
        newest = activos[-1]
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"orden": "recientes"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["orden_seleccionado"], "recientes")
        self.assertEqual(response.context["activos"][0].pk, newest.pk)
        self.assertContains(response, "Orden: Más recientes")
        self.assertIn("orden=recientes", response.context["exportar_url"])

    def test_list_view_rejects_unknown_order_value(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"orden": "campo_inseguro"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["orden_seleccionado"], "")

    def test_list_view_can_return_from_recent_order_to_default(self):
        self.client.force_login(self.user)
        self.client.get(reverse("activos:lista"), {"orden": "recientes"})

        response = self.client.get(reverse("activos:lista"), {"orden": ""})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["orden_seleccionado"], "")
        self.assertNotContains(response, "Orden: Más recientes")

    def test_list_view_shows_export_button(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("activos:exportar"))
        self.assertContains(response, "Exportar")

    def test_list_view_can_filter_available_assets_from_dashboard(self):
        estado_asignado = EstadoActivo.objects.create(
            nombre="Asignado",
            permite_asignacion=False,
        )
        Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            marca="Dell",
            modelo="Asignado",
            serie="LAP-ASIGNADO",
            estado_activo=estado_asignado,
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"disponibilidad": "disponibles"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["disponibilidad_seleccionada"], "disponibles")
        self.assertContains(response, "Disponibilidad: Disponibles")
        self.assertContains(response, "LAP-001")
        self.assertNotContains(response, "LAP-ASIGNADO")
        self.assertNotContains(response, "MOU-002")

    def test_list_view_can_filter_assigned_assets_from_dashboard(self):
        estado_asignado = EstadoActivo.objects.create(
            nombre="Asignado",
            permite_asignacion=False,
        )
        Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            marca="Dell",
            modelo="Asignado",
            serie="LAP-ASIGNADO",
            estado_activo=estado_asignado,
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"disponibilidad": "asignados"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Disponibilidad: Asignados")
        self.assertContains(response, "LAP-ASIGNADO")
        self.assertNotContains(response, "LAP-001")

    def test_export_button_offers_to_keep_or_clear_active_filters(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"empresa": str(self.empresa_acme.pk)},
        )

        self.assertTrue(response.context["hay_filtros_para_exportar"])
        self.assertContains(response, "¿Quiere conservar los filtros aplicados o empezar desde 0?")
        self.assertContains(response, "Conservar filtros")
        self.assertContains(response, "Empezar desde 0")
        self.assertIn(f"empresa={self.empresa_acme.pk}", response.context["exportar_url"])
        self.assertEqual(
            response.context["exportar_sin_filtros_url"],
            f"{reverse('activos:exportar')}?reset=1",
        )

        export_response = self.client.get(response.context["exportar_url"])
        self.assertContains(export_response, "LAP-001")
        self.assertContains(export_response, "PC-001")
        self.assertNotContains(export_response, "MOU-001")

    def test_list_view_can_filter_by_empresa(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"), {"empresa": str(self.empresa_acme.pk)})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Empresa: Acme")
        self.assertContains(response, "LAP-001")
        self.assertNotContains(response, "MOU-001")

    def test_list_view_can_filter_by_multiple_tipos(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {"tipo": [self.tipo_laptop.pk, self.tipo_pc.pk]},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tipo: Laptop")
        self.assertContains(response, "Tipo: PC")
        self.assertContains(response, "LAP-001")
        self.assertContains(response, "PC-001")
        self.assertNotContains(response, "MOU-001")

    def test_list_view_shows_tabs_by_tipo_with_filtered_counts(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"), {"empresa": str(self.empresa_acme.pk)})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, ">Todos<", html=False)
        self.assertContains(response, ">Laptop<", html=False)
        self.assertContains(response, ">PC<", html=False)
        self.assertNotContains(response, ">Mouse<", html=False)
        self.assertContains(response, "tab_tipo=%s" % self.tipo_laptop.pk)
        self.assertContains(response, "tab_tipo=%s" % self.tipo_pc.pk)

    def test_tipo_tabs_preserve_active_multi_filters_in_their_urls(self):
        estado_asignado = EstadoActivo.objects.create(nombre="Asignado", permite_asignacion=False)
        Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa_acme,
            marca="Dell",
            modelo="Asignado",
            serie="TAB-ASIGNADO",
            estado_activo=estado_asignado,
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {
                "estado": [estado_asignado.pk],
                "tipo": [self.tipo_laptop.pk],
            },
        )

        laptop_tab = next(
            tab for tab in response.context["tabs_tipo"] if tab["id"] == str(self.tipo_laptop.pk)
        )
        self.assertIn(f"estado={estado_asignado.pk}", laptop_tab["url"])
        self.assertIn(f"tipo={self.tipo_laptop.pk}", laptop_tab["url"])
        self.assertIn(f"tab_tipo={self.tipo_laptop.pk}", laptop_tab["url"])

    def test_list_view_can_focus_one_tipo_from_tab(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:lista"), {"tab_tipo": str(self.tipo_laptop.pk)})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "LAP-001")
        self.assertNotContains(response, "MOU-001")
        self.assertNotContains(response, "PC-001")
        self.assertEqual(response.context["tab_tipo_activa"], str(self.tipo_laptop.pk))

    def test_list_view_keeps_filters_when_switching_tab(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:lista"),
            {
                "empresa": str(self.empresa_acme.pk),
                "tipo": [self.tipo_laptop.pk, self.tipo_pc.pk],
                "tab_tipo": str(self.tipo_pc.pk),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Empresa: Acme")
        self.assertContains(response, "Tipo: Laptop")
        self.assertContains(response, "Tipo: PC")
        self.assertContains(response, "PC-001")
        self.assertNotContains(response, "LAP-001")
        self.assertNotContains(response, "MOU-001")

    def test_list_view_recuerda_ultimo_filtro_y_puede_restablecerlo(self):
        self.client.force_login(self.user)

        filtered_response = self.client.get(
            reverse("activos:lista"), {"empresa": str(self.empresa_acme.pk)}
        )
        self.assertEqual(filtered_response.status_code, 200)
        self.assertContains(filtered_response, "Empresa: Acme")

        remembered_response = self.client.get(reverse("activos:lista"))
        self.assertEqual(remembered_response.status_code, 200)
        self.assertContains(remembered_response, "Empresa: Acme")
        self.assertNotContains(remembered_response, "MOU-001")

        reset_response = self.client.get(reverse("activos:lista"), {"reset": "1"})
        self.assertEqual(reset_response.status_code, 200)
        self.assertNotContains(reset_response, "Empresa: Acme")
        self.assertContains(reset_response, "MOU-001")


class ActivoExportViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="exportador", password="testpass123")
        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        self.tipo_laptop = TipoActivo.objects.create(nombre="Laptop")
        self.tipo_mouse = TipoActivo.objects.create(nombre="Mouse")
        self.tipo_pc = TipoActivo.objects.create(nombre="PC")
        self.empresa = Empresa.objects.create(nombre="Acme")
        self.activo_laptop = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa,
            marca="Dell",
            modelo="Latitude",
            serie="EXP-001",
            codigo_sap="SAP-EXP-001",
            cpu="Intel Core i7",
            ram="16 GB",
            disco="512 GB SSD",
            sistema_operativo="Windows 11",
            valor=Decimal("1450.50"),
            estado_activo=self.estado,
            observaciones="Equipo principal",
        )
        self.activo_mouse = Activo.objects.create(
            tipo_activo=self.tipo_mouse,
            empresa=self.empresa,
            marca="Logitech",
            modelo="M185",
            serie="EXP-002",
            estado_activo=self.estado,
            activo=False,
        )
        self.activo_pc = Activo.objects.create(
            tipo_activo=self.tipo_pc,
            empresa=self.empresa,
            marca="Lenovo",
            modelo="ThinkCentre",
            serie="EXP-003",
            codigo_sap="SAP-EXP-003",
            estado_activo=self.estado,
        )

    def test_export_view_renders_filtered_selection_page(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:exportar"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Exportar seleccionados")
        self.assertContains(response, "data-export-filters")
        self.assertContains(response, "asset-filter-popover")
        self.assertNotContains(response, 'data-filter-prefix="Disponibilidad"', html=False)
        self.assertContains(response, 'data-filter-option-search="proveedor"', html=False)
        self.assertContains(response, "data-invoice-filter-options", html=False)
        self.assertContains(response, "Selección actual")
        self.assertContains(response, self.activo_laptop.codigo)
        self.assertNotContains(response, self.activo_mouse.codigo)

    def test_export_view_shows_tabs_and_selection_actions(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:exportar"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, ">Todos<", html=False)
        self.assertContains(response, ">Laptop<", html=False)
        self.assertContains(response, ">PC<", html=False)
        self.assertNotContains(response, ">Mouse<", html=False)
        self.assertContains(response, "Seleccionar todos")
        self.assertContains(response, "Descartar todos")

    def test_export_view_can_focus_one_tipo_from_tab(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:exportar"), {"tab_tipo": str(self.tipo_pc.pk)})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.activo_pc.codigo)
        self.assertNotContains(response, self.activo_laptop.codigo)
        self.assertNotContains(response, self.activo_mouse.codigo)
        self.assertEqual(response.context["tab_tipo_activa"], str(self.tipo_pc.pk))

    def test_export_view_generates_excel_for_selected_assets(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("activos:exportar"),
            {"activos": [str(self.activo_laptop.pk)]},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            response["Content-Type"],
        )
        self.assertIn("activos_export_", response["Content-Disposition"])
        self.assertIn("Se exportaron", response["X-Export-Message"])

        workbook = load_workbook(BytesIO(response.content))
        worksheet = workbook.active
        headers = [cell.value for cell in worksheet[1]]
        self.assertIn("Valor de Compra", headers)
        self.assertIn("Empresa", headers)
        self.assertIn("Naturaleza", headers)
        self.assertIn("Fecha de vencimiento", headers)
        self.assertNotIn("Fotos", headers)

        rows = list(worksheet.iter_rows(min_row=2, values_only=True))
        self.assertEqual(len(rows), 1)
        row_by_header = dict(zip(headers, rows[0]))
        self.assertEqual(row_by_header["Codigo"], self.activo_laptop.codigo)
        self.assertEqual(row_by_header["Tipo de activo"], self.activo_laptop.tipo_activo.nombre)
        self.assertEqual(row_by_header["Empresa"], self.activo_laptop.empresa.nombre)
        self.assertEqual(row_by_header["Valor de Compra"], self.activo_laptop.valor)
        self.assertEqual(row_by_header["Activo en inventario"], "Si")
        self.assertEqual(row_by_header["Naturaleza"], "Tangible")

    def test_export_does_not_overwrite_persisted_list_filters(self):
        self.client.force_login(self.user)
        self.client.get(
            reverse("activos:lista"),
            {"tipo": [self.tipo_laptop.pk, self.tipo_pc.pk]},
        )

        export_response = self.client.post(
            reverse("activos:exportar"),
            {
                "activos": [str(self.activo_laptop.pk)],
                "tipo": [str(self.tipo_laptop.pk)],
            },
        )

        self.assertEqual(export_response.status_code, 200)
        remembered_response = self.client.get(reverse("activos:lista"))
        self.assertCountEqual(
            remembered_response.context["tipos_seleccionados"],
            [str(self.tipo_laptop.pk), str(self.tipo_pc.pk)],
        )

    def test_export_form_keeps_every_selected_filter_value(self):
        estado_baja = EstadoActivo.objects.create(nombre="Dado de baja", permite_asignacion=False)
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:exportar"),
            {
                "estado": [self.estado.pk, estado_baja.pk],
                "tipo": [self.tipo_laptop.pk, self.tipo_pc.pk],
            },
        )

        self.assertContains(
            response, f'<input type="hidden" name="estado" value="{self.estado.pk}">'
        )
        self.assertContains(
            response, f'<input type="hidden" name="estado" value="{estado_baja.pk}">'
        )
        self.assertContains(
            response, f'<input type="hidden" name="tipo" value="{self.tipo_laptop.pk}">'
        )
        self.assertContains(
            response, f'<input type="hidden" name="tipo" value="{self.tipo_pc.pk}">'
        )

    def test_export_view_requires_at_least_one_selected_asset(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("activos:exportar"), {})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Debes seleccionar al menos un activo para exportar.")

    def test_async_export_returns_json_error_for_empty_selection(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("activos:exportar"),
            {},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()["ok"])
        self.assertIn("seleccionar al menos", response.json()["message"])


class ActivoCreateViewTests(TestCase):
    def setUp(self):
        self.media_root = make_test_media_root()
        self.override_media = override_settings(MEDIA_ROOT=self.media_root)
        self.override_media.enable()

        self.user = User.objects.create_user(username="creador", password="testpass123")
        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        self.tipo_laptop = TipoActivo.objects.create(nombre="Laptop")
        self.empresa = Empresa.objects.create(nombre="Acme")
        self.ubicacion_fisica = UbicacionFisicaActivo.objects.create(nombre="Administracion")

    def tearDown(self):
        self.override_media.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def _datos_base(self):
        return {
            "tipo_activo": self.tipo_laptop.pk,
            "empresa": self.empresa.pk,
            "ubicacion_fisica": self.ubicacion_fisica.pk,
            "marca": "Dell",
            "modelo": "Latitude 5440",
            "serie": "LAP-777",
            "codigo_sap": "SAP-CRT-001",
            "cpu": "Intel Core i7",
            "ram": "16 GB",
            "disco": "512 GB SSD",
            "sistema_operativo": "Windows 11",
            "fecha_compra": "2026-05-07",
            "valor": "1450.50",
            "incluir_en_depreciacion": "on",
            "estado_activo": self.estado.pk,
            "observaciones": "Activo creado desde el portal.",
        }

    def test_create_view_saves_activo_and_photos(self):
        self.client.force_login(self.user)

        data = self._datos_base()
        data.update(
            {
                "fotos-TOTAL_FORMS": "5",
                "fotos-INITIAL_FORMS": "0",
                "fotos-MIN_NUM_FORMS": "0",
                "fotos-MAX_NUM_FORMS": "8",
                "fotos-0-imagen": make_test_image_file("foto-frontal.jpg"),
                "fotos-0-descripcion": "Foto frontal",
                "fotos-0-orden": "1",
            }
        )

        response = self.client.post(reverse("activos:nuevo"), data)

        self.assertEqual(response.status_code, 302)
        activo = Activo.objects.get(serie="LAP-777")
        self.assertEqual(activo.empresa, self.empresa)
        self.assertEqual(activo.cpu, "Intel Core i7")
        self.assertEqual(activo.ram, "16 GB")
        self.assertEqual(activo.disco, "512 GB SSD")
        self.assertEqual(activo.sistema_operativo, "Windows 11")
        self.assertEqual(activo.codigo_sap, "SAP-CRT-001")
        self.assertEqual(activo.fotos.count(), 1)
        self.assertTrue(response.url.endswith(reverse("activos:detalle", args=[activo.pk])))

    def test_create_view_renders_form(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:nuevo"), {"modo": "cero"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nuevo activo")
        self.assertContains(response, "Fotos del activo")
        self.assertContains(response, "Empresa")
        self.assertContains(response, "Incluir en depreciaci")
        self.assertContains(response, 'id="id_incluir_en_depreciacion" checked')
        self.assertContains(response, "data-provider-search", html=False)
        self.assertContains(response, "data-invoice-search", html=False)
        self.assertContains(response, "data-provider-results", html=False)
        self.assertContains(response, "data-invoice-results", html=False)
        self.assertContains(response, reverse("activos:facturas-proveedor-json"))
        self.assertContains(response, 'data-draft-enabled="true"', html=False)
        self.assertContains(response, 'data-draft-restore="true"', html=False)
        self.assertContains(
            response,
            f"control-activos:nuevo-activo:v1:usuario-{self.user.pk}",
            html=False,
        )
        self.assertContains(response, "Borrador automatico activo")
        self.assertContains(
            response, 'type="password" autocomplete="new-password" data-draft-sensitive', html=False
        )

    def test_copy_view_defaults_estado_to_disponible(self):
        estado_asignado = EstadoActivo.objects.create(nombre="Asignado", permite_asignacion=False)
        activo_base = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa,
            ubicacion_fisica=self.ubicacion_fisica,
            marca="Dell",
            modelo="Latitude 5440",
            serie="LAP-BASE-001",
            codigo_sap="SAP-BASE-001",
            estado_activo=estado_asignado,
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:nuevo"), {"basado_en": activo_base.pk})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].initial["estado_activo"], self.estado.pk)
        self.assertContains(response, f'<option value="{self.estado.pk}" selected>')
        self.assertNotContains(response, f'<option value="{estado_asignado.pk}" selected>')

    def test_invalid_create_keeps_autosave_but_does_not_overwrite_bound_values(self):
        self.client.force_login(self.user)
        data = self._datos_base()
        data["tipo_activo"] = ""
        data.update(
            {
                "fotos-TOTAL_FORMS": "2",
                "fotos-INITIAL_FORMS": "0",
                "fotos-MIN_NUM_FORMS": "0",
                "fotos-MAX_NUM_FORMS": "8",
            }
        )

        response = self.client.post(reverse("activos:nuevo"), data)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-draft-enabled="true"', html=False)
        self.assertContains(response, 'data-draft-restore="false"', html=False)

    def test_attributes_json_view_returns_without_name_error(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:atributos-tipo-json", args=[self.tipo_laptop.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["tipo"], self.tipo_laptop.nombre)

    def test_invoice_json_returns_only_provider_invoices(self):
        proveedor_acme = crear_proveedor("Proveedor Acme", "EXT-ACT-001")
        proveedor_otro = crear_proveedor("Proveedor Otro", "EXT-ACT-002")
        factura_acme = crear_factura(proveedor_acme, self.empresa, self.user, "FAC-ACT-001")
        factura_otro = crear_factura(proveedor_otro, self.empresa, self.user, "FAC-ACT-002")
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("activos:facturas-proveedor-json"),
            {"proveedor": proveedor_acme.pk},
        )

        self.assertEqual(response.status_code, 200)
        ids = [item["id"] for item in response.json()["facturas"]]
        self.assertIn(factura_acme.pk, ids)
        self.assertNotIn(factura_otro.pk, ids)

    def test_invoice_json_requires_provider_selection(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:facturas-proveedor-json"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["facturas"], [])

    def test_create_view_allows_non_depreciable_asset(self):
        self.client.force_login(self.user)
        data = self._datos_base()
        data.pop("incluir_en_depreciacion")
        data.update(
            {
                "serie": "LAP-NO-DEP",
                "codigo_sap": "SAP-NO-DEP",
                "fotos-TOTAL_FORMS": "2",
                "fotos-INITIAL_FORMS": "0",
                "fotos-MIN_NUM_FORMS": "0",
                "fotos-MAX_NUM_FORMS": "8",
            }
        )

        response = self.client.post(reverse("activos:nuevo"), data)

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Activo.objects.get(serie="LAP-NO-DEP").incluir_en_depreciacion)

    def test_edit_mode_renders_existing_data_and_updates_activo(self):
        activo = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            marca="Lenovo",
            modelo="ThinkPad T14",
            serie="LAP-900",
            codigo_sap="SAP-EDIT-001",
            cpu="Intel Core i5",
            ram="8 GB",
            disco="256 GB SSD",
            sistema_operativo="Windows 10",
            fecha_compra=date(2025, 5, 7),
            valor=990.00,
            estado_activo=self.estado,
            activo=True,
            observaciones="Equipo base para pruebas.",
        )
        FotoActivo.objects.create(
            activo=activo,
            imagen=make_test_image_file("foto-inicial.jpg"),
            descripcion="Foto inicial",
            orden=1,
        )

        self.client.force_login(self.user)
        response = self.client.get(reverse("activos:nuevo"), {"editar": activo.pk})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Editar activo")
        self.assertContains(response, "Guardar cambios")
        self.assertContains(response, "ThinkPad T14")
        self.assertContains(response, "SAP-EDIT-001")
        self.assertContains(response, 'value="2025-05-07"')
        self.assertContains(response, "Foto 1")
        self.assertContains(response, "Imagen actual")
        self.assertContains(response, "Al guardar un cambio de tipo, el sistema hará lo siguiente:")
        self.assertContains(response, "Motivo del cambio de tipo")
        self.assertContains(response, f'data-original-type-id="{self.tipo_laptop.pk}"')
        self.assertContains(response, "asset-type-change-toggle")
        self.assertContains(response, 'data-draft-enabled="false"', html=False)
        self.assertNotContains(response, "Borrador automatico activo")
        contenido = response.content.decode()
        self.assertLess(
            contenido.index("Fotos del activo"), contenido.index("Cambio del tipo de activo")
        )
        self.assertLess(
            contenido.index("Cambio del tipo de activo"), contenido.index("Guardar cambios")
        )

        data = self._datos_base()
        data.update(
            {
                "activo_id": str(activo.pk),
                "tipo_activo": self.tipo_laptop.pk,
                "marca": "Lenovo",
                "modelo": "ThinkPad T14 Gen 2",
                "serie": "LAP-900",
                "codigo_sap": "SAP-EDIT-002",
                "cpu": "Intel Core i7",
                "ram": "16 GB",
                "disco": "512 GB SSD",
                "sistema_operativo": "Windows 11",
                # Simula un navegador que envia vacio el control date durante
                # una edicion de otros datos. La fecha existente se conserva.
                "fecha_compra": "",
                "valor": "1250.00",
                "estado_activo": self.estado.pk,
                "activo": "on",
                "observaciones": "Equipo actualizado desde la pantalla de edicion.",
                "fotos-TOTAL_FORMS": "3",
                "fotos-INITIAL_FORMS": "1",
                "fotos-MIN_NUM_FORMS": "0",
                "fotos-MAX_NUM_FORMS": "8",
                "fotos-0-id": str(activo.fotos.first().pk),
                "fotos-0-imagen": "",
                "fotos-0-descripcion": "Foto inicial actualizada",
                "fotos-0-orden": "1",
                "fotos-1-imagen": make_test_image_file("foto-lateral.jpg"),
                "fotos-1-descripcion": "Foto lateral",
                "fotos-1-orden": "2",
            }
        )

        response = self.client.post(f"{reverse('activos:nuevo')}?editar={activo.pk}", data)

        self.assertEqual(response.status_code, 302)
        activo.refresh_from_db()
        self.assertEqual(activo.modelo, "ThinkPad T14 Gen 2")
        self.assertEqual(activo.empresa, self.empresa)
        self.assertEqual(activo.codigo_sap, "SAP-EDIT-002")
        self.assertEqual(activo.cpu, "Intel Core i7")
        self.assertEqual(activo.ram, "16 GB")
        self.assertEqual(activo.disco, "512 GB SSD")
        self.assertEqual(activo.sistema_operativo, "Windows 11")
        self.assertEqual(activo.fecha_compra, date(2025, 5, 7))
        self.assertEqual(activo.fotos.count(), 2)
        self.assertTrue(response.url.endswith(reverse("activos:detalle", args=[activo.pk])))

    def test_edit_mode_allows_physical_location_change_with_empty_extra_photo_form(self):
        ubicacion_nueva = UbicacionFisicaActivo.objects.create(nombre="Produccion")
        activo = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa,
            ubicacion_fisica=self.ubicacion_fisica,
            marca="Lenovo",
            modelo="ThinkPad T14",
            serie="LAP-901",
            codigo_sap="SAP-EDIT-003",
            cpu="Intel Core i5",
            ram="8 GB",
            disco="256 GB SSD",
            sistema_operativo="Windows 10",
            fecha_compra=date(2025, 5, 7),
            valor=990.00,
            estado_activo=self.estado,
            activo=True,
            observaciones="Equipo base para pruebas.",
        )
        FotoActivo.objects.create(
            activo=activo,
            imagen=make_test_image_file("foto-inicial.jpg"),
            descripcion="Foto inicial",
            orden=1,
        )

        self.client.force_login(self.user)
        data = self._datos_base()
        data.update(
            {
                "activo_id": str(activo.pk),
                "ubicacion_fisica": ubicacion_nueva.pk,
                "tipo_activo": self.tipo_laptop.pk,
                "marca": "Lenovo",
                "modelo": "ThinkPad T14",
                "serie": "LAP-901",
                "codigo_sap": "SAP-EDIT-003",
                "cpu": "Intel Core i5",
                "ram": "8 GB",
                "disco": "256 GB SSD",
                "sistema_operativo": "Windows 10",
                "fecha_compra": "2025-05-07",
                "valor": "990.00",
                "estado_activo": self.estado.pk,
                "activo": "on",
                "observaciones": "Equipo base para pruebas.",
                "fotos-TOTAL_FORMS": "2",
                "fotos-INITIAL_FORMS": "1",
                "fotos-MIN_NUM_FORMS": "0",
                "fotos-MAX_NUM_FORMS": "8",
                "fotos-0-id": str(activo.fotos.first().pk),
                "fotos-0-imagen": "",
                "fotos-0-descripcion": "Foto inicial",
                "fotos-0-orden": "1",
            }
        )

        response = self.client.post(f"{reverse('activos:nuevo')}?editar={activo.pk}", data)

        self.assertEqual(response.status_code, 302)
        activo.refresh_from_db()
        self.assertEqual(activo.ubicacion_fisica, ubicacion_nueva)
        self.assertEqual(activo.fotos.count(), 1)
        self.assertTrue(response.url.endswith(reverse("activos:detalle", args=[activo.pk])))


class ActivoDetailViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="detalle", password="testpass123")
        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        self.estado_asignado = EstadoActivo.objects.create(
            nombre="Asignado", permite_asignacion=False
        )
        self.estado_devuelto = EstadoActivo.objects.create(nombre="Bodega", permite_asignacion=True)
        self.tipo_laptop = TipoActivo.objects.create(nombre="Laptop")
        self.area = Area.objects.create(nombre="TI")
        self.cargo = Cargo.objects.create(nombre="Analista")
        self.empresa = Empresa.objects.create(nombre="Acme")
        self.ubicacion = Ubicacion.objects.create(nombre="Matriz")
        self.centro_costo = CentroCosto.objects.create(
            codigo="TI001",
            nombre="Tecnologia",
            empresa=self.empresa,
        )
        self.historial_asignaciones = []
        self.colaborador = Colaborador.objects.create(
            nombres="Ana",
            apellidos="Perez",
            cedula="0102030405",
            correo_corporativo="ana@example.com",
            centro_costo=self.centro_costo,
            empresa=self.empresa,
            cargo=self.cargo,
            area=self.area,
            ubicacion=self.ubicacion,
            fecha_ingreso=date(2024, 1, 10),
        )
        self.activo = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            empresa=self.empresa,
            marca="Dell",
            modelo="Latitude",
            serie="LAP-001",
            codigo_sap="SAP-DET-001",
            estado_activo=self.estado,
        )

        for indice in range(1, 6):
            asignacion = Asignacion.objects.create(
                colaborador=self.colaborador,
                fecha_asignacion=date(2026, 4, indice),
                fecha_devolucion=date(2026, 4, indice + 1),
                usuario_responsable=self.user,
                usuario_recepcion=self.user,
                estado_asignacion=Asignacion.EstadoAsignacion.CERRADA,
            )
            AsignacionDetalle.objects.create(
                asignacion=asignacion,
                activo=self.activo,
                orden=indice,
                activa=False,
                estado_activo_devolucion=self.estado_devuelto,
            )
            self.historial_asignaciones.append(asignacion)

        self.asignacion_activa = Asignacion.objects.create(
            colaborador=self.colaborador,
            fecha_asignacion=date(2026, 4, 6),
            usuario_responsable=self.user,
        )
        AsignacionDetalle.objects.create(
            asignacion=self.asignacion_activa,
            activo=self.activo,
            orden=6,
        )

    def test_detail_view_shows_last_five_assignments_and_keeps_full_history_expandable(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("activos:detalle", args=[self.activo.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_historial_asignaciones"], 6)
        self.assertEqual(len(response.context["historial_asignaciones"]), 5)
        self.assertEqual(len(response.context["historial_asignaciones_completo"]), 1)
        self.assertContains(response, "Mostrando las 5 asignaciones")
        self.assertContains(response, "Ver historial completo")
        self.assertContains(response, "LAP-001")
        self.assertContains(response, "Acme")
        self.assertContains(response, f"{reverse('activos:nuevo')}?editar={self.activo.pk}")
        self.assertContains(
            response, reverse("asignaciones:detalle", args=[self.asignacion_activa.pk])
        )
        self.assertContains(
            response, reverse("asignaciones:detalle", args=[self.historial_asignaciones[0].pk])
        )

    def test_detail_view_blocks_quarantine_from_available_message(self):
        cuarentena = EstadoActivo.objects.create(nombre="Cuarentena", permite_asignacion=False)
        activo_cuarentena = Activo.objects.create(
            tipo_activo=self.tipo_laptop,
            marca="Lenovo",
            modelo="ThinkPad",
            serie="LAP-002",
            codigo_sap="SAP-DET-002",
            estado_activo=cuarentena,
        )

        self.client.force_login(self.user)
        response = self.client.get(reverse("activos:detalle", args=[activo_cuarentena.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Este activo no está disponible para una nueva asignación")
        self.assertContains(response, "Cuarentena")
        self.assertNotContains(response, "Este activo está disponible para una nueva asignación.")

    def test_detail_view_renders_photo_carousel_with_optimized_urls(self):
        media_root = make_test_media_root()
        try:
            with override_settings(MEDIA_ROOT=media_root):
                FotoActivo.objects.create(
                    activo=self.activo,
                    imagen=make_test_image_file("portada.jpg"),
                    descripcion="Portada",
                    orden=1,
                )

                self.client.force_login(self.user)
                response = self.client.get(reverse("activos:detalle", args=[self.activo.pk]))

            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "data-photo-carousel")
            self.assertContains(response, "data-carousel-slide")
            self.assertContains(response, "data-image-modal")
            self.assertContains(response, "data-image-zoom-controls")
            self.assertContains(response, "data-image-modal-viewport")
            self.assertContains(response, ".webp")
            self.assertNotContains(response, 'target="_blank"')
        finally:
            shutil.rmtree(media_root, ignore_errors=True)

    def test_detail_view_shows_placeholder_when_photo_file_is_missing(self):
        media_root = make_test_media_root()
        try:
            with override_settings(MEDIA_ROOT=media_root):
                foto = FotoActivo.objects.create(
                    activo=self.activo,
                    imagen=make_test_image_file("portada-borrada.jpg"),
                    descripcion="Portada",
                    orden=1,
                )
                default_storage.delete(foto.imagen.name)
                default_storage.delete(foto._variant_name("thumb"))
                default_storage.delete(foto._variant_name("medium"))
                default_storage.delete(foto._variant_name("large"))

                self.client.force_login(self.user)
                response = self.client.get(reverse("activos:detalle", args=[self.activo.pk]))

            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Imagen no disponible")
            self.assertNotContains(response, "portada-borrada.jpg")
        finally:
            shutil.rmtree(media_root, ignore_errors=True)


class DashboardInventarioTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="dashboard", password="testpass123")
        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        self.tipo = TipoActivo.objects.create(nombre="Laptop")
        self.proveedor = crear_proveedor("Renting Print", "RENT-001")

    def test_dashboard_excludes_inactive_assets_from_value_and_totals(self):
        Activo.objects.create(
            tipo_activo=self.tipo,
            marca="Dell",
            modelo="Latitude",
            serie="DASH-001",
            codigo_sap="SAP-DASH-001",
            valor=1000,
            estado_activo=self.estado,
            activo=True,
        )
        Activo.objects.create(
            tipo_activo=self.tipo,
            marca="HP",
            modelo="ProBook",
            serie="DASH-002",
            codigo_sap="SAP-DASH-002",
            valor=250,
            estado_activo=self.estado,
            activo=False,
        )
        Activo.objects.create(
            tipo_activo=self.tipo,
            marca="Ricoh",
            modelo="IM C300",
            serie="DASH-003",
            codigo_sap="SAP-DASH-003",
            valor=5000,
            estado_activo=self.estado,
            activo=True,
            modalidad_tenencia=Activo.ModalidadTenencia.ARRENDADO,
            proveedor_propietario=self.proveedor,
        )

        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard-inicio"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_activos"], 2)
        self.assertEqual(response.context["total_activos_arrendados"], 1)
        self.assertEqual(response.context["valor_total_activos"], 1000)


class ActivoVigenciaViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="vigencia", password="testpass123")
        self.user.user_permissions.add(
            Permission.objects.get(codename="change_activo", content_type__app_label="activos")
        )
        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        self.estado_asignado = EstadoActivo.objects.create(
            nombre="Asignado", permite_asignacion=False
        )
        self.tipo = TipoActivo.objects.create(nombre="Laptop")
        self.activo = Activo.objects.create(
            tipo_activo=self.tipo,
            marca="Dell",
            modelo="Latitude",
            serie="VIG-001",
            codigo_sap="SAP-VIG-001",
            estado_activo=self.estado,
        )

    def test_portal_form_does_not_expose_vigencia_checkbox(self):
        form = ActivoAdminForm(
            instance=self.activo,
            permitir_cambio_vigencia=False,
        )
        self.assertNotIn("activo", form.fields)
        self.assertIn("activo", ActivoAdminForm(instance=self.activo).fields)

    def test_eliminar_requires_change_permission(self):
        unauthorized = User.objects.create_user(username="sin-permiso", password="testpass123")
        self.client.force_login(unauthorized)
        response = self.client.post(reverse("activos:vigencia", args=[self.activo.pk, "eliminar"]))
        self.assertEqual(response.status_code, 403)
        self.activo.refresh_from_db()
        self.assertTrue(self.activo.activo)

    def test_eliminar_changes_vigencia_and_creates_notification(self):
        self.client.force_login(self.user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("activos:vigencia", args=[self.activo.pk, "eliminar"])
            )
        self.assertRedirects(
            response,
            reverse("activos:detalle", args=[self.activo.pk]),
            fetch_redirect_response=False,
        )
        self.activo.refresh_from_db()
        self.assertFalse(self.activo.activo)
        notification = Notificacion.objects.get(
            destinatario=self.user,
            tipo=Notificacion.Tipo.ACTIVO_ELIMINADO,
        )
        self.assertIn("Eliminado", notification.mensaje)

    def test_eliminar_is_blocked_while_assignment_is_active(self):
        empresa = Empresa.objects.create(nombre="Empresa Vigencia")
        area = Area.objects.create(nombre="TI Vigencia")
        cargo = Cargo.objects.create(nombre="Analista Vigencia")
        ubicacion = Ubicacion.objects.create(nombre="Matriz Vigencia")
        centro_costo = CentroCosto.objects.create(
            codigo="VIG001",
            nombre="Tecnología",
            empresa=empresa,
        )
        colaborador = Colaborador.objects.create(
            nombres="Ana",
            apellidos="Pérez",
            cedula="0912345678",
            correo_corporativo="ana.vigencia@example.com",
            empresa=empresa,
            cargo=cargo,
            area=area,
            ubicacion=ubicacion,
            centro_costo=centro_costo,
            fecha_ingreso=date(2025, 1, 1),
        )
        asignacion = Asignacion.objects.create(
            colaborador=colaborador,
            fecha_asignacion=date(2026, 1, 1),
            usuario_responsable=self.user,
        )
        AsignacionDetalle.objects.create(
            asignacion=asignacion,
            activo=self.activo,
        )

        self.client.force_login(self.user)
        response = self.client.post(reverse("activos:vigencia", args=[self.activo.pk, "eliminar"]))
        self.assertRedirects(
            response,
            reverse("activos:detalle", args=[self.activo.pk]),
            fetch_redirect_response=False,
        )
        self.activo.refresh_from_db()
        self.assertTrue(self.activo.activo)
        self.assertFalse(
            Notificacion.objects.filter(
                destinatario=self.user,
                tipo=Notificacion.Tipo.ACTIVO_ELIMINADO,
            ).exists()
        )

    def test_deleted_asset_can_be_restored(self):
        Activo.objects.filter(pk=self.activo.pk).update(activo=False)
        self.activo.refresh_from_db()
        self.client.force_login(self.user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("activos:vigencia", args=[self.activo.pk, "restaurar"])
            )
        self.assertEqual(response.status_code, 302)
        self.activo.refresh_from_db()
        self.assertTrue(self.activo.activo)


class ActivoNaturalezaTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="nat_admin", password="password123")
        self.tipo_tangible = TipoActivo.objects.create(
            nombre="Laptop", naturaleza=TipoActivo.Naturaleza.TANGIBLE
        )
        self.tipo_intangible = TipoActivo.objects.create(
            nombre="Licencia Software", naturaleza=TipoActivo.Naturaleza.INTANGIBLE
        )
        self.estado_disponible = EstadoActivo.objects.create(
            nombre="Disponible", permite_asignacion=True
        )
        self.empresa = Empresa.objects.create(nombre="ILSA")
        self.ubicacion = UbicacionFisicaActivo.objects.create(nombre="Oficina Central")

    def test_nuevo_renders_step1_naturaleza_cards(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("activos:nuevo"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Tangible")
        self.assertContains(response, "Intangible")
        self.assertContains(response, "?naturaleza=TANGIBLE")
        self.assertContains(response, "?naturaleza=INTANGIBLE")

    def test_nuevo_with_naturaleza_renders_step2_cards(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("activos:nuevo"), {"naturaleza": "INTANGIBLE"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Empezar desde 0")
        self.assertContains(response, "Basarse en uno ya creado")
        self.assertContains(response, "naturaleza=INTANGIBLE&amp;modo=cero")
        self.assertContains(response, "seleccionar-base/?naturaleza=INTANGIBLE")

    def test_create_intangible_asset_without_ubicacion_and_with_vencimiento(self):
        self.client.force_login(self.user)
        get_response = self.client.get(
            reverse("activos:nuevo"), {"naturaleza": "INTANGIBLE", "modo": "cero"}
        )
        self.assertEqual(get_response.status_code, 200)
        self.assertNotContains(get_response, "Fotos del activo")

        response = self.client.post(
            f"{reverse('activos:nuevo')}?naturaleza=INTANGIBLE&modo=cero",
            {
                "naturaleza": "INTANGIBLE",
                "tipo_activo": self.tipo_intangible.pk,
                "estado_activo": self.estado_disponible.pk,
                "empresa": self.empresa.pk,
                "modalidad_tenencia": Activo.ModalidadTenencia.PROPIO,
                "marca": "Microsoft",
                "modelo": "365 Business Standard",
                "serie": "SUB-2026-001",
                "fecha_compra": "2026-01-15",
                "fecha_vencimiento": "2027-01-15",
                "valor": "150.00",
            },
        )
        self.assertEqual(response.status_code, 302)
        activo = Activo.objects.get(serie="SUB-2026-001")
        self.assertEqual(activo.naturaleza, Activo.Naturaleza.INTANGIBLE)
        self.assertIsNone(activo.ubicacion_fisica)
        self.assertEqual(activo.fecha_vencimiento, date(2027, 1, 15))
        self.assertFalse(activo.incluir_en_depreciacion)

    def test_naturaleza_immutable_and_matches_tipo_activo(self):
        activo = Activo.objects.create(
            naturaleza=Activo.Naturaleza.INTANGIBLE,
            tipo_activo=self.tipo_intangible,
            estado_activo=self.estado_disponible,
            empresa=self.empresa,
            marca="Adobe",
            modelo="Creative Cloud",
            serie="ADOBE-001",
        )
        activo.naturaleza = Activo.Naturaleza.TANGIBLE
        with self.assertRaises(ValidationError) as ctx:
            activo.full_clean()
        self.assertIn("naturaleza", ctx.exception.message_dict)

        with self.assertRaises(ValidationError) as ctx_mismatch:
            Activo.objects.create(
                naturaleza=Activo.Naturaleza.INTANGIBLE,
                tipo_activo=self.tipo_tangible,
                estado_activo=self.estado_disponible,
                empresa=self.empresa,
                marca="Dell",
                modelo="Latitude",
                serie="MISMATCH-001",
            )
        self.assertIn("tipo_activo", ctx_mismatch.exception.message_dict)

    def test_list_and_seleccionar_base_filter_by_naturaleza(self):
        activo_tangible = Activo.objects.create(
            naturaleza=Activo.Naturaleza.TANGIBLE,
            tipo_activo=self.tipo_tangible,
            estado_activo=self.estado_disponible,
            empresa=self.empresa,
            ubicacion_fisica=self.ubicacion,
            marca="Dell",
            modelo="XPS",
            serie="TANG-001",
        )
        activo_intangible = Activo.objects.create(
            naturaleza=Activo.Naturaleza.INTANGIBLE,
            tipo_activo=self.tipo_intangible,
            estado_activo=self.estado_disponible,
            empresa=self.empresa,
            marca="Microsoft",
            modelo="Visio",
            serie="INTANG-001",
        )
        self.client.force_login(self.user)

        lista_resp = self.client.get(reverse("activos:lista"), {"naturaleza": "INTANGIBLE"})
        self.assertContains(lista_resp, activo_intangible.codigo)
        self.assertNotContains(lista_resp, activo_tangible.codigo)

        base_resp = self.client.get(
            reverse("activos:seleccionar-base"), {"naturaleza": "INTANGIBLE"}
        )
        self.assertContains(base_resp, activo_intangible.codigo)
        self.assertNotContains(base_resp, activo_tangible.codigo)
