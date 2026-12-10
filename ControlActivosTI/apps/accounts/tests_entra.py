from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.test.utils import override_settings
from django.urls import reverse

from apps.accounts.entra import (
    GROUP_ADMIN_PAIS,
    GROUP_OPERADOR,
    SESSION_FLOW_KEY,
    SESSION_NEXT_KEY,
)
from apps.accounts.models import PerfilUsuario
from apps.catalogos.models import Empresa, Pais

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
    def test_entra_sync_preserves_visor_global_assigned_by_admin_global(self):
        self._run_callback_with_claims(
            {
                "oid": "oid-op-visor-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "operador.visor@ilsa.la",
                "roles": ["Operador_EC"],
            }
        )
        user = self.User.objects.get(email="operador.visor@ilsa.la")
        perfil = PerfilUsuario.objects.get(user=user)
        self.assertFalse(perfil.es_visor_global)

        # El Admin Global habilita Visor global en Django Admin
        perfil.es_visor_global = True
        perfil.save(update_fields=["es_visor_global"])

        # Al volver a iniciar sesión con Entra ID se conserva es_visor_global=True y su país EC
        self._run_callback_with_claims(
            {
                "oid": "oid-op-visor-01",
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": "operador.visor@ilsa.la",
                "roles": ["Operador_EC"],
            }
        )
        perfil.refresh_from_db()
        self.assertTrue(perfil.es_visor_global)
        self.assertEqual(perfil.pais, self.pais_ec)
        self.assertTrue(user.has_perm("activos.change_activo"))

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
        self.assertFalse(admin_ec.is_superuser)
        self.assertTrue(admin_ec.groups.filter(name=GROUP_ADMIN_PAIS).exists())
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


class AdminPaisIsolationTests(TestCase):
    def setUp(self):
        self.User = get_user_model()
        self.pais_ec, _ = Pais.objects.get_or_create(
            codigo="EC",
            defaults={"nombre": "Ecuador", "longitud_documento_persona": 10},
        )
        self.pais_pe, _ = Pais.objects.get_or_create(
            codigo="PE",
            defaults={"nombre": "Perú", "longitud_documento_persona": 8},
        )
        self.empresa_ec = Empresa.objects.create(nombre="ILSA Ecuador", pais=self.pais_ec)
        self.empresa_pe = Empresa.objects.create(nombre="ILSA Peru", pais=self.pais_pe)

    def _login_entra_user(self, oid, email, roles):
        mock_app = MagicMock()
        mock_app.acquire_token_by_auth_code_flow.return_value = {
            "id_token_claims": {
                "oid": oid,
                "tid": ENTRA_TEST_SETTINGS["ENTRA_TENANT_ID"],
                "preferred_username": email,
                "roles": roles,
            }
        }
        session = self.client.session
        session[SESSION_FLOW_KEY] = {"state": f"state-{oid}"}
        session.save()

        with override_settings(
            **{
                **ENTRA_TEST_SETTINGS,
                "ENTRA_AUTO_CREATE_USERS": True,
                "ENTRA_SYNC_ROLES": True,
            }
        ):
            with patch("apps.accounts.entra.build_msal_app", return_value=mock_app):
                resp = self.client.get(
                    f"{reverse('accounts:microsoft-callback')}?code=abc&state=state-{oid}"
                )
        self.assertEqual(resp.status_code, 302)
        return self.User.objects.get(email=email)

    def _assert_country_admin_isolation(
        self,
        *,
        oid,
        email,
        role,
        own_pais,
        other_pais,
        own_empresa,
        other_empresa,
        new_admin_name,
        new_admin2_name,
    ):
        user = self._login_entra_user(oid, email, [role])
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(user.perfil.pais, own_pais)
        self.assertTrue(user.groups.filter(name=GROUP_ADMIN_PAIS).exists())

        # 1. En /admin/catalogos/empresa/ solo ve empresas de su país
        changelist = self.client.get(reverse("admin:catalogos_empresa_changelist"))
        self.assertEqual(changelist.status_code, 200)
        self.assertContains(changelist, own_empresa.nombre)
        self.assertNotContains(changelist, other_empresa.nombre)

        # 2. Al agregar empresa en /admin/, el selector de país solo muestra su propio país
        add_url = reverse("admin:catalogos_empresa_add")
        add_get = self.client.get(add_url)
        self.assertEqual(add_get.status_code, 200)
        pais_choices = list(add_get.context["adminform"].form.fields["pais"].queryset)
        self.assertEqual(pais_choices, [own_pais])

        # 3. Intentar crear con el país ajeno es rechazado por validación del formulario
        bad_post = self.client.post(
            add_url,
            {"nombre": "Intento Ajeno", "pais": other_pais.pk, "activo": "on"},
        )
        self.assertEqual(bad_post.status_code, 200)
        self.assertFalse(Empresa.objects.filter(nombre="Intento Ajeno").exists())

        # 4. Crear empresa para su país funciona y queda asignada a su país
        ok_post = self.client.post(
            add_url,
            {"nombre": new_admin_name, "pais": own_pais.pk, "activo": "on"},
        )
        self.assertEqual(ok_post.status_code, 302)
        created_admin = Empresa.objects.get(nombre=new_admin_name)
        self.assertEqual(created_admin.pais, own_pais)

        # 5. No puede ver/editar ni eliminar una empresa del otro país por URL directa
        other_change = self.client.get(
            reverse("admin:catalogos_empresa_change", args=[other_empresa.pk])
        )
        self.assertIn(other_change.status_code, (302, 403, 404))
        other_delete = self.client.post(
            reverse("admin:catalogos_empresa_delete", args=[other_empresa.pk]),
            {"post": "yes"},
        )
        self.assertIn(other_delete.status_code, (302, 403, 404))
        self.assertTrue(Empresa.objects.filter(pk=other_empresa.pk).exists())

        # 6. Sí puede eliminar una empresa de su propio país
        own_delete = self.client.post(
            reverse("admin:catalogos_empresa_delete", args=[created_admin.pk]),
            {"post": "yes"},
        )
        self.assertEqual(own_delete.status_code, 302)
        self.assertFalse(Empresa.objects.filter(pk=created_admin.pk).exists())

        # 7. No puede acceder a PerfilUsuario ni modificar Países para cambiarse de país
        self.assertEqual(
            self.client.get(reverse("admin:accounts_perfilusuario_changelist")).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse("admin:catalogos_pais_add")).status_code, 403
        )

        # 8. En /admin2/catalogos/empresas/ también solo ve, crea y edita en su país
        admin2_list = self.client.get(reverse("admin2-catalogo-lista", args=["empresas"]))
        self.assertEqual(admin2_list.status_code, 200)
        self.assertContains(admin2_list, own_empresa.nombre)
        self.assertNotContains(admin2_list, other_empresa.nombre)

        admin2_create = self.client.post(
            reverse("admin2-catalogo-crear", args=["empresas"]),
            {"nombre": new_admin2_name, "descripcion": "Prueba", "activo": "on"},
        )
        self.assertEqual(admin2_create.status_code, 302)
        created_admin2 = Empresa.objects.get(nombre=new_admin2_name)
        self.assertEqual(created_admin2.pais, own_pais)

        admin2_other_edit = self.client.get(
            reverse("admin2-catalogo-editar", args=["empresas", other_empresa.pk])
        )
        self.assertEqual(admin2_other_edit.status_code, 404)

    def test_admin_pe_is_strictly_isolated_to_peru_in_admin_and_admin2(self):
        self._assert_country_admin_isolation(
            oid="oid-admin-pe-iso",
            email="admin.pe@ilsa.la",
            role="Admin_PE",
            own_pais=self.pais_pe,
            other_pais=self.pais_ec,
            own_empresa=self.empresa_pe,
            other_empresa=self.empresa_ec,
            new_admin_name="Nueva Empresa Peru Admin",
            new_admin2_name="Nueva Empresa Peru Admin2",
        )

    def test_admin_ec_is_strictly_isolated_to_ecuador_in_admin_and_admin2(self):
        self._assert_country_admin_isolation(
            oid="oid-admin-ec-iso",
            email="admin.ec@ilsa.la",
            role="Admin_EC",
            own_pais=self.pais_ec,
            other_pais=self.pais_pe,
            own_empresa=self.empresa_ec,
            other_empresa=self.empresa_pe,
            new_admin_name="Nueva Empresa Ecuador Admin",
            new_admin2_name="Nueva Empresa Ecuador Admin2",
        )

    def test_admin_global_can_see_and_manage_both_countries_in_admin(self):
        user = self._login_entra_user("oid-admin-glob-iso", "admin.global@ilsa.la", ["Admin"])
        self.assertTrue(user.is_superuser)
        self.assertIsNone(user.perfil.pais)

        changelist = self.client.get(reverse("admin:catalogos_empresa_changelist"))
        self.assertEqual(changelist.status_code, 200)
        self.assertContains(changelist, self.empresa_ec.nombre)
        self.assertContains(changelist, self.empresa_pe.nombre)

        add_get = self.client.get(reverse("admin:catalogos_empresa_add"))
        pais_choices = list(add_get.context["adminform"].form.fields["pais"].queryset)
        self.assertIn(self.pais_ec, pais_choices)
        self.assertIn(self.pais_pe, pais_choices)

        # Admin Global tiene acceso automático a la pestaña Visor global
        dash_resp = self.client.get(reverse("dashboard-inicio"))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, reverse("dashboard-visor-global"))

        visor_resp = self.client.get(reverse("dashboard-visor-global"))
        self.assertEqual(visor_resp.status_code, 200)
        self.assertTemplateUsed(visor_resp, "dashboard/inicio_global.html")
        self.assertContains(visor_resp, "ILSA Ecuador")
        self.assertContains(visor_resp, "ILSA Peru")

    def test_visor_global_tab_adds_readonly_global_view_without_breaking_country_scope(self):
        admin_pe = self._login_entra_user("oid-pe-tab", "admin.pe.tab@ilsa.la", ["Admin_PE"])

        # Sin es_visor_global: no ve la pestaña ni puede acceder a /dashboard/visor-global/
        dash_before = self.client.get(reverse("dashboard-inicio"))
        self.assertEqual(dash_before.status_code, 200)
        self.assertNotContains(dash_before, reverse("dashboard-visor-global"))
        self.assertEqual(self.client.get(reverse("dashboard-visor-global")).status_code, 403)

        # El Admin Global le activa es_visor_global en su perfil
        admin_pe.perfil.es_visor_global = True
        admin_pe.perfil.save(update_fields=["es_visor_global"])

        # 1. En /dashboard/ conserva su dashboard de Perú y ahora ve la pestaña Visor global
        dash_after = self.client.get(reverse("dashboard-inicio"))
        self.assertEqual(dash_after.status_code, 200)
        self.assertTemplateUsed(dash_after, "dashboard/inicio.html")
        self.assertContains(dash_after, reverse("dashboard-visor-global"))
        self.assertContains(dash_after, "Visor global")

        # 2. En /dashboard/visor-global/ ve KPIs consolidados de Ecuador y Perú
        visor_resp = self.client.get(reverse("dashboard-visor-global"))
        self.assertEqual(visor_resp.status_code, 200)
        self.assertTemplateUsed(visor_resp, "dashboard/inicio_global.html")
        self.assertContains(visor_resp, "ILSA Ecuador")
        self.assertContains(visor_resp, "ILSA Peru")

        # 3. Conserva intactos sus permisos de escritura en Perú y su aislamiento respecto a Ecuador
        changelist = self.client.get(reverse("admin:catalogos_empresa_changelist"))
        self.assertEqual(changelist.status_code, 200)
        self.assertContains(changelist, self.empresa_pe.nombre)
        self.assertNotContains(changelist, self.empresa_ec.nombre)

        create_pe = self.client.post(
            reverse("admin:catalogos_empresa_add"),
            {"nombre": "Empresa Peru Con Visor", "pais": self.pais_pe.pk, "activo": "on"},
        )
        self.assertEqual(create_pe.status_code, 302)
        self.assertTrue(
            Empresa.objects.filter(nombre="Empresa Peru Con Visor", pais=self.pais_pe).exists()
        )
