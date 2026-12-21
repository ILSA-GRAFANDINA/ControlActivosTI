# Agente GLPI: Inventario Automático Multi-País

ControlActivosTI expone un receptor compatible con **GLPI-Agent** (protocolos JSON y XML, con soporte automático para compresión `gzip` y `zlib/deflate`) para recolectar inventario de hardware y sistema operativo directamente desde los equipos de usuarios y conciliarlos contra el inventario oficial.

---

## 1. Endpoint y autenticación

- **URL de recepción**: `POST /api/agente/` (sin CSRF; verificación por `GET /api/agente/` devuelve JSON `{"status": "ok", ...}`).
- **Autenticación soportada** (`apps/agente/views.py`):
  1. **HTTP Basic Auth** (recomendado para GLPI-Agent MSI): `GLPI_AGENT_USERNAME` + `GLPI_AGENT_PASSWORD`.
  2. **Token compartido**: cabecera `X-Agent-Token: <GLPI_AGENT_TOKEN>` o como contraseña en HTTP Basic Auth.
  3. **Regla en producción**: si `APP_ENV=production` y no están configurados ni `GLPI_AGENT_PASSWORD` ni `GLPI_AGENT_TOKEN`, el endpoint rechaza todas las solicitudes con `401 Unauthorized`.

### Variables de entorno (`.env`)

```dotenv
GLPI_AGENT_USERNAME=agente
GLPI_AGENT_PASSWORD=<clave-fuerte-del-agente>
GLPI_AGENT_TOKEN=
GLPI_AGENT_PROLOG_FREQ=24
```

- `GLPI_AGENT_PROLOG_FREQ`: frecuencia en horas con la que el agente vuelve a reportar (por defecto `24`).

---

## 2. Aislamiento multi-país mediante `TAG`

Los equipos enviados por GLPI-Agent se asignan automáticamente al país correspondiente según el **sufijo del `TAG`** configurado en el instalador (`_extraer_pais_desde_tag` en `apps/agente/services.py`):

| País | Código `Pais` | Ejemplos de `TAG` válidos |
|---|---|---|
| Ecuador | `EC` | `ILSA-EC`, `MATRIZ_EC`, `EC` |
| Perú | `PE` | `CARTAVIO-PE`, `ILSA-PE`, `LIMA_PE`, `PE` |

### Cómo funciona la separación automática
- **Conciliación por número de serie**: al recibir un inventario, `_buscar_activo_por_serial()` busca un `Activo` con la misma serie **únicamente dentro del país detectado en el `TAG`** (nunca vincula un equipo de Perú con un activo de Ecuador).
- **Visibilidad en `/agente/`**: `filter_equipos_agente_by_pais()` muestra a cada usuario únicamente los equipos vinculados a activos de su país o, si aún están sin vincular, los que tengan un `TAG` terminado en `-<CODIGO>`, `_<CODIGO>`, ` <CODIGO>` o `<CODIGO>`.
- **Creación de activo desde agente**: al pulsar *Crear activo desde equipo* en `/agente/`, los datos de hardware (marca, modelo, serie, CPU, RAM, disco, sistema operativo) se precargan en el formulario y el usuario elige la empresa/ubicación física de su propio país.

---

## 3. Instalación en equipos Windows (`.bat` + MSI)

Para cada país se mantiene un script instalador `.bat` junto al instalador oficial `GLPI-Agent-<version>-x64.msi` (por ejemplo `instalar_agente_ec.bat` con `TAG=ILSA-EC` e `instalar_agente_pe.bat` con `TAG=CARTAVIO-PE`).

Parámetros clave recomendados al instalar el MSI:

```bat
msiexec /i "GLPI-Agent-1.21-x64.msi" /quiet ^
  RUNNOW=0 ^
  ADD_FIREWALL_EXCEPTION=1 ^
  SERVER="https://<tu-dominio>/api/agente/" ^
  TAG="ILSA-EC" ^
  USER="agente" ^
  PASSWORD="<GLPI_AGENT_PASSWORD>" ^
  NO_CATEGORY="process,slot" ^
  EXECMODE=1
```

Y para forzar el envío inicial de inventario:

```bat
"C:\Program Files\GLPI-Agent\glpi-agent.bat" --force --no-category=process,slot
```

> **¿Por qué usar `--no-category=process,slot`?**
> Omite la lista de todos los procesos en ejecución y ranuras físicas de motherboard que ControlActivosTI no utiliza. Esto reduce drásticamente el tamaño del payload (de varios MB a unos pocos KB), acelera el envío y evita timeouts en enlaces lentos o túneles.

---

## 4. Resolución de problemas comunes

| Error en consola de `glpi-agent` | Causa más frecuente | Solución |
|---|---|---|
| `500 Can't connect to <IP>:80` | El servidor no es alcanzable, IP cambió o firewall bloquea el puerto 80/443. | Verificar conectividad HTTP/HTTPS, abrir `GET /api/agente/` en navegador y actualizar `SERVER` en el `.bat`. |
| `401 Unauthorized` | `USER`/`PASSWORD` del `.bat` no coincide con `GLPI_AGENT_USERNAME` / `GLPI_AGENT_PASSWORD` del `.env`. | Revisar credenciales en `.env`, reiniciar el servicio web y re-ejecutar el instalador. |
| `502 Bad Gateway` | Apache/proxy cerró la conexión antes de que Django/Gunicorn terminara de leer un payload grande, o Gunicorn estuvo caído. | Verificar estado de Gunicorn/Apache, confirmar `--no-category=process,slot` y revisar que `DATA_UPLOAD_MAX_MEMORY_SIZE` (`20 MB` por defecto) y el timeout de proxy sean suficientes. |
| Equipo enviado pero no aparece en `/agente/` del país | El `TAG` no termina en `-EC` o `-PE` (o quedó vacío). | Reinstalar/reconfigurar el agente con `TAG=ILSA-EC` o `TAG=CARTAVIO-PE` y volver a enviar inventario. |
| Demora varios minutos al enviar inventario | Payload muy grande sin excluir `process,slot` o conexión con latencia alta (ej. túnel ngrok). | Usar `--no-category=process,slot` en la instalación y en pruebas manuales. |
