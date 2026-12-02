import base64
import gzip
import json

from django.test import RequestFactory, TestCase, override_settings

from .models import EquipoAgente
from .views import GlpiAgentEndpointView


SAMPLE_JSON_INVENTORY = {
    "action": "inventory",
    "deviceid": "LAPTOP-ILSA-01-2026-11-27",
    "itemtype": "Computer",
    "version": "1.11",
    "content": {
        "accountinfo": [{"keyname": "TAG", "keyvalue": "ILSA-EC"}],
        "bios": {
            "smanufacturer": "Dell Inc.",
            "smodel": "Latitude 5430",
            "ssn": "DLL5430XYZ",
        },
        "cpus": [{"name": "12th Gen Intel(R) Core(TM) i7-1265U", "core": 10}],
        "hardware": {
            "name": "LAPTOP-ILSA-01",
            "memory": 16384,
            "lastloggeduser": "demian",
            "uuid": "11111111-2222-3333-4444-555555555555",
        },
        "networks": [
            {
                "ipaddress": "192.168.10.25",
                "macaddr": "AA:BB:CC:DD:EE:FF",
                "status": "Up",
            }
        ],
        "operatingsystem": {
            "name": "Windows",
            "full_name": "Microsoft Windows 11 Pro",
            "version": "25H2",
        },
        "storages": [
            {"model": "Samsung PM9A1", "disksize": 512000, "type": "NVMe"}
        ],
        "softwares": [
            {"name": "Google Chrome", "version": "130.0", "publisher": "Google LLC"},
            {"name": "Microsoft 365", "version": "16.0", "publisher": "Microsoft"},
        ],
    },
}


class GlpiAgentEndpointTests(TestCase):
    def test_get_health_endpoint(self):
        response = self.client.get("/api/agente/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_json_contact_handshake(self):
        payload = {"action": "contact", "deviceid": "LAPTOP-ILSA-01", "name": "GLPI-Agent"}
        response = self.client.post(
            "/api/agente/",
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertIn("inventory", body["tasks"])

    def test_json_inventory_creates_and_updates_equipo(self):
        response = self.client.post(
            "/api/agente/",
            data=json.dumps(SAMPLE_JSON_INVENTORY),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        equipo = EquipoAgente.objects.get(device_id="LAPTOP-ILSA-01-2026-11-27")
        self.assertEqual(equipo.hostname, "LAPTOP-ILSA-01")
        self.assertEqual(equipo.serial, "DLL5430XYZ")
        self.assertEqual(equipo.marca, "Dell Inc.")
        self.assertEqual(equipo.modelo, "Latitude 5430")
        self.assertEqual(equipo.ram_texto, "16 GB")
        self.assertEqual(equipo.sistema_operativo, "Windows 11 Pro 25H2")
        self.assertEqual(equipo.tag, "ILSA-EC")
        self.assertEqual(equipo.total_software, 2)
        self.assertEqual(equipo.total_reportes, 1)

        # Segundo reporte incrementa contador y actualiza registro existente
        response2 = self.client.post(
            "/api/agente/",
            data=gzip.compress(json.dumps(SAMPLE_JSON_INVENTORY).encode("utf-8")),
            content_type="application/json",
            HTTP_CONTENT_ENCODING="gzip",
        )
        self.assertEqual(response2.status_code, 200)
        equipo.refresh_from_db()
        self.assertEqual(equipo.total_reportes, 2)

    def test_xml_prolog_and_inventory(self):
        prolog_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<REQUEST><DEVICEID>PC-XML-01</DEVICEID><QUERY>PROLOG</QUERY></REQUEST>"
        )
        resp_prolog = self.client.post("/api/agente/", data=prolog_xml, content_type="application/xml")
        self.assertEqual(resp_prolog.status_code, 200)
        self.assertIn(b"<RESPONSE>SEND</RESPONSE>", resp_prolog.content)

        inv_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<REQUEST>"
            "<DEVICEID>PC-XML-01</DEVICEID>"
            "<QUERY>INVENTORY</QUERY>"
            "<CONTENT>"
            "<BIOS><SMANUFACTURER>HP</SMANUFACTURER><SMODEL>ProBook 450</SMODEL><SSN>HP450999</SSN></BIOS>"
            "<HARDWARE><NAME>PC-XML-01</NAME><MEMORY>8192</MEMORY><LASTLOGGEDUSER>ana</LASTLOGGEDUSER></HARDWARE>"
            "<OPERATINGSYSTEM><NAME>Windows 10 Pro</NAME><VERSION>22H2</VERSION></OPERATINGSYSTEM>"
            "</CONTENT>"
            "</REQUEST>"
        )
        resp_inv = self.client.post("/api/agente/", data=inv_xml, content_type="application/xml")
        self.assertEqual(resp_inv.status_code, 200)
        self.assertIn(b"ACCOUNT_UPDATE", resp_inv.content)
        equipo = EquipoAgente.objects.get(device_id="PC-XML-01")
        self.assertEqual(equipo.serial, "HP450999")
        self.assertEqual(equipo.ram_texto, "8 GB")

    @override_settings(GLPI_AGENT_USERNAME="agente", GLPI_AGENT_PASSWORD="secret-password")
    def test_basic_auth_required_when_configured(self):
        resp_unauth = self.client.post(
            "/api/agente/",
            data=json.dumps({"action": "contact", "deviceid": "TEST-AUTH"}),
            content_type="application/json",
        )
        self.assertEqual(resp_unauth.status_code, 401)

        creds = base64.b64encode(b"agente:secret-password").decode("ascii")
        resp_ok = self.client.post(
            "/api/agente/",
            data=json.dumps({"action": "contact", "deviceid": "TEST-AUTH"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Basic {creds}",
        )
        self.assertEqual(resp_ok.status_code, 200)

    @override_settings(GLPI_AGENT_USERNAME="agente", GLPI_AGENT_PASSWORD="secret-password")
    def test_unauthenticated_post_drains_request_body_before_401(self):
        payload = json.dumps(SAMPLE_JSON_INVENTORY).encode("utf-8")
        request = RequestFactory().post(
            "/api/agente/",
            data=payload,
            content_type="application/json",
        )
        response = GlpiAgentEndpointView.as_view()(request)
        self.assertEqual(response.status_code, 401)
        self.assertIn("Basic", response["WWW-Authenticate"])
        self.assertTrue(request._read_started)
        self.assertEqual(request._body, payload)


class GlpiAgentConciliacionTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        from apps.activos.models import Activo
        from apps.catalogos.models import (
            Empresa,
            EstadoActivo,
            Pais,
            TipoActivo,
            UbicacionFisicaActivo,
        )

        User = get_user_model()
        self.user = User.objects.create_superuser("admin_agente", "admin@test.com", "Pass12345!")
        self.client.force_login(self.user)

        self.pais, _ = Pais.objects.get_or_create(
            codigo="EC", defaults={"nombre": "Ecuador", "longitud_documento_persona": 10}
        )
        self.empresa = Empresa.objects.create(nombre="ILSA", pais=self.pais)
        self.tipo = TipoActivo.objects.create(nombre="Laptop")
        self.estado = EstadoActivo.objects.create(nombre="Disponible", permite_asignacion=True)
        self.ubicacion = UbicacionFisicaActivo.objects.create(
            nombre="Matriz", pais=self.pais
        )
        self.activo = Activo.objects.create(
            tipo_activo=self.tipo,
            empresa=self.empresa,
            ubicacion_fisica=self.ubicacion,
            estado_activo=self.estado,
            marca="Dell",
            modelo="Latitude 5430",
            serie="S/N",
            cpu="Intel i5",
            ram="8 GB",
            disco="256 GB",
            sistema_operativo="Windows 10",
        )
        self.equipo = EquipoAgente.objects.create(
            device_id="LAPTOP-TEST-01",
            hostname="LAPTOP-TEST-01",
            tag="ILSA-EC",
            serial="DLL999888",
            marca="Dell Inc.",
            modelo="Latitude 5430",
            cpu="12th Gen Intel Core i7",
            ram_mb=16384,
            ram_texto="16 GB",
            disco_texto="512 GB NVMe",
            sistema_operativo="Windows 11 Pro",
            usuario_actual="demian",
        )

    def test_filtro_por_estado_e_ignorar_restaurar(self):
        resp_desc = self.client.get("/agente/?estado=DESCUBIERTO")
        self.assertEqual(resp_desc.status_code, 200)
        self.assertContains(resp_desc, "LAPTOP-TEST-01")

        # Ignorar
        resp_ign = self.client.post(f"/agente/{self.equipo.pk}/ignorar/")
        self.assertEqual(resp_ign.status_code, 302)
        self.equipo.refresh_from_db()
        self.assertEqual(self.equipo.estado_conciliacion, EquipoAgente.EstadoConciliacion.IGNORADO)

        # Restaurar
        self.client.post(f"/agente/{self.equipo.pk}/ignorar/")
        self.equipo.refresh_from_db()
        self.assertEqual(
            self.equipo.estado_conciliacion, EquipoAgente.EstadoConciliacion.DESCUBIERTO
        )

    def test_vincular_y_sincronizar_manual(self):
        # Vincular sin sincronizar primero
        resp = self.client.post(
            f"/agente/{self.equipo.pk}/vincular/",
            {"activo_id": self.activo.pk},
        )
        self.assertEqual(resp.status_code, 302)
        self.equipo.refresh_from_db()
        self.assertEqual(self.equipo.activo_id, self.activo.pk)
        self.assertEqual(self.equipo.estado_conciliacion, EquipoAgente.EstadoConciliacion.VINCULADO)

        # En detalle del activo aparecen las diferencias y el boton manual
        resp_detalle = self.client.get(f"/activos/{self.activo.pk}/")
        self.assertEqual(resp_detalle.status_code, 200)
        self.assertContains(resp_detalle, "Sincronizar especificaciones")

        # Sincronizacion manual actualiza hardware y serie (por estar en S/N)
        resp_sync = self.client.post(f"/agente/{self.equipo.pk}/sincronizar/")
        self.assertEqual(resp_sync.status_code, 302)
        self.activo.refresh_from_db()
        self.assertEqual(self.activo.ram, "16 GB")
        self.assertEqual(self.activo.serie, "DLL999888")

    def test_formulario_nuevo_activo_prellenado_desde_agente(self):
        resp = self.client.get(f"/activos/nuevo/?equipo_agente={self.equipo.pk}")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Prellenado desde GLPI-Agent")
        self.assertContains(resp, "DLL999888")
        self.assertContains(resp, "16 GB")
