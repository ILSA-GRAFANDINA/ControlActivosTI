# Checklist de Paso a Producción / Nube (HTTPS)

Lista de verificación completa para migrar ControlActivosTI desde entorno local/pruebas (incluyendo pruebas con ngrok) hacia el servidor definitivo en la nube con **HTTPS**, **Microsoft Entra ID**, **GLPI-Agent** y **etiquetas QR**.

---

## 1. Dominio, TLS/HTTPS y proxy inverso

- [ ] Registro DNS corporativo apuntando al servidor (ej. `activos.ilsa.la`).
- [ ] Certificado SSL/TLS válido configurado en Apache2 / Nginx / Load Balancer (puerto `443` abierto; puerto `80` redirigiendo a `443`).
- [ ] Proxy inverso reenviando cabeceras `X-Forwarded-Proto: https` y `X-Forwarded-Host` hacia Gunicorn/Waitress (`127.0.0.1:8000`).
- [ ] Puertos `8000` (WSGI) y `5432` (PostgreSQL) cerrados al exterior (solo `127.0.0.1`).
- [ ] `/media/` reenviado a Django (no servido directamente por Apache) y `PRIVATE_MEDIA_ROOT` fuera del árbol público.

---

## 2. Variables de entorno (`.env` de producción)

Verificar que `.env` **no** esté versionado con secretos en Git y tenga configurados estos valores:

- [ ] `APP_ENV=production`
- [ ] `DEBUG=False`
- [ ] `SECRET_KEY=<clave aleatoria larga generada para producción>`
- [ ] `ENABLE_HTTPS=True` *(activa `SECURE_SSL_REDIRECT`, cookies `Secure` y `HSTS`)*
- [ ] `ALLOWED_HOSTS=activos.ilsa.la` *(sin comodines innecesarios ni dominios ngrok)*
- [ ] `CSRF_TRUSTED_ORIGINS=https://activos.ilsa.la`
- [ ] `SITE_BASE_URL=https://activos.ilsa.la` *(obligatorio antes de imprimir etiquetas QR)*
- [ ] `DB_NAME`, `DB_USER` (sin `SUPERUSER`/`CREATEDB`), `DB_PASSWORD`, `DB_HOST`, `DB_PORT`
- [ ] `STATIC_ROOT`, `MEDIA_ROOT`, `PRIVATE_MEDIA_ROOT`, `LOG_DIR` con permisos correctos para el usuario de servicio.

---

## 3. Microsoft Entra ID (SSO + MFA + Roles)

- [ ] En **Entra ID → Registros de aplicaciones → Autenticación**, agregar la URI definitiva:
  `https://activos.ilsa.la/cuentas/microsoft/callback/`
  *(y retirar URLs temporales de `ngrok` cuando terminen las pruebas).*
- [ ] En `.env` de producción actualizar:
  - `ENTRA_ENABLED=True`
  - `ENTRA_REDIRECT_URI=https://activos.ilsa.la/cuentas/microsoft/callback/`
  - `ENTRA_AUTO_CREATE_USERS=True`
  - `ENTRA_SYNC_ROLES=True`
  - `ENTRA_REQUIRE_MFA_CLAIM=True` *(si el tenant aplica política de MFA obligatorio)*
  - `ENTRA_LOCAL_LOGIN_ENABLED=True` *(o `False` si gerencia aprueba SSO exclusivo; mantener siempre al menos un superusuario de respaldo).*
- [ ] Confirmar **Conceder consentimiento de administrador** en `User.Read`.
- [ ] Confirmar **¿Se requiere asignación? = Sí** en *Aplicaciones empresariales* y validar los App Roles asignados (`Admin`, `Admin_EC`, `Admin_PE`, `Operador_EC`, `Operador_PE`).
- [ ] Anotar fecha de expiración del `ENTRA_CLIENT_SECRET` para rotación preventiva.

---

## 4. Agente GLPI (instaladores por país)

- [ ] Configurar `GLPI_AGENT_USERNAME` y una `GLPI_AGENT_PASSWORD` segura en `.env`.
- [ ] Actualizar la variable `SERVER` en los instaladores `.bat` de **Ecuador (`TAG=ILSA-EC`)** y **Perú (`TAG=CARTAVIO-PE`)** hacia:
  `https://activos.ilsa.la/api/agente/`
- [ ] Confirmar que los scripts incluyan `--no-category=process,slot` (`NO_CATEGORY="process,slot"`).
- [ ] Validar `GET https://activos.ilsa.la/api/agente/` (debe devolver HTTP `200` y JSON `"status": "ok"`).

---

## 5. Pre-despliegue y base de datos

```bash
# 1. Respaldo previo obligatorio
pg_dump -Fc -d controlactivos > /opt/controlactivosti/backups/pre_release_$(date +%Y%m%d_%H%M%S).dump

# 2. Instalar dependencias actualizadas (incluye msal, qrcode, openpyxl, pypdf, python-docx)
pip install -r requirements.txt
# En Ubuntu Server, instalar LibreOffice headless para conversión automática Convenio .docx -> .pdf:
# sudo apt install -y libreoffice-writer-nogui fonts-liberation fonts-dejavu

# 3. Validación de configuración y migraciones
python manage.py check --deploy
python manage.py migrate --plan
python manage.py migrate --noinput
python manage.py collectstatic --noinput
```

- [ ] Verificar que existan los países activos `EC` y `PE` con sus monedas (`$` / `S/`), longitud de documento (`10` / `8`) y vida útil (`36` / `48` meses).
- [ ] Verificar que todos los activos existentes tengan `Empresa` asignada a su país correspondiente.
- [ ] Confirmar tareas programadas activas (`check_asset_depreciation` diaria y `purge_old_notifications` mensual).

---

## 6. Pruebas de humo post-despliegue (Smoke Tests)

- [ ] `GET https://activos.ilsa.la/health/` responde `200 OK`.
- [ ] Login con cuenta Microsoft Entra ID (`Admin`, `Admin_EC`, `Admin_PE`, `Operador_EC`, `Operador_PE`) completa MFA y aterriza en `/dashboard/` con el país correcto.
- [ ] `Admin_PE` en `/admin/` y `/admin2/` solo ve y edita catálogos de Perú.
- [ ] Pestaña **Visor global** (`/dashboard/visor-global/`) visible para `Admin` Global y para usuarios habilitados manualmente.
- [ ] Descargar plantilla y hacer Dry-Run en `/importacion/colaboradores/` tanto para Ecuador como para Perú.
- [ ] Generar una etiqueta QR (`/activos/<pk>/qr/etiqueta/`), confirmar que codifica `https://activos.ilsa.la/activos/<pk>/` y escanearla desde un teléfono móvil (incluyendo prueba de acceso cruzado entre países).
- [ ] Ejecutar un inventario de prueba con `glpi-agent` y confirmar su recepción en `/agente/` bajo el país del `TAG`.
