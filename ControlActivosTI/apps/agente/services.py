import gzip
import json
import logging
import xml.etree.ElementTree as ET
import zlib

from django.db.models import F, Q

from apps.accounts.scope import get_user_pais
from apps.activos.models import Activo
from apps.catalogos.models import Pais

from .models import EquipoAgente

logger = logging.getLogger("controlactivos")

SERIALES_INVALIDOS = {
    "",
    "s/n",
    "none",
    "n/a",
    "to be filled by o.e.m.",
    "default string",
    "system serial number",
    "0",
    "00000000",
}


def descomprimir_cuerpo(raw_bytes: bytes, content_encoding: str = "", content_type: str = "") -> bytes:
    """Descomprime payloads gzip o zlib que envia glpi-agent."""
    if not raw_bytes:
        return b""
    encoding = (content_encoding or "").lower()
    ctype = (content_type or "").lower()
    if "gzip" in encoding or raw_bytes[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(raw_bytes)
        except OSError:
            pass
    if "compress" in ctype or "deflate" in encoding:
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS, zlib.MAX_WBITS | 32):
            try:
                return zlib.decompress(raw_bytes, wbits)
            except zlib.error:
                continue
    return raw_bytes


def _xml_element_to_dict(element):
    children = list(element)
    if not children:
        return (element.text or "").strip()
    result = {}
    for child in children:
        key = child.tag.lower()
        value = _xml_element_to_dict(child)
        if key in result:
            if not isinstance(result[key], list):
                result[key] = [result[key]]
            result[key].append(value)
        else:
            result[key] = value
    return result


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _as_dict(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return value[0]
    return {}


def _clean_str(value, max_length=200) -> str:
    if value is None:
        return ""
    return str(value).strip()[:max_length]


def _format_ram(ram_mb):
    if not ram_mb:
        return ""
    gb = round(ram_mb / 1024)
    if gb >= 1:
        return f"{gb} GB"
    return f"{ram_mb} MB"


def _format_discos(storages):
    partes = []
    for storage in _as_list(storages):
        if not isinstance(storage, dict):
            continue
        size_raw = storage.get("disksize")
        modelo = _clean_str(storage.get("model") or storage.get("name"), 60)
        tipo = _clean_str(storage.get("type"), 20)
        size_txt = ""
        try:
            size_mb = int(float(size_raw))
            if size_mb >= 1000000:
                size_txt = f"{round(size_mb / 1000000, 1)} TB"
            elif size_mb > 0:
                size_txt = f"{round(size_mb / 1000)} GB"
        except (TypeError, ValueError):
            pass
        etiqueta = " ".join(p for p in (size_txt, tipo, modelo) if p)
        if etiqueta:
            partes.append(etiqueta)
    return " + ".join(partes)[:150]


def _extraer_ip_y_mac(networks, hardware):
    ip_principal = ""
    mac_principal = ""
    for net in _as_list(networks):
        if not isinstance(net, dict):
            continue
        ip = _clean_str(net.get("ipaddress"), 64)
        mac = _clean_str(net.get("macaddr"), 64)
        status = _clean_str(net.get("status"), 20).lower()
        if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
            if not ip_principal or status == "up":
                ip_principal = ip
                if mac:
                    mac_principal = mac
                if status == "up":
                    break
        elif mac and not mac_principal:
            mac_principal = mac
    if not ip_principal:
        ip_principal = _clean_str(hardware.get("ipaddr"), 64)
    return ip_principal, mac_principal


def _extraer_tag(content):
    for item in _as_list(content.get("accountinfo")):
        if isinstance(item, dict):
            key = _clean_str(item.get("keyname"), 50).upper()
            if key == "TAG":
                return _clean_str(item.get("keyvalue"), 100)
    return ""


def _extraer_sistema_operativo(os_info: dict, hardware: dict) -> str:
    """Prioriza full_name/osname para conservar version y edicion (ej. Windows 11 Pro 25H2)."""
    os_nombre = _clean_str(
        os_info.get("full_name")
        or os_info.get("fullname")
        or hardware.get("osname")
        or os_info.get("name"),
        120,
    )
    if os_nombre.lower().startswith("microsoft windows"):
        os_nombre = os_nombre[len("Microsoft ") :].strip()

    os_version = _clean_str(os_info.get("version") or hardware.get("osversion"), 45)
    if os_version and os_version.casefold() not in os_nombre.casefold():
        return f"{os_nombre} {os_version}".strip()[:150]
    return os_nombre[:150]


def parsear_solicitud_agente(raw_bytes: bytes, content_encoding: str = "", content_type: str = ""):
    """Parsea un request JSON o XML de glpi-agent y devuelve (formato, accion, payload_dict)."""
    data = descomprimir_cuerpo(raw_bytes, content_encoding, content_type)
    texto = data.decode("utf-8", errors="replace").strip()
    if not texto:
        raise ValueError("El cuerpo de la solicitud esta vacio.")

    if texto.startswith("{"):
        payload = json.loads(texto)
        action = _clean_str(payload.get("action") or payload.get("query"), 40).lower()
        return "json", action, payload

    if texto.startswith("<"):
        root = ET.fromstring(texto)
        parsed = _xml_element_to_dict(root)
        action = _clean_str(parsed.get("query"), 40).lower()
        return "xml", action, parsed

    raise ValueError("Formato no soportado. Se esperaba JSON o XML de GLPI-Agent.")


def _extraer_pais_desde_tag(tag: str):
    """Detecta un País activo a partir del sufijo del TAG (ej. 'ILSA-EC' -> EC, 'ILSA-PE' -> PE)."""
    tag_limpio = (tag or "").strip()
    if not tag_limpio:
        return None
    for pais in Pais.objects.filter(activo=True):
        codigo = (pais.codigo or "").strip()
        if not codigo:
            continue
        tag_upper = tag_limpio.upper()
        cod_upper = codigo.upper()
        if (
            tag_upper == cod_upper
            or tag_upper.endswith(f"-{cod_upper}")
            or tag_upper.endswith(f"_{cod_upper}")
            or tag_upper.endswith(f" {cod_upper}")
        ):
            return pais
    return None


def filter_equipos_agente_by_pais(queryset, user):
    """Restringe equipos reportados por GLPI-Agent al país del usuario usando activo o sufijo TAG."""
    pais = get_user_pais(user)
    if pais is None:
        return queryset
    codigo = (pais.codigo or "").strip()
    tag_q = (
        Q(tag__iendswith=f"-{codigo}")
        | Q(tag__iendswith=f"_{codigo}")
        | Q(tag__iendswith=f" {codigo}")
        | Q(tag__iexact=codigo)
    )
    return queryset.filter(Q(activo__empresa__pais=pais) | (Q(activo__isnull=True) & tag_q))


def _buscar_activo_por_serial(serial: str, tag: str = ""):
    serial_limpio = (serial or "").strip()
    if serial_limpio.lower() in SERIALES_INVALIDOS:
        return None
    qs = Activo.objects.filter(serie__iexact=serial_limpio)
    pais_tag = _extraer_pais_desde_tag(tag)
    if pais_tag is not None:
        qs = qs.filter(empresa__pais=pais_tag)
    return qs.first()


def procesar_inventario_glpi(payload: dict) -> EquipoAgente:
    """Normaliza un inventario JSON/XML de glpi-agent y lo guarda o actualiza."""
    content = _as_dict(payload.get("content")) or payload
    device_id = _clean_str(payload.get("deviceid") or content.get("deviceid"), 255)
    if not device_id:
        raise ValueError("El inventario no incluye 'deviceid'.")

    bios = _as_dict(content.get("bios"))
    hardware = _as_dict(content.get("hardware"))
    os_info = _as_dict(content.get("operatingsystem"))
    cpus = _as_list(content.get("cpus"))
    storages = _as_list(content.get("storages"))
    networks = _as_list(content.get("networks"))
    softwares = _as_list(content.get("softwares"))
    version_client = _as_dict(content.get("versionclient"))

    hostname = _clean_str(hardware.get("name"), 150)
    serial = _clean_str(
        bios.get("ssn") or bios.get("msn") or bios.get("assettag"),
        120,
    )
    uuid = _clean_str(hardware.get("uuid"), 120)
    marca = _clean_str(
        bios.get("smanufacturer") or bios.get("mmanufacturer") or bios.get("bmanufacturer"),
        120,
    )
    modelo = _clean_str(bios.get("smodel") or bios.get("mmodel"), 120)

    cpu_nombre = ""
    if cpus and isinstance(cpus[0], dict):
        cpu_nombre = _clean_str(cpus[0].get("name"), 200)
    elif hardware.get("processort"):
        cpu_nombre = _clean_str(hardware.get("processort"), 200)

    ram_mb = None
    try:
        if hardware.get("memory") is not None:
            ram_mb = int(float(hardware.get("memory")))
    except (TypeError, ValueError):
        ram_mb = None
    if not ram_mb:
        total_mem = 0
        for mem in _as_list(content.get("memories")):
            if isinstance(mem, dict):
                try:
                    total_mem += int(float(mem.get("capacity") or 0))
                except (TypeError, ValueError):
                    pass
        if total_mem > 0:
            ram_mb = total_mem

    sistema_operativo = _extraer_sistema_operativo(os_info, hardware)

    usuario_actual = _clean_str(
        hardware.get("lastloggeduser") or hardware.get("userid"),
        150,
    )
    ip_principal, mac_principal = _extraer_ip_y_mac(networks, hardware)
    tag = _extraer_tag(content)

    version_agente = _clean_str(
        payload.get("version")
        or (version_client if isinstance(version_client, str) else "")
        or content.get("versionclient"),
        60,
    )

    defaults = {
        "hostname": hostname,
        "tag": tag,
        "serial": serial,
        "uuid": uuid,
        "marca": marca,
        "modelo": modelo,
        "cpu": cpu_nombre,
        "ram_mb": ram_mb,
        "ram_texto": _format_ram(ram_mb),
        "disco_texto": _format_discos(storages),
        "sistema_operativo": sistema_operativo,
        "usuario_actual": usuario_actual,
        "ip_principal": ip_principal,
        "mac_principal": mac_principal,
        "version_agente": version_agente,
        "total_software": len(softwares),
        "payload_raw": payload,
    }

    equipo, created = EquipoAgente.objects.get_or_create(
        device_id=device_id,
        defaults=defaults,
    )
    if not created:
        for field, value in defaults.items():
            setattr(equipo, field, value)
        equipo.total_reportes = F("total_reportes") + 1
        equipo.save()
        equipo.refresh_from_db()

    if not equipo.activo_id and equipo.estado_conciliacion != EquipoAgente.EstadoConciliacion.IGNORADO:
        activo_match = _buscar_activo_por_serial(equipo.serial, equipo.tag)
        if activo_match and not hasattr(activo_match, "equipo_agente"):
            equipo.activo = activo_match
            equipo.estado_conciliacion = EquipoAgente.EstadoConciliacion.VINCULADO
            equipo.save(update_fields=["activo", "estado_conciliacion", "ultimo_reporte"])

    logger.info(
        "GLPI-Agent inventario recibido: device_id=%s hostname=%s serial=%s tag=%s",
        equipo.device_id,
        equipo.hostname,
        equipo.serial,
        equipo.tag,
    )
    return equipo


def _es_serial_valido(serial: str) -> bool:
    return (serial or "").strip().lower() not in SERIALES_INVALIDOS


def calcular_diferencias_hardware(equipo: EquipoAgente, activo: Activo) -> list[dict]:
    """Compara las especificaciones del agente contra el Activo sin tocar datos contables."""
    if not equipo or not activo:
        return []

    comparaciones = [
        ("cpu", "CPU", activo.cpu or "", (equipo.cpu or "")[:150]),
        ("ram", "RAM", activo.ram or "", (equipo.ram_texto or "")[:50]),
        ("disco", "Disco", activo.disco or "", (equipo.disco_texto or "")[:80]),
        (
            "sistema_operativo",
            "Sistema operativo",
            activo.sistema_operativo or "",
            (equipo.sistema_operativo or "")[:50],
        ),
    ]
    if _es_serial_valido(equipo.serial) and not _es_serial_valido(activo.serie):
        comparaciones.insert(
            0,
            ("serie", "Serie", activo.serie or "S/N", (equipo.serial or "")[:120]),
        )

    diferencias = []
    for campo, etiqueta, valor_actual, valor_agente in comparaciones:
        actual_limpio = valor_actual.strip()
        agente_limpio = valor_agente.strip()
        if agente_limpio and actual_limpio.casefold() != agente_limpio.casefold():
            diferencias.append(
                {
                    "campo": campo,
                    "etiqueta": etiqueta,
                    "actual": actual_limpio or "-",
                    "agente": agente_limpio,
                }
            )
    return diferencias


def sincronizar_hardware_a_activo(equipo: EquipoAgente, activo: Activo) -> list[str]:
    """Actualiza en el Activo solo los campos tecnicos con diferencias respecto al agente."""
    diferencias = calcular_diferencias_hardware(equipo, activo)
    if not diferencias:
        return []

    update_fields = []
    etiquetas = []
    for diff in diferencias:
        setattr(activo, diff["campo"], diff["agente"])
        update_fields.append(diff["campo"])
        etiquetas.append(diff["etiqueta"])

    activo.save(update_fields=update_fields)
    return etiquetas


def _sugerir_tipo_activo_id(equipo: EquipoAgente):
    from apps.catalogos.models import TipoActivo

    payload = equipo.payload_raw if isinstance(equipo.payload_raw, dict) else {}
    content = payload.get("content") if isinstance(payload.get("content"), dict) else {}
    bios = content.get("bios") if isinstance(content.get("bios"), dict) else {}
    hardware = content.get("hardware") if isinstance(content.get("hardware"), dict) else {}
    pistas = " ".join(
        str(v or "")
        for v in (
            equipo.modelo,
            equipo.hostname,
            bios.get("type"),
            hardware.get("chassis_type"),
        )
    ).lower()
    es_laptop = any(
        palabra in pistas
        for palabra in (
            "laptop",
            "notebook",
            "portable",
            "latitude",
            "thinkpad",
            "elitebook",
            "probook",
            "ideapad",
            "vivobook",
            "zenbook",
            "inspiron",
            "vostro",
            "pavilion",
            "xps",
            "macbook",
            "tuf",
            "rog",
            "legion",
        )
    )
    nombre_buscado = "Laptop" if es_laptop else "PC"
    tipo = TipoActivo.objects.filter(
        activo=True,
        naturaleza=TipoActivo.Naturaleza.TANGIBLE,
        nombre__iexact=nombre_buscado,
    ).first()
    if tipo:
        return tipo.pk
    return (
        TipoActivo.objects.filter(
            activo=True,
            naturaleza=TipoActivo.Naturaleza.TANGIBLE,
            nombre__icontains=nombre_buscado,
        )
        .values_list("pk", flat=True)
        .first()
    )


def _sugerir_empresa_id(equipo: EquipoAgente, user):
    from apps.accounts.scope import filter_by_pais
    from apps.catalogos.models import Empresa

    tag = (equipo.tag or "").strip().lower()
    if not tag:
        return None
    empresas = filter_by_pais(Empresa.objects.filter(activo=True), user, "pais")
    for empresa in empresas:
        nombre = (empresa.nombre or "").strip().lower()
        if nombre and (nombre in tag or tag in nombre):
            return empresa.pk
    return None


def datos_iniciales_activo_desde_agente(equipo: EquipoAgente, user) -> dict:
    """Construye los valores iniciales para prellenar ActivoAdminForm desde un EquipoAgente."""
    from apps.activos.models import Activo
    from apps.catalogos.models import EstadoActivo

    initial = {
        "naturaleza": Activo.Naturaleza.TANGIBLE,
        "marca": (equipo.marca or "")[:80],
        "modelo": (equipo.modelo or "")[:80],
        "serie": (equipo.serial or "")[:120] if _es_serial_valido(equipo.serial) else "S/N",
        "cpu": (equipo.cpu or "")[:150],
        "ram": (equipo.ram_texto or "")[:50],
        "disco": (equipo.disco_texto or "")[:80],
        "sistema_operativo": (equipo.sistema_operativo or "")[:50],
    }

    tipo_id = _sugerir_tipo_activo_id(equipo)
    if tipo_id:
        initial["tipo_activo"] = tipo_id

    empresa_id = _sugerir_empresa_id(equipo, user)
    if empresa_id:
        initial["empresa"] = empresa_id

    estado_disponible_id = (
        EstadoActivo.objects.filter(activo=True, nombre__iexact="Disponible")
        .values_list("pk", flat=True)
        .first()
    )
    if estado_disponible_id:
        initial["estado_activo"] = estado_disponible_id

    return initial
