# ControlActivosTI

Sistema web corporativo multi-país (**Ecuador** y **Perú**) desarrollado en **Django 6 + PostgreSQL** para gestionar el ciclo de vida completo de activos tecnológicos (tangibles e intangibles), colaboradores, asignaciones, devoluciones, actas formales, proveedores, facturas privadas, depreciación, inventario automático vía GLPI-Agent, etiquetas QR e importación masiva por Excel.

---

## Stack técnico

| Componente | Tecnología / Versión |
|---|---|
| Lenguaje | Python 3.14 (compatible con 3.12+) |
| Framework web | Django `6.0.8` |
| Base de datos | PostgreSQL (`psycopg[binary]==3.3.3`) |
| Autenticación corporativa | Microsoft Entra ID OIDC / MFA (`msal==1.39.0`) + login local opcional |
| Documentos y hojas de cálculo | `openpyxl==3.1.5`, `python-docx==1.2.0`, `pypdf==6.21.4` |
| Códigos QR e imágenes | `qrcode==8.3`, `pillow==13.0.0` |
| Servidor WSGI producción | Gunicorn `23.0.0` (Linux) / Waitress (Windows) detrás de Apache2 |

---

## Arquitectura modular (13 apps)

```text
ControlActivosTI/
├── apps/
│   ├── accounts/        # Login local, Microsoft Entra ID (SSO/MFA/JIT), perfiles y alcance por país
│   ├── actas/           # Generación y versionado de actas de entrega/recepción (Word/Excel) con checksum
│   ├── activos/         # Inventario tangible/intangible, fotos, eventos, atributos dinámicos y códigos QR
│   ├── agente/          # Recepción de inventario automático GLPI-Agent (/api/agente/) y conciliación
│   ├── asignaciones/    # Entregas, detalles, devoluciones parciales/totales y evidencias
│   ├── auditoria/       # Registro de auditoría (RegistroAuditoria) de eventos críticos y migraciones
│   ├── catalogos/       # País, Empresa, Área, Cargo, Ubicación, Ubicación física, CECO, Tipos y Atributos
│   ├── colaboradores/   # Personal por empresa/país con validación de cédula (EC) / DNI (PE)
│   ├── depreciacion/    # Cálculo lineal automático configurable por país y alertas programadas
│   ├── facturas/        # Facturas PDF en almacenamiento privado protegido por permisos
│   ├── importacion/     # Importación masiva por Excel (plantillas por país, Dry-Run y guardado atómico)
│   ├── notificaciones/  # Campana de alertas en base de datos y purga periódica
│   └── proveedores/     # Catálogo de proveedores segmentado por país de operación
├── config/              # settings.py, urls.py, vistas globales, Visor global y consola admin2
├── deploy/              # Ejemplos de configuración Apache2, systemd y scripts de arranque
├── docs/                # Guías técnicas y de despliegue
├── templates/           # Plantillas HTML (Tailwind CSS) y plantillas base de actas
└── static/              # Hojas de estilo, iconos y recursos estáticos
```

---

## Puesta en marcha en desarrollo local

### 1. Crear entorno virtual e instalar dependencias

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Configurar variables de entorno

Copia `.env.example` a `.env` y completa las credenciales de tu PostgreSQL local (nunca subas `.env` al repositorio):

```powershell
Copy-Item .env.example .env
```

Para desarrollo local ajusta en `.env`:

```dotenv
APP_ENV=development
DEBUG=True
ALLOWED_HOSTS=127.0.0.1,localhost
```

### 3. Aplicar migraciones y ejecutar el servidor

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver
```

URLs principales en local:
- Aplicación principal: `http://localhost:8000/dashboard/`
- Consola operativa `admin2`: `http://localhost:8000/admin2/`
- Backoffice Django: `http://localhost:8000/admin/`
- Importación masiva: `http://localhost:8000/importacion/`
- Salud del servicio: `http://localhost:8000/health/`

---

## Verificación y pruebas

```powershell
# Verificación del sistema y migraciones
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run

# Ejecutar pruebas por módulo (ejemplo)
.\.venv\Scripts\python.exe manage.py test apps.accounts.tests apps.importacion.tests apps.agente.tests --verbosity=2 --noinput
```

---

## Índice de documentación

### Guías técnicas de arquitectura e integraciones (`docs/`)
- [Microsoft Entra ID: SSO, MFA y Roles](docs/ENTRA_ID_SSO_ROLES.md)
- [Arquitectura Multi-País (Ecuador / Perú) y Visor Global](docs/ARQUITECTURA_MULTIPAIS.md)
- [Agente GLPI: Inventario Automático Multi-País](docs/AGENTE_GLPI.md)
- [Importación Masiva por Excel y Códigos QR](docs/IMPORTACION_EXCEL_Y_QR.md)
- [Checklist de Paso a Producción / Nube (HTTPS)](docs/CHECKLIST_PRODUCCION_NUBE.md)

### Guías de despliegue y módulos base
- [Despliegue en Ubuntu Server 24.04 LTS](DEPLOY_UBUNTU.md)
- [Guía rápida de actualización en producción](DEPLOY_PRODUCTION.md)
- [Producción en Windows Server](docs/PRODUCCION_WINDOWS.md)
- [Despliegue de atributos configurables](docs/ATRIBUTOS_CONFIGURABLES_DESPLIEGUE.md)
- [Despliegue de depreciación automática](docs/DEPRECIACION_DESPLIEGUE.md)
- [Despliegue de notificaciones](docs/NOTIFICACIONES_DESPLIEGUE.md)
- [Documentación general del sistema](DOCUMENTACION_SISTEMA_CONTROL_ACTIVOS_TI.md)
