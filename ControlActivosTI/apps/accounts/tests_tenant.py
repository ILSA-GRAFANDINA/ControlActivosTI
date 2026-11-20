from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import PerfilUsuario
from apps.activos.models import Activo
from apps.catalogos.models import Area, Cargo, Empresa, EstadoActivo, Pais, TipoActivo
from apps.colaboradores.models import Colaborador
from apps.depreciacion.services import DepreciationService
from apps.proveedores.models import Proveedor

User = get_user_model()


class MultiTenantPaisTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ecuador = Pais.objects.get(codigo="EC")
        cls.peru = Pais.objects.get(codigo="PE")

        cls.ilsa = Empresa.objects.create(nombre="ILSA Test", pais=cls.ecuador)
        cls.cartavio = Empresa.objects.create(nombre="Cartavio Test", pais=cls.peru)

        cls.area_ec = Area.objects.create(nombre="Sistemas EC", pais=cls.ecuador)
        cls.area_pe = Area.objects.create(nombre="Sistemas PE", pais=cls.peru)
        cls.cargo = Cargo.objects.create(nombre="Analista TI")
        cls.tipo = TipoActivo.objects.create(nombre="Laptop Test")
        cls.estado = EstadoActivo.objects.create(nombre="Disponible Test", permite_asignacion=True)

        cls.user_ec = User.objects.create_user(username="encargado_ec", password="TestPassword123!")
        PerfilUsuario.objects.create(user=cls.user_ec, pais=cls.ecuador)

        cls.user_pe = User.objects.create_user(username="encargado_pe", password="TestPassword123!")
        PerfilUsuario.objects.create(user=cls.user_pe, pais=cls.peru)

        cls.user_global = User.objects.create_user(
            username="visor_global", password="TestPassword123!"
        )
        PerfilUsuario.objects.create(user=cls.user_global, es_visor_global=True)

        cls.activo_ec = Activo.objects.create(
            codigo="EC-001",
            tipo_activo=cls.tipo,
            estado_activo=cls.estado,
            empresa=cls.ilsa,
            marca="Lenovo",
            modelo="ThinkPad",
            serie="SN-EC-001",
            valor=Decimal("1200.00"),
            fecha_compra=date(2024, 1, 1),
        )
        cls.activo_pe = Activo.objects.create(
            codigo="PE-001",
            tipo_activo=cls.tipo,
            estado_activo=cls.estado,
            empresa=cls.cartavio,
            marca="Dell",
            modelo="Latitude",
            serie="SN-PE-001",
            valor=Decimal("3600.00"),
            fecha_compra=date(2024, 1, 1),
        )

        cls.colab_ec = Colaborador.objects.create(
            nombres="Juan",
            apellidos="Perez",
            cedula="1712345678",
            correo_corporativo="juan.ec@example.com",
            empresa=cls.ilsa,
            cargo=cls.cargo,
            area=cls.area_ec,
            fecha_ingreso=date(2024, 1, 1),
        )
        cls.colab_pe = Colaborador.objects.create(
            nombres="Carlos",
            apellidos="Quispe",
            cedula="45678912",
            correo_corporativo="carlos.pe@example.com",
            empresa=cls.cartavio,
            cargo=cls.cargo,
            area=cls.area_pe,
            fecha_ingreso=date(2024, 1, 1),
        )

    def test_paises_iniciales_tienen_reglas_correctas(self):
        self.assertEqual(self.ecuador.moneda_simbolo, "$")
        self.assertEqual(self.ecuador.longitud_documento_persona, 10)
        self.assertEqual(self.ecuador.longitud_ruc, 13)
        self.assertEqual(self.ecuador.vida_util_meses, 36)

        self.assertEqual(self.peru.moneda_simbolo, "S/")
        self.assertEqual(self.peru.longitud_documento_persona, 8)
        self.assertEqual(self.peru.longitud_ruc, 11)
        self.assertEqual(self.peru.vida_util_meses, 48)

    def test_aislamiento_estricto_entre_ecuador_y_peru(self):
        self.client.force_login(self.user_ec)
        resp_list = self.client.get(reverse("activos:lista"))
        self.assertContains(resp_list, "EC-001")
        self.assertNotContains(resp_list, "PE-001")

        resp_detail_pe = self.client.get(reverse("activos:detalle", args=[self.activo_pe.pk]))
        self.assertEqual(resp_detail_pe.status_code, 404)

        resp_colab_pe = self.client.get(reverse("colaboradores:detalle", args=[self.colab_pe.pk]))
        self.assertEqual(resp_colab_pe.status_code, 404)

        self.client.force_login(self.user_pe)
        resp_list_pe = self.client.get(reverse("activos:lista"))
        self.assertContains(resp_list_pe, "PE-001")
        self.assertNotContains(resp_list_pe, "EC-001")
        self.assertEqual(
            self.client.get(reverse("activos:detalle", args=[self.activo_ec.pk])).status_code,
            404,
        )

    def test_visor_global_ve_ambos_paises_y_es_solo_lectura(self):
        self.client.force_login(self.user_global)
        resp_list = self.client.get(reverse("activos:lista"))
        self.assertContains(resp_list, "EC-001")
        self.assertContains(resp_list, "PE-001")

        resp_home = self.client.get(reverse("inicio-raiz"))
        self.assertEqual(resp_home.status_code, 200)
        self.assertTemplateUsed(resp_home, "dashboard/inicio_global.html")
        self.assertContains(resp_home, "KPIs Y ESTADÍSTICAS CONSOLIDADAS")
        totales = {item["codigo"]: item["total"] for item in resp_home.context["totales_moneda"]}
        self.assertEqual(totales["USD"], Decimal("1200.00"))
        self.assertEqual(totales["PEN"], Decimal("3600.00"))

        resp_post = self.client.post(reverse("colaboradores:nuevo"), data={"nombres": "Bloqueado"})
        self.assertEqual(resp_post.status_code, 403)

    def test_validacion_dni_peru_y_cedula_ecuador(self):
        invalido_pe = Colaborador(
            nombres="Test",
            apellidos="Peru",
            cedula="1712345678",
            correo_corporativo="test.pe@example.com",
            empresa=self.cartavio,
            cargo=self.cargo,
            area=self.area_pe,
            fecha_ingreso=date(2024, 1, 1),
        )
        with self.assertRaises(ValidationError):
            invalido_pe.full_clean()

        invalido_ec = Colaborador(
            nombres="Test",
            apellidos="Ecuador",
            cedula="45678912",
            correo_corporativo="test.ec@example.com",
            empresa=self.ilsa,
            cargo=self.cargo,
            area=self.area_ec,
            fecha_ingreso=date(2024, 1, 1),
        )
        with self.assertRaises(ValidationError):
            invalido_ec.full_clean()

    def test_validacion_ruc_por_pais_en_proveedor(self):
        prov_pe = Proveedor(
            pais_operacion=self.peru,
            tipo_proveedor=Proveedor.TipoProveedor.EMPRESA,
            tipo_identificacion=Proveedor.TipoIdentificacion.RUC,
            identificacion="20123456789",
            razon_social="Proveedor Peru SAC",
            pais="Perú",
        )
        prov_pe.full_clean()

        prov_pe_invalido = Proveedor(
            pais_operacion=self.peru,
            tipo_proveedor=Proveedor.TipoProveedor.EMPRESA,
            tipo_identificacion=Proveedor.TipoIdentificacion.RUC,
            identificacion="1790012345001",
            razon_social="RUC Largo",
            pais="Perú",
        )
        with self.assertRaises(ValidationError):
            prov_pe_invalido.full_clean()

    def test_depreciacion_36_meses_ec_vs_48_meses_pe_y_moneda(self):
        res_ec = DepreciationService.calcular(self.activo_ec, fecha_consulta=date(2026, 1, 1))
        res_pe = DepreciationService.calcular(self.activo_pe, fecha_consulta=date(2026, 1, 1))
        self.assertEqual(res_ec.fecha_fin, date(2027, 1, 1))
        self.assertEqual(res_pe.fecha_fin, date(2028, 1, 1))
        self.assertEqual(self.activo_ec.moneda_simbolo, "$")
        self.assertEqual(self.activo_pe.moneda_simbolo, "S/")
