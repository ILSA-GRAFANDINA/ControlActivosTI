"""Motor de plantillas Word (.docx) para convenios de entrega y resolución multi-país."""

from copy import deepcopy
from decimal import Decimal
from io import BytesIO
import re

from django.utils import timezone
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt, RGBColor
from PIL import Image

from apps.catalogos.models import ModoActaEntrega

from .models import ActaEntrega, ConfiguracionActas, PlantillaConvenio
from .pdf_converter import convertir_docx_a_pdf

PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")
MESES_ES = (
    "",
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

MARCADORES_CONVENIO = (
    # Empresa / Empleador
    ("Empresa / Empleador", "empresa_logo", "Inserta el logo corporativo de la empresa.", "(Imagen)"),
    ("Empresa / Empleador", "empresa_nombre", "Nombre comercial de la empresa.", "ILSA"),
    ("Empresa / Empleador", "empresa_razon_social", "Razón social legal completa.", "Industrias Lácteas S.A."),
    ("Empresa / Empleador", "empresa_ruc", "RUC / Identificación tributaria.", "0990012345001"),
    ("Empresa / Empleador", "empresa_direccion", "Dirección matriz de la empresa.", "Av. Principal Km 5.5"),
    ("Empresa / Empleador", "empresa_ciudad", "Ciudad de la empresa.", "Guayaquil"),
    ("Empresa / Empleador", "empresa_telefono", "Teléfono corporativo.", "+593 4 200-0000"),
    ("Empresa / Empleador", "empresa_representante", "Nombre del representante legal / empleador.", "Ing. María Gómez"),
    ("Empresa / Empleador", "empresa_cargo_representante", "Cargo del representante legal.", "Gerente General"),
    ("Empresa / Empleador", "empresa_doc_representante", "Cédula / DNI del representante legal.", "0912345678"),
    ("Empresa / Empleador", "empresa_partida_electronica", "Partida Electrónica N° (poderes legales).", "12345678"),
    ("Empresa / Empleador", "empresa_oficina_registral", "Registro Público / Oficina Registral.", "Registro de Personas Jurídicas de Lima"),
    # Colaborador
    ("Colaborador", "colaborador_nombre", "Nombre completo del colaborador.", "Carlos Pérez López"),
    ("Colaborador", "colaborador_nombres", "Nombres del colaborador.", "Carlos"),
    ("Colaborador", "colaborador_apellidos", "Apellidos del colaborador.", "Pérez López"),
    ("Colaborador", "colaborador_cedula", "Cédula (EC) o DNI (PE) del colaborador.", "0987654321"),
    ("Colaborador", "colaborador_direccion", "Dirección domiciliaria del colaborador.", "Av. Primavera 123, Surco"),
    ("Colaborador", "colaborador_fecha_ingreso", "Fecha de ingreso del colaborador (DD/MM/YYYY).", "15/01/2026"),
    ("Colaborador", "colaborador_fecha_ingreso_larga", "Fecha de ingreso escrita en texto.", "15 de enero de 2026"),
    ("Colaborador", "colaborador_correo", "Correo corporativo del colaborador.", "cperez@empresa.com"),
    ("Colaborador", "colaborador_cargo", "Cargo del colaborador.", "Analista de Sistemas"),
    ("Colaborador", "colaborador_area", "Área o departamento.", "TIC's"),
    ("Colaborador", "colaborador_ubicacion", "Sede o ubicación del colaborador.", "Matriz Guayaquil"),
    ("Colaborador", "colaborador_ceco", "Centro de costo asignado.", "CECO-TI-01"),
    # Asignación y fechas
    ("Asignación", "codigo_asignacion", "Código oficial de la asignación.", "ASG-2026-00042"),
    ("Asignación", "fecha_entrega", "Fecha de entrega (DD/MM/YYYY).", "22/12/2026"),
    ("Asignación", "fecha_entrega_larga", "Fecha en formato legal escrito.", "22 de diciembre de 2026"),
    ("Asignación", "fecha_entrega_dia", "Día numérico de la fecha de entrega.", "22"),
    ("Asignación", "fecha_entrega_mes", "Mes en letras de la fecha de entrega.", "diciembre"),
    ("Asignación", "fecha_entrega_anio", "Año de la fecha de entrega.", "2026"),
    ("Asignación", "pais_nombre", "País de la empresa.", "Ecuador"),
    ("Asignación", "moneda_simbolo", "Símbolo de moneda ($ o S/).", "$"),
    ("Asignación", "total_activos", "Cantidad total de equipos entregados.", "2"),
    ("Asignación", "valor_total_activos", "Suma del valor de los equipos entregados.", "$1,550.00"),
    ("Asignación", "observaciones_asignacion", "Observaciones generales de la asignación.", "Entrega inicial"),
    ("Asignación", "usuario_entrega", "Responsable de TI que entrega.", "Juan Villacrés"),
    ("Asignación", "cargo_usuario_entrega", "Cargo del responsable de TI.", "Soporte TI"),
    # Tabla repetible de equipos
    ("Tabla de equipos (fila repetible)", "activo_item", "Número correlativo (1, 2, 3...).", "1"),
    ("Tabla de equipos (fila repetible)", "activo_codigo", "Código interno del activo.", "LP-00012"),
    ("Tabla de equipos (fila repetible)", "activo_tipo", "Tipo de activo.", "Laptop"),
    ("Tabla de equipos (fila repetible)", "activo_marca", "Marca del equipo.", "Dell"),
    ("Tabla de equipos (fila repetible)", "activo_modelo", "Modelo del equipo.", "Latitude 5440"),
    ("Tabla de equipos (fila repetible)", "activo_serie", "Número de serie.", "SN-5440-001"),
    ("Tabla de equipos (fila repetible)", "activo_codigo_sap", "Código SAP (si aplica).", "SAP-10025"),
    ("Tabla de equipos (fila repetible)", "activo_estado", "Estado operativo del equipo.", "Asignado"),
    ("Tabla de equipos (fila repetible)", "activo_valor", "Valor formateado con moneda del país.", "$1,250.00"),
    ("Tabla de equipos (fila repetible)", "activo_caracteristicas", "Resumen de hardware/atributos.", "Core i7 · 16 GB · 512 GB SSD"),
    ("Tabla de equipos (fila repetible)", "activo_observaciones", "Observaciones del equipo/titularidad.", "Incluye cargador original"),
)

CLAVES_MARCADORES_VALIDOS = {item[1] for item in MARCADORES_CONVENIO}
CLAVES_MARCADORES_ACTIVO = {item[1] for item in MARCADORES_CONVENIO if item[1].startswith("activo_")}


def _texto(valor, default="-") -> str:
    if valor is None:
        return default
    txt = str(valor).strip()
    return txt or default


def _formatear_fecha_larga(fecha) -> str:
    return f"{fecha.day} de {MESES_ES[fecha.month]} de {fecha.year}"


def _formatear_monto(valor, simbolo="$") -> str:
    if valor in (None, ""):
        return "-"
    try:
        dec = Decimal(valor)
        return f"{simbolo}{dec:,.2f}"
    except Exception:
        return _texto(valor)


def resolver_modo_acta_entrega(empresa) -> str:
    """Resuelve el modo efectivo de acta de entrega siguiendo Empresa -> País -> Global."""
    if empresa is not None:
        modo_emp = getattr(empresa, "modo_acta_entrega", ModoActaEntrega.HEREDAR)
        if modo_emp in {ModoActaEntrega.EXCEL, ModoActaEntrega.CONVENIO_PDF}:
            return modo_emp
        pais = getattr(empresa, "pais", None)
        if pais is not None:
            modo_pais = getattr(pais, "modo_acta_entrega", ModoActaEntrega.HEREDAR)
            if modo_pais in {ModoActaEntrega.EXCEL, ModoActaEntrega.CONVENIO_PDF}:
                return modo_pais

    config = ConfiguracionActas.obtener()
    return (
        ModoActaEntrega.CONVENIO_PDF
        if config.usar_convenio_entrega_pdf
        else ModoActaEntrega.EXCEL
    )


def resolver_plantilla_convenio(empresa, tipo=ActaEntrega.TipoActa.ENTREGA):
    """Resuelve la plantilla .docx activa con prioridad: Empresa -> País -> Global."""
    base_qs = PlantillaConvenio.objects.filter(tipo=tipo, activa=True)
    if empresa is not None:
        especifica = base_qs.filter(empresa=empresa).order_by("-updated_at", "-id").first()
        if especifica is not None:
            return especifica
        if getattr(empresa, "pais_id", None):
            por_pais = (
                base_qs.filter(empresa__isnull=True, pais_id=empresa.pais_id)
                .order_by("-updated_at", "-id")
                .first()
            )
            if por_pais is not None:
                return por_pais
    return (
        base_qs.filter(empresa__isnull=True, pais__isnull=True)
        .order_by("-updated_at", "-id")
        .first()
    )


def _iter_all_paragraphs(doc: Document):
    for p in doc.paragraphs:
        yield p
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    yield p
    for section in doc.sections:
        for container in (
            section.header,
            section.first_page_header,
            section.even_page_header,
            section.footer,
            section.first_page_footer,
            section.even_page_footer,
        ):
            if container is None:
                continue
            for p in container.paragraphs:
                yield p
            for table in container.tables:
                for row in table.rows:
                    for cell in row.cells:
                        for p in cell.paragraphs:
                            yield p


def inspeccionar_plantilla_docx(source) -> dict:
    """Valida que el archivo sea un .docx legible e inspecciona sus marcadores {{ ... }}."""
    try:
        if isinstance(source, (bytes, bytearray)):
            doc = Document(BytesIO(source))
        elif hasattr(source, "read"):
            pos = source.tell() if hasattr(source, "tell") else None
            raw = source.read()
            if pos is not None and hasattr(source, "seek"):
                source.seek(pos)
            doc = Document(BytesIO(raw))
        else:
            doc = Document(source)
    except Exception as exc:
        raise ValueError(
            "No se pudo abrir el archivo .docx. Verifica que sea un documento Word válido."
        ) from exc

    encontrados = []
    for p in _iter_all_paragraphs(doc):
        for match in PLACEHOLDER_RE.findall(p.text or ""):
            if match not in encontrados:
                encontrados.append(match)

    validos = [k for k in encontrados if k in CLAVES_MARCADORES_VALIDOS]
    desconocidos = [k for k in encontrados if k not in CLAVES_MARCADORES_VALIDOS]
    return {
        "total_encontrados": len(encontrados),
        "validos": validos,
        "desconocidos": desconocidos,
        "tiene_logo": "empresa_logo" in validos,
        "tiene_tabla_activos": any(k in CLAVES_MARCADORES_ACTIVO for k in validos),
    }


def _read_logo_bytes(empresa) -> bytes | None:
    if empresa is None or not getattr(empresa, "logo", None):
        return None
    try:
        with empresa.logo.open("rb") as fh:
            return fh.read()
    except Exception:
        return None


def _insertar_logo_en_parrafo(paragraph, logo_bytes: bytes | None, max_width_cm=4.2, max_height_cm=1.8):
    """Inserta la imagen del logo en el párrafo respetando proporción."""
    for run in paragraph.runs:
        run.text = ""
    if not logo_bytes:
        return
    try:
        with Image.open(BytesIO(logo_bytes)) as img:
            w_px, h_px = img.size
        if w_px <= 0 or h_px <= 0:
            return
        ratio = w_px / h_px
        width_cm = max_width_cm
        height_cm = width_cm / ratio
        if height_cm > max_height_cm:
            height_cm = max_height_cm
            width_cm = height_cm * ratio
        run = paragraph.add_run()
        run.add_picture(BytesIO(logo_bytes), width=Cm(width_cm))
    except Exception:
        return


def _replace_text_preserving_runs(paragraph, contexto: dict):
    full_text = paragraph.text or ""
    if "{{" not in full_text:
        return

    def _subst(match):
        key = match.group(1)
        if key in contexto:
            return str(contexto[key])
        return match.group(0)

    # Primero intenta reemplazar dentro de cada run individual (preserva negritas/estilos mixtos)
    for run in paragraph.runs:
        if "{{" in (run.text or "") and "}}" in (run.text or ""):
            run.text = PLACEHOLDER_RE.sub(_subst, run.text)

    # Si Word dividió un marcador en varios runs, consolida solo cuando aún queden marcadores
    remaining = paragraph.text or ""
    if PLACEHOLDER_RE.search(remaining):
        replaced = PLACEHOLDER_RE.sub(_subst, remaining)
        if paragraph.runs:
            paragraph.runs[0].text = replaced
            for run in paragraph.runs[1:]:
                run.text = ""
        else:
            paragraph.text = replaced


def _reemplazar_en_parrafo(paragraph, contexto: dict, logo_bytes: bytes | None):
    text = paragraph.text or ""
    if "{{" not in text:
        return
    if re.search(r"\{\{\s*empresa_logo\s*\}\}", text):
        _insertar_logo_en_parrafo(paragraph, logo_bytes)
        return
    _replace_text_preserving_runs(paragraph, contexto)


def _row_has_activo_placeholder(row) -> bool:
    for cell in row.cells:
        for p in cell.paragraphs:
            for key in PLACEHOLDER_RE.findall(p.text or ""):
                if key in CLAVES_MARCADORES_ACTIVO:
                    return True
    return False


def _procesar_tabla(table, contexto: dict, filas_activos: list[dict], logo_bytes: bytes | None):
    template_row_idx = None
    for idx, row in enumerate(table.rows):
        if _row_has_activo_placeholder(row):
            template_row_idx = idx
            break

    if template_row_idx is not None:
        template_row = table.rows[template_row_idx]
        template_tr = template_row._tr
        parent = template_tr.getparent()

        if filas_activos:
            insert_after = template_tr
            for fila_data in filas_activos:
                new_tr = deepcopy(template_tr)
                insert_after.addnext(new_tr)
                insert_after = new_tr
            parent.remove(template_tr)

            # Rellenar las filas insertadas
            for offset, fila_data in enumerate(filas_activos):
                row = table.rows[template_row_idx + offset]
                row_ctx = {**contexto, **fila_data}
                for cell in row.cells:
                    for p in cell.paragraphs:
                        _reemplazar_en_parrafo(p, row_ctx, logo_bytes)
        else:
            vacio = {k: "" for k in CLAVES_MARCADORES_ACTIVO}
            row_ctx = {**contexto, **vacio}
            for cell in template_row.cells:
                for p in cell.paragraphs:
                    _reemplazar_en_parrafo(p, row_ctx, logo_bytes)

    # Reemplazar marcadores en el resto de filas de la tabla
    for row in table.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                _reemplazar_en_parrafo(p, contexto, logo_bytes)


def renderizar_convenio_docx(
    plantilla_source,
    contexto: dict,
    filas_activos: list[dict],
    logo_bytes: bytes | None = None,
) -> bytes:
    """Rellena una plantilla .docx con los datos del convenio y retorna los bytes .docx."""
    if isinstance(plantilla_source, (bytes, bytearray)):
        doc = Document(BytesIO(plantilla_source))
    elif hasattr(plantilla_source, "open"):
        with plantilla_source.open("rb") as fh:
            doc = Document(BytesIO(fh.read()))
    else:
        doc = Document(plantilla_source)

    for p in doc.paragraphs:
        _reemplazar_en_parrafo(p, contexto, logo_bytes)

    for table in doc.tables:
        _procesar_tabla(table, contexto, filas_activos, logo_bytes)

    for section in doc.sections:
        for container in (
            section.header,
            section.first_page_header,
            section.even_page_header,
            section.footer,
            section.first_page_footer,
            section.even_page_footer,
        ):
            if container is None:
                continue
            for p in container.paragraphs:
                _reemplazar_en_parrafo(p, contexto, logo_bytes)
            for table in container.tables:
                _procesar_tabla(table, contexto, filas_activos, logo_bytes)

    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def _construir_contexto_empresa(empresa) -> tuple[dict, str, bytes | None]:
    pais = getattr(empresa, "pais", None) if empresa is not None else None
    simbolo = getattr(pais, "moneda_simbolo", "$") if pais is not None else "$"
    ctx = {
        "empresa_nombre": _texto(getattr(empresa, "nombre", None)),
        "empresa_razon_social": _texto(
            getattr(empresa, "razon_social_visible", None) or getattr(empresa, "nombre", None)
        ),
        "empresa_ruc": _texto(getattr(empresa, "ruc", None)),
        "empresa_direccion": _texto(getattr(empresa, "direccion", None)),
        "empresa_ciudad": _texto(getattr(empresa, "ciudad", None)),
        "empresa_telefono": _texto(getattr(empresa, "telefono", None)),
        "empresa_representante": _texto(getattr(empresa, "representante_legal", None)),
        "empresa_cargo_representante": _texto(getattr(empresa, "cargo_representante", None)),
        "empresa_doc_representante": _texto(getattr(empresa, "documento_representante", None)),
        "empresa_partida_electronica": _texto(getattr(empresa, "partida_electronica", None)),
        "empresa_oficina_registral": _texto(getattr(empresa, "oficina_registral", None)),
        "pais_nombre": _texto(getattr(pais, "nombre", None), default="Ecuador"),
        "moneda_simbolo": simbolo,
    }
    return ctx, simbolo, _read_logo_bytes(empresa)


def construir_contexto_asignacion(asignacion) -> tuple[dict, list[dict], bytes | None]:
    colaborador = asignacion.colaborador
    empresa = colaborador.empresa
    empresa_ctx, simbolo, logo_bytes = _construir_contexto_empresa(empresa)

    fecha = asignacion.fecha_asignacion or timezone.localdate()
    if hasattr(fecha, "date"):
        fecha = fecha.date()

    detalles = list(
        asignacion.detalles.select_related(
            "activo__tipo_activo",
            "activo__estado_activo",
            "activo__proveedor_propietario",
        )
        .prefetch_related(
            "activo__valores_atributos__atributo",
            "activo__valores_atributos__valor_opcion",
        )
        .order_by("orden", "id")
    )

    valor_total = Decimal("0.00")
    filas_activos = []
    for idx, detalle in enumerate(detalles, start=1):
        activo = detalle.activo
        if activo.valor is not None:
            valor_total += Decimal(activo.valor)
        obs_partes = []
        titularidad = getattr(activo, "observacion_titularidad_acta", "")
        if titularidad:
            obs_partes.append(titularidad)
        if getattr(activo, "observaciones", ""):
            obs_partes.append(str(activo.observaciones).strip())
        filas_activos.append(
            {
                "activo_item": str(idx),
                "activo_codigo": _texto(activo.codigo),
                "activo_tipo": _texto(getattr(activo.tipo_activo, "nombre", None)),
                "activo_marca": _texto(activo.marca),
                "activo_modelo": _texto(activo.modelo),
                "activo_serie": _texto(activo.serie),
                "activo_codigo_sap": _texto(activo.codigo_sap),
                "activo_estado": _texto(getattr(activo.estado_activo, "nombre", None)),
                "activo_valor": _formatear_monto(activo.valor, simbolo),
                "activo_caracteristicas": _texto(detalle.caracteristicas_acta),
                "activo_observaciones": " · ".join(obs_partes) or "-",
            }
        )

    usuario_entrega = getattr(asignacion, "usuario_responsable", None)
    perfil_usuario = getattr(usuario_entrega, "perfil", None) if usuario_entrega else None

    ceco_obj = getattr(asignacion, "centro_costo", None) or getattr(colaborador, "centro_costo", None)
    ceco_txt = f"{ceco_obj.codigo} - {ceco_obj.nombre}" if ceco_obj else "-"

    fecha_ing = getattr(colaborador, "fecha_ingreso", None)
    fecha_ing_txt = fecha_ing.strftime("%d/%m/%Y") if fecha_ing else "-"
    fecha_ing_larga = _formatear_fecha_larga(fecha_ing) if fecha_ing else "-"

    contexto = {
        **empresa_ctx,
        "colaborador_nombre": _texto(asignacion.nombre_colaborador_completo),
        "colaborador_nombres": _texto(colaborador.nombres),
        "colaborador_apellidos": _texto(colaborador.apellidos),
        "colaborador_cedula": _texto(colaborador.cedula),
        "colaborador_direccion": _texto(getattr(colaborador, "direccion_domicilio", None)),
        "colaborador_fecha_ingreso": fecha_ing_txt,
        "colaborador_fecha_ingreso_larga": fecha_ing_larga,
        "colaborador_correo": _texto(colaborador.correo_corporativo),
        "colaborador_cargo": _texto(getattr(colaborador.cargo, "nombre", None)),
        "colaborador_area": _texto(getattr(colaborador.area, "nombre", None)),
        "colaborador_ubicacion": _texto(getattr(colaborador.ubicacion, "nombre", None)),
        "colaborador_ceco": ceco_txt,
        "codigo_asignacion": _texto(asignacion.codigo_asignacion or f"ASG-{asignacion.pk}"),
        "fecha_entrega": fecha.strftime("%d/%m/%Y"),
        "fecha_entrega_larga": _formatear_fecha_larga(fecha),
        "fecha_entrega_dia": str(fecha.day),
        "fecha_entrega_mes": MESES_ES[fecha.month],
        "fecha_entrega_anio": str(fecha.year),
        "total_activos": str(len(filas_activos)),
        "valor_total_activos": _formatear_monto(valor_total, simbolo),
        "observaciones_asignacion": _texto(
            getattr(asignacion, "observaciones_entrega", ""), default="Sin observaciones."
        ),
        "usuario_entrega": _texto(
            (usuario_entrega.get_full_name() or usuario_entrega.get_username())
            if usuario_entrega
            else ""
        ),
        "cargo_usuario_entrega": _texto(getattr(perfil_usuario, "cargo_visible", "")),
    }
    return contexto, filas_activos, logo_bytes


def generar_convenio_entrega_pdf(asignacion, plantilla=None) -> tuple[bytes, dict]:
    """Genera el convenio de entrega .docx y lo convierte automáticamente a .pdf."""
    empresa = asignacion.colaborador.empresa
    plantilla_activa = plantilla or resolver_plantilla_convenio(
        empresa, tipo=ActaEntrega.TipoActa.ENTREGA
    )
    if plantilla_activa is None or not plantilla_activa.archivo:
        nombre_emp = getattr(empresa, "nombre", "sin empresa")
        raise ValueError(
            f'El modo Convenio PDF está activo para "{nombre_emp}", pero no existe ninguna '
            "plantilla .docx activa (de empresa, país o global). Sube una plantilla en Admin2 > Convenios y Actas."
        )

    contexto, filas_activos, logo_bytes = construir_contexto_asignacion(asignacion)
    docx_bytes = renderizar_convenio_docx(
        plantilla_activa.archivo,
        contexto,
        filas_activos,
        logo_bytes=logo_bytes,
    )
    pdf_bytes = convertir_docx_a_pdf(docx_bytes)
    meta = {
        "plantilla_id": plantilla_activa.pk,
        "plantilla_nombre": plantilla_activa.nombre,
        "plantilla_version": plantilla_activa.version,
        "formato": "PDF",
    }
    return pdf_bytes, meta


def generar_convenio_prueba_pdf(plantilla: PlantillaConvenio, empresa) -> bytes:
    """Genera un PDF de vista previa usando los datos y logo reales de una empresa + datos de muestra."""
    empresa_ctx, simbolo, logo_bytes = _construir_contexto_empresa(empresa)
    hoy = timezone.localdate()
    doc_ejemplo = "0912345678" if simbolo == "$" else "45678912"

    contexto = {
        **empresa_ctx,
        "colaborador_nombre": "Ana María Pérez López (Prueba)",
        "colaborador_nombres": "Ana María",
        "colaborador_apellidos": "Pérez López",
        "colaborador_cedula": doc_ejemplo,
        "colaborador_direccion": "Av. Primavera 123, Distrito de Surco, Lima",
        "colaborador_fecha_ingreso": "15/01/2026",
        "colaborador_fecha_ingreso_larga": "15 de enero de 2026",
        "colaborador_correo": "ana.perez@empresa.com",
        "colaborador_cargo": "Analista de Operaciones",
        "colaborador_area": "Tecnología de la Información",
        "colaborador_ubicacion": empresa_ctx["empresa_ciudad"],
        "colaborador_ceco": "CECO-PRUEBA-01",
        "codigo_asignacion": "ASG-PRUEBA-0001",
        "fecha_entrega": hoy.strftime("%d/%m/%Y"),
        "fecha_entrega_larga": _formatear_fecha_larga(hoy),
        "fecha_entrega_dia": str(hoy.day),
        "fecha_entrega_mes": MESES_ES[hoy.month],
        "fecha_entrega_anio": str(hoy.year),
        "total_activos": "2",
        "valor_total_activos": _formatear_monto(Decimal("1530.00"), simbolo),
        "observaciones_asignacion": "Documento de vista previa generado con datos ficticios.",
        "usuario_entrega": "Soporte TI",
        "cargo_usuario_entrega": "Administrador de Activos TI",
    }
    filas_activos = [
        {
            "activo_item": "1",
            "activo_codigo": "LP-00001",
            "activo_tipo": "Laptop",
            "activo_marca": "Dell",
            "activo_modelo": "Latitude 5440",
            "activo_serie": "SN-DEMO-5440",
            "activo_codigo_sap": "SAP-10001",
            "activo_estado": "Asignado",
            "activo_valor": _formatear_monto(Decimal("1250.00"), simbolo),
            "activo_caracteristicas": "Intel Core i7 · 16 GB RAM · 512 GB SSD · Windows 11 Pro",
            "activo_observaciones": "Incluye cargador original y maletín",
        },
        {
            "activo_item": "2",
            "activo_codigo": "MN-00008",
            "activo_tipo": "Monitor",
            "activo_marca": "Dell",
            "activo_modelo": "P2422H 24\"",
            "activo_serie": "SN-DEMO-2422",
            "activo_codigo_sap": "-",
            "activo_estado": "Asignado",
            "activo_valor": _formatear_monto(Decimal("280.00"), simbolo),
            "activo_caracteristicas": "Full HD 24 pulgadas · HDMI / DisplayPort",
            "activo_observaciones": "Cable HDMI incluido",
        },
    ]

    docx_bytes = renderizar_convenio_docx(
        plantilla.archivo,
        contexto,
        filas_activos,
        logo_bytes=logo_bytes,
    )
    return convertir_docx_a_pdf(docx_bytes)


def generar_plantilla_base_docx() -> bytes:
    """Genera un archivo .docx modelo listo para descargar, editar en Word y volver a subir."""
    doc = Document()
    for section in doc.sections:
        section.top_margin = Cm(2.0)
        section.bottom_margin = Cm(2.0)
        section.left_margin = Cm(2.2)
        section.right_margin = Cm(2.2)

    # Encabezado con logo y código
    header_table = doc.add_table(rows=1, cols=2)
    header_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    c0, c1 = header_table.rows[0].cells
    c0.paragraphs[0].text = "{{ empresa_logo }}"
    p_title = c1.paragraphs[0]
    p_title.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r1 = p_title.add_run("CONVENIO DE ENTREGA Y RESPONSABILIDAD DE EQUIPOS TI\n")
    r1.bold = True
    r1.font.size = Pt(11)
    r1.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)
    r2 = p_title.add_run("Código: {{ codigo_asignacion }} · Fecha: {{ fecha_entrega }}")
    r2.font.size = Pt(9)
    r2.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    doc.add_paragraph("")

    # Introducción con datos del empleador y colaborador
    intro = doc.add_paragraph()
    intro.add_run(
        "En la ciudad de {{ empresa_ciudad }}, a los {{ fecha_entrega_larga }}, comparecen por una parte "
    )
    r_emp = intro.add_run("{{ empresa_razon_social }}")
    r_emp.bold = True
    intro.add_run(
        ", con RUC {{ empresa_ruc }}, domiciliada en {{ empresa_direccion }}, representada legalmente por "
        "{{ empresa_representante }} ({{ empresa_cargo_representante }}), en adelante EL EMPLEADOR; y por otra parte "
    )
    r_col = intro.add_run("{{ colaborador_nombre }}")
    r_col.bold = True
    intro.add_run(
        ", portador(a) del documento {{ colaborador_cedula }}, quien desempeña el cargo de {{ colaborador_cargo }} "
        "en el área de {{ colaborador_area }} (CECO: {{ colaborador_ceco }}), en adelante EL COLABORADOR."
    )

    h_emp = doc.add_paragraph()
    r_he = h_emp.add_run("1. DATOS GENERALES")
    r_he.bold = True
    r_he.font.size = Pt(10.5)

    info_table = doc.add_table(rows=4, cols=2)
    info_table.style = "Table Grid"
    datos_resumen = (
        ("Empleador / Razón social", "{{ empresa_razon_social }} (RUC: {{ empresa_ruc }})"),
        ("Colaborador / Documento", "{{ colaborador_nombre }} · {{ colaborador_cedula }}"),
        ("Cargo / Área / Correo", "{{ colaborador_cargo }} · {{ colaborador_area }} · {{ colaborador_correo }}"),
        ("Ubicación / Fecha entrega", "{{ colaborador_ubicacion }} · {{ fecha_entrega }}"),
    )
    for idx, (label, val) in enumerate(datos_resumen):
        p_l = info_table.rows[idx].cells[0].paragraphs[0]
        rl = p_l.add_run(label)
        rl.bold = True
        rl.font.size = Pt(9)
        p_v = info_table.rows[idx].cells[1].paragraphs[0]
        rv = p_v.add_run(val)
        rv.font.size = Pt(9)

    doc.add_paragraph("")
    h_eq = doc.add_paragraph()
    r_hq = h_eq.add_run("2. DETALLE DE EQUIPOS ENTREGADOS ({{ total_activos }} activo(s))")
    r_hq.bold = True
    r_hq.font.size = Pt(10.5)

    eq_table = doc.add_table(rows=2, cols=6)
    eq_table.style = "Table Grid"
    headers = ("#", "Código / Tipo", "Marca y Modelo", "Serie / SAP", "Valor", "Características / Obs.")
    placeholders = (
        "{{ activo_item }}",
        "{{ activo_codigo }}\n{{ activo_tipo }}",
        "{{ activo_marca }} {{ activo_modelo }}",
        "S/N: {{ activo_serie }}\nSAP: {{ activo_codigo_sap }}",
        "{{ activo_valor }}",
        "{{ activo_caracteristicas }}\n{{ activo_observaciones }}",
    )
    for col_i, h_text in enumerate(headers):
        p = eq_table.rows[0].cells[col_i].paragraphs[0]
        r = p.add_run(h_text)
        r.bold = True
        r.font.size = Pt(8.5)
    for col_i, ph in enumerate(placeholders):
        p = eq_table.rows[1].cells[col_i].paragraphs[0]
        r = p.add_run(ph)
        r.font.size = Pt(8.5)

    p_tot = doc.add_paragraph()
    p_tot.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    rt = p_tot.add_run("Valor referencial total: {{ valor_total_activos }}")
    rt.bold = True
    rt.font.size = Pt(9.5)

    h_cl = doc.add_paragraph()
    r_cl = h_cl.add_run("3. COMPROMISO DE CUSTODIA Y USO")
    r_cl.bold = True
    r_cl.font.size = Pt(10.5)

    doc.add_paragraph(
        "EL COLABORADOR declara recibir los equipos detallados en buen estado de funcionamiento y se compromete a "
        "utilizarlos exclusivamente para fines laborales, custodiarlos con diligencia, reportar de inmediato cualquier "
        "falla, pérdida o sustracción al área de TI y devolverlos cuando EL EMPLEADOR lo requiera o al término de la "
        "relación laboral."
    )
    doc.add_paragraph("Observaciones: {{ observaciones_asignacion }}")
    doc.add_paragraph("")

    # Firmas
    sig_table = doc.add_table(rows=2, cols=2)
    sig_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for c in sig_table.rows[0].cells:
        p = c.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run("\n\n____________________________________")

    p_f0 = sig_table.rows[1].cells[0].paragraphs[0]
    p_f0.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_f0.add_run("ENTREGA CONFORME (TI)\n{{ usuario_entrega }}\n{{ cargo_usuario_entrega }}").font.size = Pt(9)

    p_f1 = sig_table.rows[1].cells[1].paragraphs[0]
    p_f1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_f1.add_run("RECIBE CONFORME (COLABORADOR)\n{{ colaborador_nombre }}\nDoc: {{ colaborador_cedula }}").font.size = Pt(9)

    out = BytesIO()
    doc.save(out)
    return out.getvalue()
