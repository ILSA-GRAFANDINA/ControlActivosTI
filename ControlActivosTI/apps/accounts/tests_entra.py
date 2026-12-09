from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse

from apps.accounts.entra import (
    GROUP_OPERADOR,
    GROUP_VISOR_GLOBAL,
    SESSION_FLOW_KEY,
    SESSION_NEXT_KEY,
)
from apps.accounts.models import PerfilUsuario
from apps.catalogos.models import Pais

ENTRA_TEST_SETTINGS = {
    "ENTRA_ENABLED": True,
    "ENTRA_LOCAL_LOGIN_ENABLED": True,
    "ENTRA_TENANT_ID": "11111111-2222-3333-4444-555555555555",
    "ENTRA_CLIENT_ID": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    "ENTRA_CLIENT_SECRET": "test-client-secret",
    "ENTRA_REDIRECT_URI": "http://127.0.0.1:8000/cuentas/microsoft/callback/",
    "ENTRA_REQUIRE_MFA_CLAIM": False,
    "ENTRA_AUTO_CREATE_USERS": False,
    "ENTRA_SYNC_ROLES": False,
    "ENTRA_DEFAULT_PAIS_CODIGO": "EC",
}


class MicrosoftEntraLoginTests(TestCase):
    def setUp(self):
        self.User = get_user_model()
        self.user = self.User.objects.create_user(
            username="ana.perez",
            email="Ana.Perez@empresa.com",
            password="secret123",
            first_name="Ana",
            last_name="Perez",
        )

    def test_login_page_hides_microsoft_button_when_disabled(self):
        with override_settings(ENTRA_ENABLED=False):
            response = self.client.get(reverse("accounts:login"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Iniciar sesión con Microsoft")

    @override_settings(**ENTRA_TEST_SETTINGS)
    def test_login_page_shows_microsoft_button_when_enabled(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Iniciar sesión con Microsoft")
        self.assertContains(response, reverse("accounts:microsoft-login"))

    @override_settings(**{**ENTRA_TEST_SETTINGS, "ENTRA_LOCAL_LOGIN_ENABLED": False})
    def test_local_login_can_be_disabled_when_entra_is_configured(self):
        get_resp = self.client.get(reverse("accounts:login"))
        self.assertEqual(get_resp.status_code, 200)
        self.assertNotContains(get_resp, 'name="username"')
        self.assertContains(get_resp, "Iniciar sesión con Microsoft")

        post_resp = self.client.post(
            reverse("accounts:login"),
            {"username": "ana.perez", "password": "secret123"},
            follow=True,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(post_resp, "contraseña local está deshabilitado")

    @override_settings(**ENTRA_TEST_SETTINGS)
    @patch("apps.accounts.entra.build_msal_app")
    def test_microsoft_login_initiates_flow_and_sanitizes_next(self, mock_build_app):
        mock_app = MagicMock()
        mock_app.initiate_auth_code_flow.return_value = {
            "state": "state-123",
            "auth_uri": "https://login.microsoftonline.com/test/authorize?state=state-123",
        }
        mock_build_app.return_value = mock_app

        response = self.client.get(
            f"{reverse('accounts:microsoft-login')}?next=https://evil.example/phish"
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            "https://login.microsoftonline.com/test/authorize?state=state-123",
        )
        self.assertEqual(self.client.session[SESSION_FLOW_KEY]["state"], "state-123")
        self.assertEqual(self.client.session[SESSION_NEXT_KEY], "")

    @override_settings(**ENTRA_TEST_SETTINGS)
    @patch("apps.accounts.entra.build_msal_app")
    def test_callback_authenticates_preauthorized_user_and_links_oid(self, mock_build_app):
        mock_app = MagicMock()
        mock_app.acquire_token_by_auth_code_flow.return_value = {
            "id_token_claims": {
                "oid": "oid-ana-001",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "ana.perez@empresa.com",
                "amr": ["pwd", "mfa"],
            }
        }
        mock_build_app.return_value = mock_app

        session = self.client.session
        session[SESSION_FLOW_KEY] = {"state": "state-123"}
        session[SESSION_NEXT_KEY] = "/activos/"
        session.save()

        response = self.client.get(
            f"{reverse('accounts:microsoft-callback')}?code=abc&state=state-123"
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/activos/")
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

        perfil = PerfilUsuario.objects.get(user=self.user)
        self.assertEqual(perfil.entra_oid, "oid-ana-001")

    @override_settings(**ENTRA_TEST_SETTINGS)
    @patch("apps.accounts.entra.build_msal_app")
    def test_callback_matches_by_entra_oid_even_if_email_changed(self, mock_build_app):
        PerfilUsuario.objects.create(user=self.user, entra_oid="oid-ana-001")
        mock_app = MagicMock()
        mock_app.acquire_token_by_auth_code_flow.return_value = {
            "id_token_claims": {
                "oid": "oid-ana-001",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "nuevo.correo@empresa.com",
            }
        }
        mock_build_app.return_value = mock_app

        session = self.client.session
        session[SESSION_FLOW_KEY] = {"state": "state-123"}
        session.save()

        response = self.client.get(
            f"{reverse('accounts:microsoft-callback')}?code=abc&state=state-123"
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("dashboard-inicio"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    @override_settings(**ENTRA_TEST_SETTINGS)
    @patch("apps.accounts.entra.build_msal_app")
    def test_callback_rejects_wrong_tenant(self, mock_build_app):
        mock_app = MagicMock()
        mock_app.acquire_token_by_auth_code_flow.return_value = {
            "id_token_claims": {
                "oid": "oid-ana-001",
                "tid": "99999999-9999-9999-9999-999999999999",
                "preferred_username": "ana.perez@empresa.com",
            }
        }
        mock_build_app.return_value = mock_app

        session = self.client.session
        session[SESSION_FLOW_KEY] = {"state": "state-123"}
        session.save()

        response = self.client.get(
            f"{reverse('accounts:microsoft-callback')}?code=abc&state=state-123",
            follow=True,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(response, "no pertenece a la organización autorizada")

    @override_settings(**{**ENTRA_TEST_SETTINGS, "ENTRA_REQUIRE_MFA_CLAIM": True})
    @patch("apps.accounts.entra.build_msal_app")
    def test_callback_enforces_mfa_claim_when_required(self, mock_build_app):
        mock_app = MagicMock()
        mock_app.acquire_token_by_auth_code_flow.return_value = {
            "id_token_claims": {
                "oid": "oid-ana-001",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "ana.perez@empresa.com",
                "amr": ["pwd"],
            }
        }
        mock_build_app.return_value = mock_app

        session = self.client.session
        session[SESSION_FLOW_KEY] = {"state": "state-123"}
        session.save()

        response = self.client.get(
            f"{reverse('accounts:microsoft-callback')}?code=abc&state=state-123",
            follow=True,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(response, "requiere autenticación multifactor (MFA)")

    @override_settings(**ENTRA_TEST_SETTINGS)
    @patch("apps.accounts.entra.build_msal_app")
    def test_callback_rejects_unregistered_user_without_creating_account(self, mock_build_app):
        mock_app = MagicMock()
        mock_app.acquire_token_by_auth_code_flow.return_value = {
            "id_token_claims": {
                "oid": "oid-externo-999",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "desconocido@empresa.com",
            }
        }
        mock_build_app.return_value = mock_app

        session = self.client.session
        session[SESSION_FLOW_KEY] = {"state": "state-123"}
        session.save()

        initial_count = self.User.objects.count()
        response = self.client.get(
            f"{reverse('accounts:microsoft-callback')}?code=abc&state=state-123",
            follow=True,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.User.objects.count(), initial_count)
        self.assertContains(response, "no está registrada en ControlActivosTI")

    @override_settings(**ENTRA_TEST_SETTINGS)
    @patch("apps.accounts.entra.build_msal_app")
    def test_callback_rejects_inactive_user(self, mock_build_app):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

        mock_app = MagicMock()
        mock_app.acquire_token_by_auth_code_flow.return_value = {
            "id_token_claims": {
                "oid": "oid-ana-001",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "ana.perez@empresa.com",
            }
        }
        mock_build_app.return_value = mock_app

        session = self.client.session
        session[SESSION_FLOW_KEY] = {"state": "state-123"}
        session.save()

        response = self.client.get(
            f"{reverse('accounts:microsoft-callback')}?code=abc&state=state-123",
            follow=True,
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(response, "está inactiva en ControlActivosTI")

    def test_blank_entra_oid_is_normalized_to_none(self):
        user2 = self.User.objects.create_user(username="otro", password="secret123")
        p1 = PerfilUsuario.objects.create(user=self.user, entra_oid="")
        p2 = PerfilUsuario.objects.create(user=user2, entra_oid="   ")
        self.assertIsNone(p1.entra_oid)
        self.assertIsNone(p2.entra_oid)


class MicrosoftEntraJitAndRolesTests(TestCase):
    def setUp(self):
        self.User = get_user_model()
        self.pais_ec, _ = Pais.objects.get_or_create(
            codigo="EC",
            defaults={"nombre": "Ecuador", "longitud_documento_persona": 10},
        )
        self.pais_co, _ = Pais.objects.get_or_create(
            codigo="CO",
            defaults={"nombre": "Colombia", "longitud_documento_persona": 10},
        )

    def _run_callback_with_claims(self, claims):
        mock_app = MagicMock()
        mock_app.acquire_token_by_auth_code_flow.return_value = {"id_token_claims": claims}

        session = self.client.session
        session[SESSION_FLOW_KEY] = {"state": "state-jit"}
        session.save()

        with patch("apps.accounts.entra.build_msal_app", return_value=mock_app):
            return self.client.get(
                f"{reverse('accounts:microsoft-callback')}?code=abc&state=state-jit"
            )

    @override_settings(
        **{
            **ENTRA_TEST_SETTINGS,
            "ENTRA_AUTO_CREATE_USERS": True,
            "ENTRA_SYNC_ROLES": True,
            "ENTRA_DEFAULT_PAIS_CODIGO": "EC",
        }
    )
    def test_jit_creates_operador_with_country_and_download_acta_permissions(self):
        response = self._run_callback_with_claims(
            {
                "oid": "oid-op-co-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "carlos.ruiz@ilsa.la",
                "given_name": "Carlos",
                "family_name": "Ruiz",
                "roles": ["Operador", "Pais_CO"],
            }
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("dashboard-inicio"))

        user = self.User.objects.get(email="carlos.ruiz@ilsa.la")
        self.assertEqual(user.username, "carlos.ruiz")
        self.assertEqual(user.first_name, "Carlos")
        self.assertEqual(user.last_name, "Ruiz")
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.groups.filter(name=GROUP_OPERADOR).exists())
        self.assertTrue(user.has_perm("actas.view_actaentrega"))
        self.assertTrue(user.has_perm("asignaciones.view_asignacion"))
        self.assertTrue(user.has_perm("asignaciones.view_devolucion"))
        self.assertTrue(user.has_perm("activos.change_activo"))
        self.assertTrue(user.has_perm("facturas.download_facturacompra"))
        self.assertFalse(user.has_perm("facturas.delete_facturacompra"))

        perfil = PerfilUsuario.objects.get(user=user)
        self.assertEqual(perfil.entra_oid, "oid-op-co-01")
        self.assertEqual(perfil.pais, self.pais_co)
        self.assertFalse(perfil.es_visor_global)

    @override_settings(
        **{
            **ENTRA_TEST_SETTINGS,
            "ENTRA_AUTO_CREATE_USERS": True,
            "ENTRA_SYNC_ROLES": True,
        }
    )
    def test_jit_creates_visor_global_readonly_without_write_permissions(self):
        response = self._run_callback_with_claims(
            {
                "oid": "oid-visor-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "gerencia@ilsa.la",
                "name": "Laura Gomez",
                "roles": ["VisorGlobal"],
            }
        )
        self.assertEqual(response.status_code, 302)

        user = self.User.objects.get(email="gerencia@ilsa.la")
        self.assertEqual(user.first_name, "Laura")
        self.assertEqual(user.last_name, "Gomez")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.groups.filter(name=GROUP_VISOR_GLOBAL).exists())
        self.assertTrue(user.has_perm("actas.view_actaentrega"))
        self.assertTrue(user.has_perm("facturas.view_facturacompra"))
        self.assertTrue(user.has_perm("proveedores.view_proveedor"))
        self.assertFalse(user.has_perm("activos.change_activo"))
        self.assertFalse(user.has_perm("facturas.add_facturacompra"))

        perfil = PerfilUsuario.objects.get(user=user)
        self.assertTrue(perfil.es_visor_global)
        self.assertIsNone(perfil.pais)

    @override_settings(
        **{
            **ENTRA_TEST_SETTINGS,
            "ENTRA_AUTO_CREATE_USERS": True,
            "ENTRA_SYNC_ROLES": True,
        }
    )
    def test_visor_global_overrides_operador_if_both_roles_assigned(self):
        self._run_callback_with_claims(
            {
                "oid": "oid-conflict-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "mixto@ilsa.la",
                "roles": ["Operador", "Pais_EC", "VisorGlobal"],
            }
        )
        user = self.User.objects.get(email="mixto@ilsa.la")
        perfil = PerfilUsuario.objects.get(user=user)
        self.assertTrue(perfil.es_visor_global)
        self.assertIsNone(perfil.pais)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertFalse(user.has_perm("activos.change_activo"))

    @override_settings(
        **{
            **ENTRA_TEST_SETTINGS,
            "ENTRA_AUTO_CREATE_USERS": True,
            "ENTRA_SYNC_ROLES": True,
        }
    )
    def test_jit_supports_combined_roles_and_admin_roles(self):
        self._run_callback_with_claims(
            {
                "oid": "oid-admin-ec-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "admin.ec@ilsa.la",
                "roles": ["Admin_EC"],
            }
        )
        admin_ec = self.User.objects.get(email="admin.ec@ilsa.la")
        self.assertTrue(admin_ec.is_staff)
        self.assertTrue(admin_ec.is_superuser)
        self.assertEqual(admin_ec.perfil.pais, self.pais_ec)
        self.assertFalse(admin_ec.perfil.es_visor_global)

        self._run_callback_with_claims(
            {
                "oid": "oid-admin-global-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "admin.global@ilsa.la",
                "roles": ["Admin"],
            }
        )
        admin_global = self.User.objects.get(email="admin.global@ilsa.la")
        self.assertTrue(admin_global.is_staff)
        self.assertTrue(admin_global.is_superuser)
        self.assertIsNone(admin_global.perfil.pais)

    @override_settings(
        **{
            **ENTRA_TEST_SETTINGS,
            "ENTRA_AUTO_CREATE_USERS": True,
            "ENTRA_SYNC_ROLES": True,
            "ENTRA_DEFAULT_PAIS_CODIGO": "EC",
        }
    )
    def test_jit_without_roles_defaults_to_safe_operador_in_default_country(self):
        self._run_callback_with_claims(
            {
                "oid": "oid-norole-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "nuevo@ilsa.la",
            }
        )
        user = self.User.objects.get(email="nuevo@ilsa.la")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(user.perfil.pais, self.pais_ec)
        self.assertFalse(user.perfil.es_visor_global)
        self.assertTrue(user.has_perm("actas.view_actaentrega"))

    @override_settings(
        **{
            **ENTRA_TEST_SETTINGS,
            "ENTRA_AUTO_CREATE_USERS": True,
            "ENTRA_SYNC_ROLES": True,
        }
    )
    def test_existing_user_syncs_role_changes_and_preserves_privileges_when_roles_empty(self):
        existing = self.User.objects.create_user(
            username="jefe",
            email="jefe@ilsa.la",
            password="secret",
            is_staff=True,
            is_superuser=True,
        )
        PerfilUsuario.objects.create(user=existing, pais=self.pais_ec)

        # Sin claim 'roles' conserva los privilegios actuales del usuario existente
        self._run_callback_with_claims(
            {
                "oid": "oid-jefe-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "jefe@ilsa.la",
            }
        )
        existing.refresh_from_db()
        self.assertTrue(existing.is_superuser)

        # Con claim 'roles' explícito sincroniza al nuevo rol
        self._run_callback_with_claims(
            {
                "oid": "oid-jefe-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "jefe@ilsa.la",
                "roles": ["Operador_CO"],
            }
        )
        existing.refresh_from_db()
        existing.perfil.refresh_from_db()
        self.assertFalse(existing.is_superuser)
        self.assertFalse(existing.is_staff)
        self.assertEqual(existing.perfil.pais, self.pais_co)
        self.assertTrue(existing.groups.filter(name=GROUP_OPERADOR).exists())

    @override_settings(
        **{
            **ENTRA_TEST_SETTINGS,
            "ENTRA_AUTO_CREATE_USERS": True,
            "ENTRA_SYNC_ROLES": True,
        }
    )
    def test_jit_handles_duplicate_username_prefix_cleanly(self):
        self.User.objects.create_user(username="soporte", email="otro@local.test", password="x")
        self._run_callback_with_claims(
            {
                "oid": "oid-soporte-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "soporte@ilsa.la",
                "roles": ["Operador_EC"],
            }
        )
        created = self.User.objects.get(email="soporte@ilsa.la")
        self.assertEqual(created.username, "soporte-2")
