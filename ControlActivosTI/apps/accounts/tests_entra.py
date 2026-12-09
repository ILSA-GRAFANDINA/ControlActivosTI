from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse

from apps.accounts.entra import SESSION_FLOW_KEY, SESSION_NEXT_KEY
from apps.accounts.models import PerfilUsuario

ENTRA_TEST_SETTINGS = {
    "ENTRA_ENABLED": True,
    "ENTRA_LOCAL_LOGIN_ENABLED": True,
    "ENTRA_TENANT_ID": "11111111-2222-3333-4444-555555555555",
    "ENTRA_CLIENT_ID": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    "ENTRA_CLIENT_SECRET": "test-client-secret",
    "ENTRA_REDIRECT_URI": "http://127.0.0.1:8000/cuentas/microsoft/callback/",
    "ENTRA_REQUIRE_MFA_CLAIM": False,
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
