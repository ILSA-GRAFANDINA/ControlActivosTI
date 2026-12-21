# Importación Masiva por Excel y Códigos QR

Esta guía documenta los dos módulos orientados a acelerar el levantamiento inicial del inventario y la consulta/auditoría física en campo.

---

## Parte 1: Importación Masiva por Excel (`/importacion/`)

Implementada en `apps/importacion/` (sin tablas propias; persiste directamente en los modelos oficiales validando todas las reglas de negocio).

### 1.1 Pestañas disponibles (en orden recomendado)

| Orden | Pestaña | Ruta | Permiso requerido | Reglas clave |
|---|---|---|---|---|
| 1 | **Colaboradores** | `/importacion/colaboradores/` | Usuario operativo (no visor global puro) | Valida cédula única (`10` dígitos EC) o DNI único (`8` dígitos PE); permite correos corporativos compartidos; valida que `Centro de costo` pertenezca a la `Empresa` seleccionada. |
| 2 | **Activos Tangibles** | `/importacion/activos-tangibles/` | `activos.add_activo` | Exige `Ubicación física *` del país; si `Modalidad tenencia = ARRENDADO` exige `Proveedor propietario`; valida unicidad de `Código SAP`; `Incluir depreciación = Sí` por defecto. |
| 3 | **Activos Intangibles** | `/importacion/activos-intangibles/` | `activos.add_activo` | Sin ubicación física ni campos de hardware; valida `Fecha de vencimiento >= Fecha de compra`; `Incluir depreciación = No` por defecto. |

### 1.2 Flujo en 3 pasos

1. **Descargar plantilla oficial (`.xlsx`)**:
   - Endpoint: `GET /importacion/<tipo>/plantilla/` (Admin Global puede pasar `?pais=<id>`).
   - Incluye hoja principal con encabezados obligatorios resaltados, formato **Texto (`@`)** en columnas de cédula/DNI, serie, código SAP y CECO para preservar ceros a la izquierda.
   - Incluye hoja oculta **`_Catalogos`** con listas desplegables precargadas **exclusivamente con catálogos activos del país destino**.
   - Incluye hoja **`Instrucciones`** con moneda, longitud de documento y ejemplos del país.
2. **Subir archivo y previsualizar (Dry-Run)**:
   - Endpoint: `POST /importacion/<tipo>/`.
   - Límites: solo `.xlsx`, máximo **5 MB** y hasta **1000 filas** por carga.
   - Valida **todas las filas sin escribir nada en base de datos**, mostrando KPIs (total, válidas, con error) y una tabla fila por fila con el error exacto (`Fila X: ...`).
   - Si existe al menos 1 error, la confirmación permanece bloqueada hasta corregir y volver a subir el archivo.
3. **Confirmar importación (guardado atómico)**:
   - Endpoint: `POST /importacion/<tipo>/confirmar/` protegido con token de sesión de un solo uso vinculado al `slug` y al `pais_id`.
   - Ejecuta todas las inserciones dentro de `transaction.atomic()`: si ocurriera un conflicto concurrente durante el guardado, se revierte **toda** la carga (cero registros parciales).
   - Registra un único evento resumen en `RegistroAuditoria` (`entidad="ImportacionMasiva"`, `accion="migrar"`).

### 1.3 Control de acceso multi-país
- **`Admin_EC` / `Admin_PE` / `Operador_*`**: el país destino se toma siempre de `get_user_pais(request.user)` y no puede ser alterado por parámetros GET/POST.
- **`Admin` Global**: dispone de un selector de **País destino** (`Ecuador` / `Perú`) para descargar plantillas y cargar archivos de cualquiera de los países.
- **`Visor global` puro**: bloqueado automáticamente (`403 Forbidden`) y el enlace **Importación masiva** se oculta del menú lateral.

---

## Parte 2: Códigos QR y Etiquetas de Activos

Implementada en `apps/activos/qr_services.py` y `apps/activos/views.py` usando `qrcode==8.3`.

### 2.1 Rutas disponibles

| Ruta | Descripción |
|---|---|
| `/activos/<pk>/qr/` | Devuelve la imagen del código QR (`?formato=svg` por defecto o `?formato=png` para descarga). |
| `/activos/<pk>/qr/etiqueta/` | Vista individual lista para imprimir etiqueta adhesiva (código del activo, tipo, marca/modelo, serie y QR). |
| `/activos/qr/etiquetas/` | Impresión masiva de etiquetas QR aplicando los filtros activos del listado de activos o una selección manual. |
| `/activos/<pk>/` | Ficha del activo a la que redirige el QR al escanearse desde cualquier teléfono o lector. |

### 2.2 Variable crítica: `SITE_BASE_URL`

Al generar un código QR, `build_activo_qr_url()` construye la URL codificada usando:
1. `SITE_BASE_URL` si está definida en `.env` (ej. `https://activos.ilsa.la`).
2. Como respaldo en local, el host de la petición actual (`request.build_absolute_uri(...)`).

> **Importante antes de imprimir etiquetas físicas definitivas:** configura `SITE_BASE_URL` con el dominio HTTPS permanente de producción. Si se imprimen etiquetas con una URL temporal (`localhost`, IP interna o ngrok), dejarán de funcionar cuando cambie la dirección.

### 2.3 Escaneo desde celular y protección entre países
- Al escanear el QR desde un teléfono, el navegador abre `/activos/<pk>/`.
- Si el usuario no tiene sesión iniciada, Django lo envía a `/cuentas/login/` (compatible con Microsoft Entra ID + MFA) y al autenticarse lo redirige automáticamente a la ficha del activo (`?next=`).
- Si un usuario de **Perú** escanea físicamente un equipo perteneciente a **Ecuador** (o viceversa), en lugar de un 404 técnico el sistema muestra la vista amigable `templates/activos/otro_pais.html` indicando a qué país pertenece el activo para contactar al equipo TI correspondiente.
