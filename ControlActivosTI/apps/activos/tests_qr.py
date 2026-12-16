from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import PerfilUsuario
from apps.activos.models import Activo
from apps.activos.qr_services import build_activo_qr_url
from apps.catalogos.models import Empresa, EstadoActivo, Pais, TipoActivo, UbicacionFisicaActivo


class ActivoQrTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.pais_ec, _ = Pais.objects.get_or_create(
            codigo="EC", defaults={"nombre": "Ecuador", "longitud_documento_persona": 10}
        )
        cls.pais_pe, _ = Pais.objects.get_or_create(
            codigo="PE", defaults={"nombre": "Perú", "longitud_documento_persona": 8}
        )
        cls.empresa_ec = Empresa.objects.create(nombre="ILSA QR", pais=cls.pais_ec)
        cls.empresa_pe = Empresa.objects.create(nombre="CARTAVIO QR", pais=cls.pais_pe)
        cls.tipo = TipoActivo.objects.create(nombre="Laptop QR")
        cls.estado = EstadoActivo.objects.create(nombre="Disponible QR", permite_asignacion=True)
        cls.ubi_ec = UbicacionFisicaActivo.objects.create(nombre="Oficina EC", pais=cls.pais_ec)
        cls.ubi_pe = UbicacionFisicaActivo.objects.create(nombre="Oficina PE", pais=cls.pais_pe)

        cls.user_ec = User.objects.create_user("qr_ec", "qr_ec@ilsa.la", "Pass12345!")
        PerfilUsuario.objects.create(user=cls.user_ec, pais=cls.pais_ec)

        cls.user_pe = User.objects.create_user("qr_pe", "qr_pe@ilsa.la", "Pass12345!")
        PerfilUsuario.objects.create(user=cls.user_pe, pais=cls.pais_pe)

        cls.activo_ec = Activo.objects.create(
            codigo="QREC-0001",
            tipo_activo=cls.tipo,
            empresa=cls.empresa_ec,
            ubicacion_fisica=cls.ubi_ec,
            estado_activo=cls.estado,
            marca="Dell",
            modelo="Latitude 5440",
            serie="SN-QREC-0001",
        )
        cls.activo_pe = Activo.objects.create(
            codigo="QRPE-0001",
            tipo_activo=cls.tipo,
            empresa=cls.empresa_pe,
            ubicacion_fisica=cls.ubi_pe,
            estado_activo=cls.estado,
            marca="Lenovo",
            modelo="ThinkPad T14",
            serie="SN-QRPE-0001",
        )

    def test_qr_svg_and_png_download_endpoints(self):
        self.client.force_login(self.user_ec)

        resp_svg = self.client.get(reverse("activos:qr-imagen", args=[self.activo_ec.pk]))
        self.assertEqual(resp_svg.status_code, 200)
        self.assertEqual(resp_svg["Content-Type"], "image/svg+xml")
        self.assertIn(b"<svg", resp_svg.content)

        resp_png = self.client.get(
            f"{reverse('activos:qr-imagen', args=[self.activo_ec.pk])}?formato=png&descargar=1"
        )
        self.assertEqual(resp_png.status_code, 200)
        self.assertEqual(resp_png["Content-Type"], "image/png")
        self.assertTrue(resp_png.content.startswith(b"\x89PNG"))
        self.assertIn('filename="QR_QREC-0001.png"', resp_png["Content-Disposition"])

    @override_settings(SITE_BASE_URL="https://activos.ilsa.la/")
    def test_build_activo_qr_url_uses_configured_site_base_url(self):
        url = build_activo_qr_url(self.activo_ec)
        self.assertEqual(
            url,
            f"https://activos.ilsa.la{reverse('activos:detalle', args=[self.activo_ec.pk])}",
        )

    def test_detail_and_label_views_render_qr_controls(self):
        self.client.force_login(self.user_ec)

        resp_det = self.client.get(reverse("activos:detalle", args=[self.activo_ec.pk]))
        self.assertEqual(resp_det.status_code, 200)
        self.assertContains(resp_det, reverse("activos:qr-imagen", args=[self.activo_ec.pk]))
        self.assertContains(resp_det, reverse("activos:qr-etiqueta", args=[self.activo_ec.pk]))
        self.assertContains(resp_det, "Descargar PNG")
        self.assertContains(resp_det, "Imprimir etiqueta")

        resp_etq = self.client.get(reverse("activos:qr-etiqueta", args=[self.activo_ec.pk]))
        self.assertEqual(resp_etq.status_code, 200)
        self.assertContains(resp_etq, "QREC-0001")
        self.assertContains(resp_etq, "SN-QREC-0001")

    def test_qr_endpoints_enforce_country_isolation_and_bulk_filters(self):
        self.client.force_login(self.user_pe)

        # Perú no puede obtener QR ni etiqueta de un activo de Ecuador
        self.assertEqual(
            self.client.get(reverse("activos:qr-imagen", args=[self.activo_ec.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse("activos:qr-etiqueta", args=[self.activo_ec.pk])).status_code,
            404,
        )

        # Hoja masiva solo incluye activos de Perú y respeta filtros
        resp_bulk = self.client.get(reverse("activos:qr-etiquetas-masivo"))
        self.assertEqual(resp_bulk.status_code, 200)
        self.assertContains(resp_bulk, "QRPE-0001")
        self.assertNotContains(resp_bulk, "QREC-0001")

        resp_filtered = self.client.get(
            f"{reverse('activos:qr-etiquetas-masivo')}?q=NOEXISTE999"
        )
        self.assertEqual(resp_filtered.status_code, 200)
        self.assertNotContains(resp_filtered, "QRPE-0001")
        self.assertContains(resp_filtered, "No se encontraron activos")

    def test_unauthenticated_qr_scan_redirects_to_login_preserving_next(self):
        detail_url = reverse("activos:detalle", args=[self.activo_ec.pk])
        resp = self.client.get(detail_url)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.url, f"{reverse('accounts:login')}?next={detail_url}")

    def test_cross_country_qr_scan_shows_friendly_other_country_page(self):
        self.client.force_login(self.user_pe)
        resp = self.client.get(reverse("activos:detalle", args=[self.activo_ec.pk]))
        self.assertEqual(resp.status_code, 404)
        self.assertTemplateUsed(resp, "activos/otro_pais.html")
        self.assertContains(resp, "Este activo pertenece a otro país", status_code=404)
        self.assertContains(resp, "Ecuador", status_code=404)
        self.assertContains(resp, "QREC-0001", status_code=404)
        # No expone datos sensibles del activo de otro país
        self.assertNotContains(resp, "SN-QREC-0001", status_code=404)
