# Arquitectura Multi-País (Ecuador / Perú) y Visor Global

ControlActivosTI opera bajo un modelo **single-database multi-país**: una sola instancia y base de datos PostgreSQL atiende simultáneamente a **Ecuador (`EC`)** y **Perú (`PE`)** con aislamiento operativo estricto por país y visibilidad consolidada controlada.

---

## 1. Modelo de País y reglas locales

La entidad maestra `apps.catalogos.models.Pais` almacena la configuración parametrizable de cada operación:

| Campo | Ecuador (`EC`) | Perú (`PE`) | Uso en el sistema |
|---|---|---|---|
| `codigo` | `EC` | `PE` | Matching de App Roles Entra ID, sufijos TAG de GLPI-Agent y nombres de plantillas Excel |
| `moneda_codigo` | `USD` | `PEN` | Etiquetado de reportes y plantillas |
| `moneda_simbolo` | `$` | `S/` | Formato de valores monetarios |
| `longitud_documento_persona` | `10` | `8` | Validación de cédula (EC) o DNI (PE) en `Colaborador.clean()` e importación Excel |
| `longitud_ruc` | `13` | `11` | Validación de RUC en proveedores |
| `vida_util_meses` | `36` | `48` | Vida útil por defecto en depreciación lineal |

---

## 2. Reglas de aislamiento por país

El alcance del usuario se resuelve en `apps/accounts/scope.py` mediante `get_user_pais(user)`:
- Si `PerfilUsuario.pais` está asignado → el usuario opera estrictamente dentro de ese país.
- Si `user.is_superuser=True` y `PerfilUsuario.pais=None` → es **Admin Global** (ve todos los países).
- Si `PerfilUsuario.es_visor_global=True` y `PerfilUsuario.pais=None` (no superuser) → es **Visor global puro** (solo lectura sobre todos los países).

### Dónde se aplica el aislamiento

| Capa / Módulo | Cómo se aísla el país |
|---|---|
| **Vistas operativas** (`activos`, `colaboradores`, `asignaciones`, `proveedores`, `facturas`, `depreciacion`) | `PaisScopeMixin` / `filter_by_pais()` filtra querysets por `empresa__pais` o `pais_operacion`. Al crear un activo desde un usuario de país, solo se muestran empresas, ubicaciones físicas y proveedores de su país. |
| **Detalle de activo (QR / enlace directo)** | Si un usuario de un país intenta abrir `/activos/<pk>/` perteneciente a otro país, no se muestra un error 404 genérico sino la pantalla amigable `templates/activos/otro_pais.html` indicando el país propietario del equipo. |
| **Backoffice `/admin/`** | `PaisScopeAdminMixin` restringe listado, creación, edición y eliminación en catálogos (`Empresa`, `Area`, `Ubicacion`, `UbicacionFisicaActivo`, `CentroCosto`, `DepartamentoEmpresa`) y entidades operativas al país del `Admin_<PAIS>`. |
| **Consola `/admin2/`** | Los listados y formularios de catálogos de país fijan automáticamente el país del usuario y bloquean la modificación de registros de otro país. |
| **Agente GLPI (`/agente/`)** | `filter_equipos_agente_by_pais()` aísla los equipos reportados usando el país de su activo vinculado o, si aún no está vinculado, el sufijo del `TAG` (`-EC`, `-PE`). |
| **Importación masiva (`/importacion/`)** | Para usuarios de país, el país se infiere del perfil y **no puede alterarse** por query string ni POST. Las plantillas `.xlsx` solo incluyen catálogos del país del usuario. |

---

## 3. Reglas de negocio relevantes

- **Correos corporativos compartidos en colaboradores**: `Colaborador.correo_corporativo` **permite duplicados** (migración `colaboradores.0006`) porque existen puestos operativos que comparten buzón. La unicidad personal se controla únicamente por `cedula` / DNI.
- **Activos tangibles vs. intangibles**:
  - **Tangibles**: requieren `ubicacion_fisica` (del país), soportan hardware/código SAP y tienen `incluir_en_depreciacion=True` por defecto.
  - **Intangibles**: omiten ubicación física y hardware, admiten `fecha_vencimiento >= fecha_compra` y tienen `incluir_en_depreciacion=False` por defecto.
- **Empresas y activos sin país**: cada empresa debe pertenecer a un `Pais` activo y cada activo debe quedar asociado a una `Empresa` de su país para garantizar el aislamiento total en listados, asignaciones y reportes.

---

## 4. Visor Global (`/dashboard/visor-global/`)

El **Visor global** ofrece un tablero consolidado multi-país en modo solo lectura:

- **Quién puede acceder** (`can_access_global_viewer(user)`):
  - Todo **Admin Global** (`is_superuser=True`) tiene acceso automático.
  - Cualquier usuario de país (`Admin_<PAIS>` u `Operador_<PAIS>`) al que un Admin Global le active `es_visor_global=True` en su `PerfilUsuario` desde `/admin/`.
- **Comportamiento en la barra lateral**:
  - Cuando un usuario de país tiene habilitado `es_visor_global=True`, conserva su **Dashboard** de país y aparece la pestaña adicional **Visor global** en el menú.
  - Cuando un usuario es **Visor global puro** (`es_visor_global=True`, `pais=None`, no superuser), `ReadOnlyGlobalGuardMixin` bloquea con `403` cualquier vista de creación, edición, eliminación o importación masiva y oculta del menú los apartados operativos de configuración/importación.
