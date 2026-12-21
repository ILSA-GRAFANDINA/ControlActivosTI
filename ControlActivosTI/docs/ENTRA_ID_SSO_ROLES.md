# Microsoft Entra ID: SSO, MFA y Sincronización de Roles

ControlActivosTI integra inicio de sesión corporativo con **Microsoft Entra ID** mediante **OpenID Connect (Authorization Code Flow)** usando `msal==1.39.0` (`apps/accounts/entra.py`).

---

## 1. Flujo de autenticación

1. El usuario abre `/cuentas/login/` y pulsa **Iniciar sesión con Microsoft** (`/cuentas/microsoft/login/`).
2. Django genera un flujo OIDC con MSAL (`scopes=["User.Read"]`), guarda el estado en sesión y redirige a `https://login.microsoftonline.com/<ENTRA_TENANT_ID>`.
3. Microsoft valida credenciales corporativas y MFA (según las directivas de acceso condicional del tenant) y devuelve el código al callback `/cuentas/microsoft/callback/`.
4. Django valida:
   - Que el `tid` del token coincida exactamente con `ENTRA_TENANT_ID`.
   - Si `ENTRA_REQUIRE_MFA_CLAIM=True`, que el claim `amr` contenga `"mfa"`.
5. Se resuelve la cuenta local de Django en este orden:
   1. Por `PerfilUsuario.entra_oid` (identificador inmutable `oid` de Microsoft).
   2. Por coincidencia única de `email` (`email`, `preferred_username` o `upn`).
   3. Por coincidencia única de `username`.
   4. Si no existe y `ENTRA_AUTO_CREATE_USERS=True`, se crea automáticamente (aprovisionamiento JIT) con contraseña local deshabilitada (`set_unusable_password()`).
6. Si es un usuario nuevo o `ENTRA_SYNC_ROLES=True`, se sincronizan nombre, correo, grupo de permisos y país a partir del claim `roles` del ID token.

---

## 2. Configuración en el portal de Microsoft Entra ID

### Paso A: Registro de aplicación
1. Ir a **Entra ID → Registros de aplicaciones → Nuevo registro**.
2. Nombre sugerido: `ControlActivosTI-Prod` (o `ControlActivosTI-Dev` en pruebas).
3. Tipos de cuenta admitidos: **Solo cuentas de este directorio organizativo (Inquilino único)**.
4. **URI de redirección (Web)**:
   - Local: `http://localhost:8000/cuentas/microsoft/callback/` *(usar `localhost`, no `127.0.0.1`)*
   - Producción: `https://<tu-dominio>/cuentas/microsoft/callback/`
5. Copiar **Id. de aplicación (cliente)** (`ENTRA_CLIENT_ID`) e **Id. de directorio (inquilino)** (`ENTRA_TENANT_ID`).

### Paso B: Secreto de cliente
1. Ir a **Certificados y secretos → Secreto de cliente → Nuevo secreto de cliente**.
2. Copiar inmediatamente el **Valor** (no el Id. del secreto) en `ENTRA_CLIENT_SECRET`.
3. Registrar la fecha de vencimiento en el calendario de TI para rotarlo antes de que expire.

### Paso C: Permisos de API y consentimiento de administrador
1. Ir a **Permisos de API**.
2. Verificar que exista **Microsoft Graph → Delegated → `User.Read`**.
3. Pulsar **Conceder consentimiento de administrador para \<Organización\>** para evitar el bloqueo *"Se necesita la aprobación del administrador"* al primer ingreso de cada usuario.

### Paso D: Restringir acceso solo a usuarios asignados
1. Ir a **Aplicaciones empresariales → \<Tu aplicación\> → Propiedades**.
2. Marcar **¿Se requiere asignación? = Sí** y guardar.
3. En **Usuarios y grupos**, asignar únicamente a las personas o grupos autorizados junto con su App Role.

---

## 3. Roles de aplicación (App Roles) soportados

Crear los roles en **Registros de aplicaciones → Roles de aplicación → Crear rol de aplicación** (Tipo de miembros permitidos: **Usuarios/Grupos**).

El parser (`_parse_entra_roles` en `apps/accounts/entra.py`) acepta **roles combinados** (recomendado cuando se asigna un solo rol por usuario en Entra ID) o **roles separados**:

| Valor en Entra ID | Rol resultante en Django | Grupo Django | `is_staff` | `is_superuser` | País en `PerfilUsuario` |
|---|---|---|---|---|---|
| `Admin` o `Admin_Global` | Administrador Global | — | `True` | `True` | `None` (acceso total EC + PE) |
| `Admin_EC` | Administrador Ecuador | `Entra_AdminPais` | `True` | `False` | `EC` (Ecuador) |
| `Admin_PE` | Administrador Perú | `Entra_AdminPais` | `True` | `False` | `PE` (Perú) |
| `Operador_EC` | Operador Ecuador | `Entra_Operador` | `False` | `False` | `EC` (Ecuador) |
| `Operador_PE` | Operador Perú | `Entra_Operador` | `False` | `False` | `PE` (Perú) |

> **Nota sobre roles separados:** también se admiten combinaciones como `["Admin", "Pais_EC"]` o `["Operador", "Pais_PE"]`. Si un usuario entra sin país en el rol, se usa `ENTRA_DEFAULT_PAIS_CODIGO` (por defecto `EC`).

### ¿Qué puede hacer cada rol?
- **Admin Global (`Admin`)**: acceso total a Ecuador y Perú, consola `/admin/` y `/admin2/`, configuración de usuarios/perfiles y acceso automático a la pestaña **Visor global**.
- **Admin de País (`Admin_EC` / `Admin_PE`)**: administra activos, colaboradores, asignaciones, devoluciones, actas, proveedores, facturas, depreciación, agente GLPI, importación masiva y catálogos de **su país únicamente** (tanto en la app como en `/admin/` y `/admin2/`).
- **Operador de País (`Operador_EC` / `Operador_PE`)**: operación diaria en su país (ver/crear/editar activos, proveedores, facturas, asignaciones, devoluciones, descarga de actas, etiquetas QR e importación masiva). No tiene acceso a `/admin/`.

### Gestión del permiso **Visor global**
El permiso de **Visor global** (`PerfilUsuario.es_visor_global`) **no se gestiona desde Entra ID**, sino exclusivamente desde Django por un **Admin Global** (`/admin/accounts/perfilusuario/`):
- Si un `Admin_<PAIS>` u `Operador_<PAIS>` recibe `es_visor_global=True`, mantiene su operación diaria aislada a su país y además se le habilita la pestaña **Visor global** (`/dashboard/visor-global/`) en solo lectura consolidada.
- Si un usuario tiene `es_visor_global=True` y `pais=None` (sin ser superuser), queda como **Visor global puro** de solo lectura y las acciones de escritura/importación responden `403`.

---

## 4. Variables de entorno (`.env`)

| Variable | Valor recomendado (Prod) | Descripción |
|---|---|---|
| `ENTRA_ENABLED` | `True` | Habilita el botón y endpoints de inicio de sesión con Microsoft. |
| `ENTRA_LOCAL_LOGIN_ENABLED` | `True` (o `False` para SSO estricto) | Muestra u oculta el formulario clásico de usuario/contraseña en `/cuentas/login/`. |
| `ENTRA_TENANT_ID` | `<GUID del tenant>` | Id. de directorio (inquilino) de Entra ID. |
| `ENTRA_CLIENT_ID` | `<GUID de la app>` | Id. de aplicación (cliente) registrada. |
| `ENTRA_CLIENT_SECRET` | `<secreto vigente>` | Valor del secreto de cliente. |
| `ENTRA_REDIRECT_URI` | `https://<dominio>/cuentas/microsoft/callback/` | Debe coincidir carácter por carácter con el registrado en Entra ID. |
| `ENTRA_REQUIRE_MFA_CLAIM` | `True` (si el tenant exige MFA) | Exige `"mfa"` en el claim `amr` del ID token. |
| `ENTRA_AUTO_CREATE_USERS` | `True` | Crea usuarios automáticamente al primer login (JIT). |
| `ENTRA_SYNC_ROLES` | `True` | Sincroniza rol, permisos y país en cada inicio de sesión. |
| `ENTRA_DEFAULT_PAIS_CODIGO` | `EC` | País por defecto si un rol no especifica código de país. |

---

## 5. Errores frecuentes y solución

- **`AADSTS50011: The redirect URI ... does not match`**: la URL en `ENTRA_REDIRECT_URI` (o el host desde el que abriste la app) no coincide exactamente con las URIs configuradas en **Entra ID → Autenticación**. En local usa siempre `http://localhost:8000` (no `127.0.0.1`).
- **`Se necesita la aprobación del administrador`**: falta pulsar **Conceder consentimiento de administrador** en **Permisos de API** para `User.Read`.
- **Login exitoso pero vuelve al formulario de login**: revisar `logs/application.log` (logger `controlactivos`). Causas típicas: `ENTRA_AUTO_CREATE_USERS=False` para un usuario que aún no existe en Django, o cuenta inactiva (`is_active=False`).
- **Rotación del secreto (`ENTRA_CLIENT_SECRET`)**: crear un nuevo secreto en Entra ID antes del vencimiento, actualizar `.env`, reiniciar el servicio web y luego eliminar el secreto vencido.
