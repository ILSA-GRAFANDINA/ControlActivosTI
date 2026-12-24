"""Motor reutilizable de importación masiva por Excel (plantillas, Dry-Run y guardado atómico)."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from apps.activos.models import Activo
from apps.auditoria.models import RegistroAuditoria
from apps.auditoria.services import registrar_evento
from apps.catalogos.models import (
    Area,
    Cargo,
    CentroCosto,
    Empresa,
    EstadoActivo,
    Pais,
    TipoActivo,
    Ubicacion,
    UbicacionFisicaActivo,
)
from apps.colaboradores.models import Colaborador
from apps.proveedores.models import Proveedor

MAX_IMPORT_FILE_SIZE = 5 * 1024 * 1024  # 5 MB
MAX_IMPORT_ROWS = 1000
TEMPLATE_DATA_ROWS = 500


class ImportacionError(Exception):
    """Error controlado en la carga o validación de archivos Excel."""


@dataclass(frozen=True)
class ColumnSpec:
    key: str
    header: str
    required: bool = False
    text_format: bool = False
    width: int = 22
    dropdown_key: str | None = None
    help_text: str = ""
    example: str = ""


IMPORT_TABS = (
    {
        "slug": "colaboradores",
        "title": "Colaboradores",
        "sheet_name": "Colaboradores",
        "description": "Carga masiva de personal con validación de cédula/DNI y catálogos del país.",
        "required_perm": None,
        "columns": (
            ColumnSpec("nombres", "Nombres *", required=True, width=22, help_text="Nombres completos.", example="Ana María"),
            ColumnSpec("apellidos", "Apellidos *", required=True, width=22, help_text="Apellidos completos.", example="Pérez López"),
            ColumnSpec("cedula", "Cédula / DNI *", required=True, text_format=True, width=18, help_text="Documento único (10 dígitos EC / 8 dígitos PE). Formato texto para conservar ceros.", example="0912345678"),
            ColumnSpec("correo_corporativo", "Correo corporativo *", required=True, width=28, help_text="Correo válido (puede repetirse si comparten buzón).", example="ana.perez@empresa.com"),
            ColumnSpec("empresa", "Empresa *", required=True, width=22, dropdown_key="empresas", help_text="Empresa activa del país."),
            ColumnSpec("cargo", "Cargo *", required=True, width=22, dropdown_key="cargos", help_text="Cargo activo del catálogo."),
            ColumnSpec("area", "Área *", required=True, width=22, dropdown_key="areas", help_text="Área activa del país."),
            ColumnSpec("ubicacion", "Ubicación", required=False, width=22, dropdown_key="ubicaciones", help_text="Opcional. Sede/ubicación del país."),
            ColumnSpec("centro_costo", "Centro de costo (Código)", required=False, text_format=True, width=24, dropdown_key="centros_costo", help_text="Opcional. Código exacto del CECO de la empresa."),
            ColumnSpec("estado", "Estado", required=False, width=16, dropdown_key="estados_colaborador", help_text="ACTIVO (por defecto), INACTIVO o DESVINCULADO.", example="ACTIVO"),
            ColumnSpec("fecha_ingreso", "Fecha de ingreso *", required=True, width=18, help_text="Formato YYYY-MM-DD o fecha de Excel.", example="2026-01-15"),
            ColumnSpec("direccion_domicilio", "Dirección domiciliaria", required=False, width=32, help_text="Opcional. Domicilio del colaborador para convenios de entrega.", example="Av. Primavera 123, Surco"),
            ColumnSpec("observaciones", "Observaciones", required=False, width=30, help_text="Notas opcionales."),
        ),
    },
    {
        "slug": "activos-tangibles",
        "title": "Activos Tangibles",
        "sheet_name": "Activos_Tangibles",
        "description": "Equipos físicos (laptops, PCs, monitores, servidores) con ubicación física obligatoria.",
        "required_perm": "activos.add_activo",
        "columns": (
            ColumnSpec("empresa", "Empresa *", required=True, width=22, dropdown_key="empresas", help_text="Empresa propietaria u operadora en el país."),
            ColumnSpec("tipo_activo", "Tipo de activo *", required=True, width=22, dropdown_key="tipos_tangibles", help_text="Tipo tangible activo (ej. Laptop, PC, Monitor)."),
            ColumnSpec("marca", "Marca *", required=True, width=18, help_text="Marca del equipo.", example="Dell"),
            ColumnSpec("modelo", "Modelo *", required=True, width=22, help_text="Modelo del equipo.", example="Latitude 5440"),
            ColumnSpec("serie", "Serie", required=False, text_format=True, width=22, help_text="Número de serie (si se deja vacío se guarda S/N).", example="SN-5440-001"),
            ColumnSpec("codigo_sap", "Código SAP", required=False, text_format=True, width=18, help_text="Opcional y único (aplica a Laptops/PCs).", example="SAP-10025"),
            ColumnSpec("ubicacion_fisica", "Ubicación física *", required=True, width=24, dropdown_key="ubicaciones_fisicas", help_text="Obligatoria para activos tangibles."),
            ColumnSpec("estado_activo", "Estado *", required=True, width=20, dropdown_key="estados_activo", help_text="Estado operativo del activo (ej. Disponible)."),
            ColumnSpec("modalidad_tenencia", "Modalidad tenencia", required=False, width=20, dropdown_key="modalidades_tenencia", help_text="PROPIO (por defecto) o ARRENDADO.", example="PROPIO"),
            ColumnSpec("proveedor", "Proveedor adquisición", required=False, width=26, dropdown_key="proveedores", help_text="Opcional. Razón social del proveedor del país."),
            ColumnSpec("proveedor_propietario", "Proveedor propietario", required=False, width=26, dropdown_key="proveedores", help_text="Obligatorio solo si Modalidad tenencia = ARRENDADO."),
            ColumnSpec("fecha_compra", "Fecha de compra", required=False, width=18, help_text="Opcional. Formato YYYY-MM-DD o fecha Excel.", example="2026-01-10"),
            ColumnSpec("valor", "Valor compra", required=False, width=16, help_text="Opcional. Monto numérico en moneda del país.", example="1250.00"),
            ColumnSpec("incluir_en_depreciacion", "Incluir depreciación", required=False, width=20, dropdown_key="si_no", help_text="Sí (por defecto) o No.", example="Sí"),
            ColumnSpec("cpu", "CPU", required=False, width=24, help_text="Opcional (Laptop/PC).", example="Intel Core i7"),
            ColumnSpec("ram", "RAM", required=False, width=14, help_text="Opcional (Laptop/PC).", example="16 GB"),
            ColumnSpec("disco", "Disco", required=False, width=18, help_text="Opcional (Laptop/PC).", example="512 GB SSD"),
            ColumnSpec("sistema_operativo", "Sistema operativo", required=False, width=22, help_text="Opcional (Laptop/PC).", example="Windows 11 Pro"),
            ColumnSpec("observaciones", "Observaciones", required=False, width=30, help_text="Notas opcionales."),
        ),
    },
    {
        "slug": "activos-intangibles",
        "title": "Activos Intangibles",
        "sheet_name": "Activos_Intangibles",
        "description": "Licencias, software, dominios y certificados (con fecha de vencimiento y sin depreciación por defecto).",
        "required_perm": "activos.add_activo",
        "columns": (
            ColumnSpec("empresa", "Empresa *", required=True, width=22, dropdown_key="empresas", help_text="Empresa titular en el país."),
            ColumnSpec("tipo_activo", "Tipo de activo *", required=True, width=22, dropdown_key="tipos_intangibles", help_text="Tipo intangible activo (ej. Licencia, Dominio, Software)."),
            ColumnSpec("marca", "Fabricante / Editor *", required=True, width=22, help_text="Fabricante o proveedor del software/servicio.", example="Microsoft"),
            ColumnSpec("modelo", "Plan / Versión *", required=True, width=24, help_text="Plan, edición o versión.", example="Microsoft 365 Business"),
            ColumnSpec("serie", "Licencia / Serie", required=False, text_format=True, width=24, help_text="Opcional. Identificador o código de licencia (vacío = S/N)."),
            ColumnSpec("estado_activo", "Estado *", required=True, width=20, dropdown_key="estados_activo", help_text="Estado operativo del activo."),
            ColumnSpec("proveedor", "Proveedor", required=False, width=26, dropdown_key="proveedores", help_text="Opcional. Razón social del proveedor del país."),
            ColumnSpec("fecha_compra", "Fecha de compra", required=False, width=18, help_text="Opcional. Formato YYYY-MM-DD o fecha Excel.", example="2026-01-01"),
            ColumnSpec("fecha_vencimiento", "Fecha de vencimiento", required=False, width=20, help_text="Opcional. Debe ser igual o posterior a Fecha de compra.", example="2027-01-01"),
            ColumnSpec("valor", "Valor compra", required=False, width=16, help_text="Opcional. Monto numérico en moneda del país.", example="240.00"),
            ColumnSpec("incluir_en_depreciacion", "Incluir depreciación", required=False, width=20, dropdown_key="si_no", help_text="No (por defecto en intangibles) o Sí.", example="No"),
            ColumnSpec("observaciones", "Observaciones", required=False, width=30, help_text="Notas opcionales."),
        ),
    },
)

IMPORT_TABS_BY_SLUG = {tab["slug"]: tab for tab in IMPORT_TABS}


def get_import_spec(slug: str) -> dict:
    spec = IMPORT_TABS_BY_SLUG.get(slug)
    if not spec:
        raise ImportacionError(f"Tipo de importación desconocido: '{slug}'.")
    return spec


def _normalize_text(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("*", " ")
    text = re.sub(r"[^a-zA-Z0-9]+", " ", text).strip().lower()
    return re.sub(r"\s+", " ", text)


def _cell_to_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Sí" if value else "No"
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value).strip()
    return str(value).strip()


def _parse_date(value, field_label: str) -> date | None:
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"{field_label} tiene una fecha inválida ('{raw}'). Usa YYYY-MM-DD o DD/MM/YYYY.")


def _parse_decimal(value, field_label: str) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    raw = str(value).strip().replace("$", "").replace("S/", "").replace(" ", "")
    if "," in raw and "." in raw:
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif "," in raw:
        partes = raw.split(",")
        if len(partes[-1]) == 2:
            raw = raw.replace(",", ".")
        else:
            raw = raw.replace(",", "")
    try:
        dec = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"{field_label} no es un monto numérico válido ('{value}').") from exc
    if dec < 0:
        raise ValueError(f"{field_label} no puede ser negativo.")
    return dec.quantize(Decimal("0.01"))


def _parse_bool(value, default: bool, field_label: str) -> bool:
    if value is None or str(value).strip() == "":
        return default
    if isinstance(value, bool):
        return value
    norm = _normalize_text(str(value))
    if norm in {"si", "s", "yes", "y", "true", "1"}:
        return True
    if norm in {"no", "n", "false", "0"}:
        return False
    raise ValueError(f"{field_label} debe ser 'Sí' o 'No' (recibido: '{value}').")


def _get_catalog_lists_for_pais(pais: Pais) -> dict[str, list[str]]:
    return {
        "empresas": list(
            Empresa.objects.filter(pais=pais, activo=True)
            .order_by("nombre")
            .values_list("nombre", flat=True)
        ),
        "cargos": list(
            Cargo.objects.filter(activo=True)
            .order_by("nombre")
            .values_list("nombre", flat=True)
        ),
        "areas": list(
            Area.objects.filter(pais=pais, activo=True)
            .order_by("nombre")
            .values_list("nombre", flat=True)
        ),
        "ubicaciones": list(
            Ubicacion.objects.filter(pais=pais, activo=True)
            .order_by("nombre")
            .values_list("nombre", flat=True)
        ),
        "centros_costo": list(
            CentroCosto.objects.filter(empresa__pais=pais, activo=True)
            .order_by("codigo")
            .values_list("codigo", flat=True)
        ),
        "estados_colaborador": [c[0] for c in Colaborador.EstadoColaborador.choices],
        "tipos_tangibles": list(
            TipoActivo.objects.filter(naturaleza=TipoActivo.Naturaleza.TANGIBLE, activo=True)
            .order_by("nombre")
            .values_list("nombre", flat=True)
        ),
        "tipos_intangibles": list(
            TipoActivo.objects.filter(naturaleza=TipoActivo.Naturaleza.INTANGIBLE, activo=True)
            .order_by("nombre")
            .values_list("nombre", flat=True)
        ),
        "ubicaciones_fisicas": list(
            UbicacionFisicaActivo.objects.filter(pais=pais, activo=True)
            .order_by("nombre")
            .values_list("nombre", flat=True)
        ),
        "estados_activo": list(
            EstadoActivo.objects.filter(activo=True)
            .order_by("nombre")
            .values_list("nombre", flat=True)
        ),
        "modalidades_tenencia": [c[0] for c in Activo.ModalidadTenencia.choices],
        "proveedores": list(
            Proveedor.objects.filter(pais_operacion=pais, activo=True)
            .order_by("razon_social")
            .values_list("razon_social", flat=True)
        ),
        "si_no": ["Sí", "No"],
    }


def build_template_workbook(slug: str, pais: Pais) -> tuple[bytes, str]:
    """Genera una plantilla .xlsx lista para llenar, con catálogos del país en hoja oculta."""
    spec = get_import_spec(slug)
    columns: tuple[ColumnSpec, ...] = spec["columns"]
    catalogs = _get_catalog_lists_for_pais(pais)

    wb = Workbook()
    ws = wb.active
    ws.title = spec["sheet_name"]
    ws.freeze_panes = "A2"

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    req_fill = PatternFill(start_color="0E7490", end_color="0E7490", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    ws_cat = wb.create_sheet(title="_Catalogos")
    catalog_ranges: dict[str, str] = {}
    cat_col_idx = 1
    used_dropdown_keys = []
    for col in columns:
        if col.dropdown_key and col.dropdown_key not in used_dropdown_keys:
            used_dropdown_keys.append(col.dropdown_key)

    for dkey in used_dropdown_keys:
        values = catalogs.get(dkey, [])
        col_letter = get_column_letter(cat_col_idx)
        ws_cat.cell(row=1, column=cat_col_idx, value=dkey)
        for row_idx, val in enumerate(values, start=2):
            cell = ws_cat.cell(row=row_idx, column=cat_col_idx, value=val)
            cell.number_format = "@"
        if values:
            last_row = len(values) + 1
            catalog_ranges[dkey] = f"=_Catalogos!${col_letter}$2:${col_letter}${last_row}"
        cat_col_idx += 1
    ws_cat.sheet_state = "hidden"

    for col_idx, col in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=col_idx, value=col.header)
        cell.font = header_font
        cell.fill = req_fill if col.required else header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = col.width

        if col.text_format:
            for r in range(2, TEMPLATE_DATA_ROWS + 2):
                ws.cell(row=r, column=col_idx).number_format = "@"

        if col.dropdown_key and col.dropdown_key in catalog_ranges:
            dv = DataValidation(
                type="list",
                formula1=catalog_ranges[col.dropdown_key],
                allow_blank=not col.required,
            )
            dv.errorTitle = "Valor no válido"
            dv.error = f"Selecciona un valor de la lista para '{col.header}'."
            ws.add_data_validation(dv)
            dv.add(f"{col_letter}2:{col_letter}{TEMPLATE_DATA_ROWS + 1}")

    ws.row_dimensions[1].height = 28

    # Hoja de instrucciones claras para el usuario
    ws_info = wb.create_sheet(title="Instrucciones")
    ws_info["A1"] = f"Plantilla de Importación Masiva — {spec['title']}"
    ws_info["A1"].font = Font(name="Calibri", size=14, bold=True, color="0F172A")
    ws_info["A2"] = (
        f"País destino: {pais.nombre} ({pais.codigo}) · Moneda: {pais.moneda_simbolo} ({pais.moneda_codigo}) "
        f"· Documento persona: {pais.longitud_documento_persona} dígitos"
    )
    ws_info["A2"].font = Font(name="Calibri", size=10, italic=True, color="475569")
    ws_info["A4"] = "Columna"
    ws_info["B4"] = "Obligatoria"
    ws_info["C4"] = "Descripción / Reglas"
    ws_info["D4"] = "Ejemplo"
    for col_i in range(1, 5):
        c = ws_info.cell(row=4, column=col_i)
        c.font = header_font
        c.fill = header_fill
    for idx, col in enumerate(columns, start=5):
        ws_info.cell(row=idx, column=1, value=col.header)
        ws_info.cell(row=idx, column=2, value="Sí" if col.required else "Opcional")
        ws_info.cell(row=idx, column=3, value=col.help_text)
        example_val = col.example
        if col.key == "cedula":
            example_val = "0" * (pais.longitud_documento_persona - 4) + "1234"
        elif col.dropdown_key and catalogs.get(col.dropdown_key) and not example_val:
            example_val = catalogs[col.dropdown_key][0]
        ws_info.cell(row=idx, column=4, value=example_val)

    ws_info.column_dimensions["A"].width = 28
    ws_info.column_dimensions["B"].width = 14
    ws_info.column_dimensions["C"].width = 62
    ws_info.column_dimensions["D"].width = 26

    buffer = BytesIO()
    wb.save(buffer)
    filename = f"plantilla_{spec['slug']}_{pais.codigo.lower()}.xlsx"
    return buffer.getvalue(), filename


def _build_lookup_maps(pais: Pais) -> dict:
    empresas = {
        _normalize_text(e.nombre): e
        for e in Empresa.objects.filter(pais=pais, activo=True)
    }
    cargos = {_normalize_text(c.nombre): c for c in Cargo.objects.filter(activo=True)}
    areas = {_normalize_text(a.nombre): a for a in Area.objects.filter(pais=pais, activo=True)}
    ubicaciones = {
        _normalize_text(u.nombre): u
        for u in Ubicacion.objects.filter(pais=pais, activo=True)
    }
    cecos = {
        c.codigo.strip().upper(): c
        for c in CentroCosto.objects.select_related("empresa").filter(
            empresa__pais=pais, activo=True
        )
    }
    tipos_tangibles = {
        _normalize_text(t.nombre): t
        for t in TipoActivo.objects.filter(naturaleza=TipoActivo.Naturaleza.TANGIBLE, activo=True)
    }
    tipos_intangibles = {
        _normalize_text(t.nombre): t
        for t in TipoActivo.objects.filter(naturaleza=TipoActivo.Naturaleza.INTANGIBLE, activo=True)
    }
    ubicaciones_fisicas = {
        _normalize_text(u.nombre): u
        for u in UbicacionFisicaActivo.objects.filter(pais=pais, activo=True)
    }
    estados_activo = {
        _normalize_text(e.nombre): e for e in EstadoActivo.objects.filter(activo=True)
    }
    proveedores = {
        _normalize_text(p.razon_social): p
        for p in Proveedor.objects.filter(pais_operacion=pais, activo=True)
    }
    return {
        "empresas": empresas,
        "cargos": cargos,
        "areas": areas,
        "ubicaciones": ubicaciones,
        "cecos": cecos,
        "tipos_tangibles": tipos_tangibles,
        "tipos_intangibles": tipos_intangibles,
        "ubicaciones_fisicas": ubicaciones_fisicas,
        "estados_activo": estados_activo,
        "proveedores": proveedores,
    }


def _map_headers(ws, columns: tuple[ColumnSpec, ...]) -> dict[str, int]:
    header_row = [cell.value for cell in ws[1]]
    normalized_excel = {}
    for idx, raw in enumerate(header_row):
        norm = _normalize_text(raw)
        if norm and norm not in normalized_excel:
            normalized_excel[norm] = idx

    col_map: dict[str, int] = {}
    missing_required = []
    for col in columns:
        candidates = {_normalize_text(col.header), _normalize_text(col.key)}
        matched_idx = None
        for cand in candidates:
            if cand in normalized_excel:
                matched_idx = normalized_excel[cand]
                break
        if matched_idx is not None:
            col_map[col.key] = matched_idx
        elif col.required:
            missing_required.append(col.header)

    if missing_required:
        raise ImportacionError(
            "El archivo no coincide con la plantilla oficial. Faltan columnas obligatorias: "
            + ", ".join(missing_required)
        )
    return col_map


def _validate_colaborador_row(raw: dict, pais: Pais, lookups: dict, seen_cedulas: set[str]):
    errors = []
    nombres = _cell_to_str(raw.get("nombres"))
    apellidos = _cell_to_str(raw.get("apellidos"))
    cedula = _cell_to_str(raw.get("cedula"))
    correo = _cell_to_str(raw.get("correo_corporativo")).lower()
    empresa_txt = _cell_to_str(raw.get("empresa"))
    cargo_txt = _cell_to_str(raw.get("cargo"))
    area_txt = _cell_to_str(raw.get("area"))
    ubicacion_txt = _cell_to_str(raw.get("ubicacion"))
    ceco_txt = _cell_to_str(raw.get("centro_costo")).upper()
    estado_txt = _cell_to_str(raw.get("estado")).upper() or Colaborador.EstadoColaborador.ACTIVO
    direccion_domicilio = _cell_to_str(raw.get("direccion_domicilio"))
    observaciones = _cell_to_str(raw.get("observaciones"))

    if not nombres:
        errors.append("Nombres es obligatorio.")
    if not apellidos:
        errors.append("Apellidos es obligatorio.")
    if not cedula:
        errors.append("Cédula / DNI es obligatorio.")
    else:
        etiqueta_doc = "DNI" if pais.codigo == "PE" else "cédula"
        if not re.fullmatch(rf"\d{{{pais.longitud_documento_persona}}}", cedula):
            errors.append(
                f"El/La {etiqueta_doc} '{cedula}' debe tener exactamente "
                f"{pais.longitud_documento_persona} dígitos."
            )
        if cedula in seen_cedulas:
            errors.append(f"La cédula/DNI '{cedula}' está repetida dentro del mismo archivo.")
        elif Colaborador.objects.filter(cedula=cedula).exists():
            errors.append(f"Ya existe un colaborador registrado con la cédula/DNI '{cedula}'.")
        seen_cedulas.add(cedula)

    if not correo:
        errors.append("Correo corporativo es obligatorio.")
    else:
        try:
            validate_email(correo)
        except ValidationError:
            errors.append(f"El correo '{correo}' no tiene un formato válido.")

    empresa = lookups["empresas"].get(_normalize_text(empresa_txt))
    if not empresa_txt:
        errors.append("Empresa es obligatoria.")
    elif empresa is None:
        errors.append(f"La empresa '{empresa_txt}' no existe o está inactiva en {pais.nombre}.")

    cargo = lookups["cargos"].get(_normalize_text(cargo_txt))
    if not cargo_txt:
        errors.append("Cargo es obligatorio.")
    elif cargo is None:
        errors.append(f"El cargo '{cargo_txt}' no existe o está inactivo.")

    area = lookups["areas"].get(_normalize_text(area_txt))
    if not area_txt:
        errors.append("Área es obligatoria.")
    elif area is None:
        errors.append(f"El área '{area_txt}' no existe o está inactiva en {pais.nombre}.")

    ubicacion = None
    if ubicacion_txt:
        ubicacion = lookups["ubicaciones"].get(_normalize_text(ubicacion_txt))
        if ubicacion is None:
            errors.append(
                f"La ubicación '{ubicacion_txt}' no existe o está inactiva en {pais.nombre}."
            )

    ceco = None
    if ceco_txt:
        ceco = lookups["cecos"].get(ceco_txt)
        if ceco is None:
            errors.append(
                f"El centro de costo '{ceco_txt}' no existe o está inactivo en {pais.nombre}."
            )
        elif empresa is not None and ceco.empresa_id != empresa.pk:
            errors.append(
                f"El centro de costo '{ceco_txt}' pertenece a '{ceco.empresa.nombre}', "
                f"no a '{empresa.nombre}'."
            )

    if estado_txt not in Colaborador.EstadoColaborador.values:
        errors.append(
            f"Estado '{estado_txt}' inválido. Usa: {', '.join(Colaborador.EstadoColaborador.values)}."
        )

    fecha_ingreso = None
    try:
        fecha_ingreso = _parse_date(raw.get("fecha_ingreso"), "Fecha de ingreso")
        if fecha_ingreso is None:
            errors.append("Fecha de ingreso es obligatoria.")
    except ValueError as exc:
        errors.append(str(exc))

    if not errors:
        instancia = Colaborador(
            nombres=nombres[:100],
            apellidos=apellidos[:100],
            cedula=cedula[:20],
            correo_corporativo=correo,
            empresa=empresa,
            cargo=cargo,
            area=area,
            ubicacion=ubicacion,
            centro_costo=ceco,
            estado=estado_txt,
            fecha_ingreso=fecha_ingreso,
            direccion_domicilio=direccion_domicilio[:255],
            observaciones=observaciones,
        )
        try:
            instancia.full_clean()
        except ValidationError as exc:
            for field, msgs in exc.message_dict.items():
                for msg in msgs:
                    errors.append(f"{field}: {msg}")

    payload = None
    if not errors:
        payload = {
            "nombres": nombres[:100],
            "apellidos": apellidos[:100],
            "cedula": cedula[:20],
            "correo_corporativo": correo,
            "empresa_id": empresa.pk,
            "cargo_id": cargo.pk,
            "area_id": area.pk,
            "ubicacion_id": ubicacion.pk if ubicacion else None,
            "centro_costo_id": ceco.pk if ceco else None,
            "estado": estado_txt,
            "fecha_ingreso": fecha_ingreso.isoformat(),
            "direccion_domicilio": direccion_domicilio[:255],
            "observaciones": observaciones,
        }

    resumen = f"{apellidos}, {nombres} · {cedula} ({empresa_txt or '-'})"
    return resumen, errors, payload


def _validate_activo_row(
    raw: dict,
    *,
    naturaleza: str,
    pais: Pais,
    lookups: dict,
    seen_sap: set[str],
):
    errors = []
    es_tangible = naturaleza == Activo.Naturaleza.TANGIBLE

    empresa_txt = _cell_to_str(raw.get("empresa"))
    tipo_txt = _cell_to_str(raw.get("tipo_activo"))
    marca = _cell_to_str(raw.get("marca"))
    modelo = _cell_to_str(raw.get("modelo"))
    serie = _cell_to_str(raw.get("serie")) or "S/N"
    codigo_sap = _cell_to_str(raw.get("codigo_sap")).upper() if es_tangible else ""
    ubicacion_txt = _cell_to_str(raw.get("ubicacion_fisica")) if es_tangible else ""
    estado_txt = _cell_to_str(raw.get("estado_activo"))
    modalidad_txt = (
        (_cell_to_str(raw.get("modalidad_tenencia")).upper() or Activo.ModalidadTenencia.PROPIO)
        if es_tangible
        else Activo.ModalidadTenencia.PROPIO
    )
    proveedor_txt = _cell_to_str(raw.get("proveedor"))
    prov_prop_txt = _cell_to_str(raw.get("proveedor_propietario")) if es_tangible else ""
    cpu = _cell_to_str(raw.get("cpu")) if es_tangible else ""
    ram = _cell_to_str(raw.get("ram")) if es_tangible else ""
    disco = _cell_to_str(raw.get("disco")) if es_tangible else ""
    so = _cell_to_str(raw.get("sistema_operativo")) if es_tangible else ""
    observaciones = _cell_to_str(raw.get("observaciones"))

    empresa = lookups["empresas"].get(_normalize_text(empresa_txt))
    if not empresa_txt:
        errors.append("Empresa es obligatoria.")
    elif empresa is None:
        errors.append(f"La empresa '{empresa_txt}' no existe o está inactiva en {pais.nombre}.")

    tipos_map = lookups["tipos_tangibles"] if es_tangible else lookups["tipos_intangibles"]
    tipo_activo = tipos_map.get(_normalize_text(tipo_txt))
    if not tipo_txt:
        errors.append("Tipo de activo es obligatorio.")
    elif tipo_activo is None:
        etiqueta_nat = "tangible" if es_tangible else "intangible"
        errors.append(f"El tipo '{tipo_txt}' no existe como activo {etiqueta_nat} activo.")

    if not marca:
        errors.append("Marca / Fabricante es obligatorio.")
    if not modelo:
        errors.append("Modelo / Plan es obligatorio.")

    ubicacion_fisica = None
    if es_tangible:
        if not ubicacion_txt:
            errors.append("Ubicación física es obligatoria para activos tangibles.")
        else:
            ubicacion_fisica = lookups["ubicaciones_fisicas"].get(_normalize_text(ubicacion_txt))
            if ubicacion_fisica is None:
                errors.append(
                    f"La ubicación física '{ubicacion_txt}' no existe o está inactiva en {pais.nombre}."
                )

    estado_activo = lookups["estados_activo"].get(_normalize_text(estado_txt))
    if not estado_txt:
        errors.append("Estado es obligatorio.")
    elif estado_activo is None:
        errors.append(f"El estado '{estado_txt}' no existe o está inactivo.")

    if modalidad_txt not in Activo.ModalidadTenencia.values:
        errors.append(
            f"Modalidad tenencia '{modalidad_txt}' inválida. Usa: PROPIO o ARRENDADO."
        )

    proveedor = None
    if proveedor_txt:
        proveedor = lookups["proveedores"].get(_normalize_text(proveedor_txt))
        if proveedor is None:
            errors.append(
                f"El proveedor '{proveedor_txt}' no existe o está inactivo en {pais.nombre}."
            )

    proveedor_propietario = None
    if prov_prop_txt:
        proveedor_propietario = lookups["proveedores"].get(_normalize_text(prov_prop_txt))
        if proveedor_propietario is None:
            errors.append(
                f"El proveedor propietario '{prov_prop_txt}' no existe o está inactivo en {pais.nombre}."
            )
    elif modalidad_txt == Activo.ModalidadTenencia.ARRENDADO:
        errors.append("Proveedor propietario es obligatorio cuando Modalidad tenencia = ARRENDADO.")

    if codigo_sap:
        if codigo_sap in seen_sap:
            errors.append(f"El Código SAP '{codigo_sap}' está repetido en el mismo archivo.")
        elif Activo.objects.filter(codigo_sap__iexact=codigo_sap).exists():
            errors.append(f"Ya existe un activo registrado con el Código SAP '{codigo_sap}'.")
        seen_sap.add(codigo_sap)

    fecha_compra = None
    try:
        fecha_compra = _parse_date(raw.get("fecha_compra"), "Fecha de compra")
    except ValueError as exc:
        errors.append(str(exc))

    fecha_vencimiento = None
    if not es_tangible:
        try:
            fecha_vencimiento = _parse_date(raw.get("fecha_vencimiento"), "Fecha de vencimiento")
        except ValueError as exc:
            errors.append(str(exc))

    valor = None
    try:
        valor = _parse_decimal(raw.get("valor"), "Valor compra")
    except ValueError as exc:
        errors.append(str(exc))

    default_depreciacion = es_tangible
    incluir_depreciacion = default_depreciacion
    try:
        incluir_depreciacion = _parse_bool(
            raw.get("incluir_en_depreciacion"),
            default=default_depreciacion,
            field_label="Incluir depreciación",
        )
    except ValueError as exc:
        errors.append(str(exc))

    if not errors:
        instancia = Activo(
            naturaleza=naturaleza,
            tipo_activo=tipo_activo,
            empresa=empresa,
            ubicacion_fisica=ubicacion_fisica,
            proveedor=proveedor,
            modalidad_tenencia=modalidad_txt,
            proveedor_propietario=proveedor_propietario,
            marca=marca[:80],
            modelo=modelo[:80],
            serie=serie[:120],
            codigo_sap=codigo_sap[:30] if codigo_sap else None,
            cpu=cpu[:150],
            ram=ram[:50],
            disco=disco[:80],
            sistema_operativo=so[:50],
            fecha_compra=fecha_compra,
            fecha_vencimiento=fecha_vencimiento,
            valor=valor,
            incluir_en_depreciacion=incluir_depreciacion,
            estado_activo=estado_activo,
            observaciones=observaciones,
        )
        instancia.limpiar_especificaciones_no_aplicables()
        instancia.limpiar_codigo_sap_no_aplicable()
        try:
            instancia.full_clean(exclude=["codigo"])
        except ValidationError as exc:
            for field, msgs in exc.message_dict.items():
                for msg in msgs:
                    errors.append(f"{field}: {msg}")

    payload = None
    if not errors:
        payload = {
            "naturaleza": naturaleza,
            "tipo_activo_id": tipo_activo.pk,
            "empresa_id": empresa.pk,
            "ubicacion_fisica_id": ubicacion_fisica.pk if ubicacion_fisica else None,
            "proveedor_id": proveedor.pk if proveedor else None,
            "modalidad_tenencia": modalidad_txt,
            "proveedor_propietario_id": (
                proveedor_propietario.pk if proveedor_propietario else None
            ),
            "marca": marca[:80],
            "modelo": modelo[:80],
            "serie": serie[:120],
            "codigo_sap": codigo_sap[:30] if codigo_sap else None,
            "cpu": cpu[:150],
            "ram": ram[:50],
            "disco": disco[:80],
            "sistema_operativo": so[:50],
            "fecha_compra": fecha_compra.isoformat() if fecha_compra else None,
            "fecha_vencimiento": fecha_vencimiento.isoformat() if fecha_vencimiento else None,
            "valor": str(valor) if valor is not None else None,
            "incluir_en_depreciacion": incluir_depreciacion,
            "estado_activo_id": estado_activo.pk,
            "observaciones": observaciones,
        }

    resumen = f"{tipo_txt or '-'} · {marca} {modelo} (S/N: {serie}) · {empresa_txt or '-'}"
    return resumen, errors, payload


def analizar_archivo_importacion(slug: str, uploaded_file, pais: Pais) -> dict:
    """Ejecuta el Dry-Run completo del archivo .xlsx sin escribir en la base de datos."""
    spec = get_import_spec(slug)
    filename = getattr(uploaded_file, "name", "archivo.xlsx") or "archivo.xlsx"
    if not filename.lower().endswith(".xlsx"):
        raise ImportacionError("Solo se admiten archivos en formato Excel (.xlsx).")

    size = getattr(uploaded_file, "size", None)
    if size is not None and size > MAX_IMPORT_FILE_SIZE:
        raise ImportacionError("El archivo supera el tamaño máximo permitido (5 MB).")

    raw_bytes = uploaded_file.read()
    if len(raw_bytes) > MAX_IMPORT_FILE_SIZE:
        raise ImportacionError("El archivo supera el tamaño máximo permitido (5 MB).")

    try:
        wb = load_workbook(BytesIO(raw_bytes), data_only=True)
    except Exception as exc:
        raise ImportacionError(
            "No se pudo leer el archivo .xlsx. Verifica que sea un Excel válido y no esté dañado."
        ) from exc

    sheet_name = spec["sheet_name"]
    ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.active
    col_map = _map_headers(ws, spec["columns"])
    lookups = _build_lookup_maps(pais)

    seen_cedulas: set[str] = set()
    seen_sap: set[str] = set()
    filas_preview = []
    registros_validos = []
    non_empty_rows = 0

    for row_num, row_values in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not any(v is not None and str(v).strip() != "" for v in row_values):
            continue
        non_empty_rows += 1
        if non_empty_rows > MAX_IMPORT_ROWS:
            raise ImportacionError(
                f"El archivo supera el límite máximo de {MAX_IMPORT_ROWS} filas por importación."
            )

        raw_row = {
            key: (row_values[idx] if idx < len(row_values) else None)
            for key, idx in col_map.items()
        }

        if slug == "colaboradores":
            resumen, errors, payload = _validate_colaborador_row(
                raw_row, pais, lookups, seen_cedulas
            )
        elif slug == "activos-tangibles":
            resumen, errors, payload = _validate_activo_row(
                raw_row,
                naturaleza=Activo.Naturaleza.TANGIBLE,
                pais=pais,
                lookups=lookups,
                seen_sap=seen_sap,
            )
        else:
            resumen, errors, payload = _validate_activo_row(
                raw_row,
                naturaleza=Activo.Naturaleza.INTANGIBLE,
                pais=pais,
                lookups=lookups,
                seen_sap=seen_sap,
            )

        filas_preview.append(
            {
                "fila": row_num,
                "valida": len(errors) == 0,
                "resumen": resumen,
                "errores": errors,
            }
        )
        if payload is not None:
            registros_validos.append({"fila": row_num, "data": payload})

    if non_empty_rows == 0:
        raise ImportacionError(
            "La plantilla no contiene filas con datos. Completa al menos una fila a partir de la fila 2."
        )

    total_validas = len(registros_validos)
    total_errores = non_empty_rows - total_validas

    return {
        "slug": slug,
        "titulo": spec["title"],
        "archivo": filename,
        "pais_id": pais.pk,
        "pais_codigo": pais.codigo,
        "pais_nombre": pais.nombre,
        "total_filas": non_empty_rows,
        "total_validas": total_validas,
        "total_errores": total_errores,
        "puede_confirmar": total_validas > 0 and total_errores == 0,
        "filas_preview": filas_preview,
        "registros_validos": registros_validos,
    }


def confirmar_importacion(slug: str, registros_validos: list[dict], *, pais: Pais, user, archivo: str) -> dict:
    """Guarda todos los registros validados en una transacción atómica y registra Auditoría."""
    spec = get_import_spec(slug)
    if not registros_validos:
        raise ImportacionError("No hay registros válidos para importar.")

    creados_ids = []
    with transaction.atomic():
        for entry in registros_validos:
            fila = entry["fila"]
            data = entry["data"]
            try:
                if slug == "colaboradores":
                    obj = Colaborador(
                        nombres=data["nombres"],
                        apellidos=data["apellidos"],
                        cedula=data["cedula"],
                        correo_corporativo=data["correo_corporativo"],
                        empresa_id=data["empresa_id"],
                        cargo_id=data["cargo_id"],
                        area_id=data["area_id"],
                        ubicacion_id=data["ubicacion_id"],
                        centro_costo_id=data["centro_costo_id"],
                        estado=data["estado"],
                        fecha_ingreso=date.fromisoformat(data["fecha_ingreso"]),
                        direccion_domicilio=data.get("direccion_domicilio", ""),
                        observaciones=data["observaciones"],
                    )
                    obj.full_clean()
                    obj.save()
                    creados_ids.append(obj.cedula)
                else:
                    obj = Activo(
                        naturaleza=data["naturaleza"],
                        tipo_activo_id=data["tipo_activo_id"],
                        empresa_id=data["empresa_id"],
                        ubicacion_fisica_id=data["ubicacion_fisica_id"],
                        proveedor_id=data["proveedor_id"],
                        modalidad_tenencia=data["modalidad_tenencia"],
                        proveedor_propietario_id=data["proveedor_propietario_id"],
                        marca=data["marca"],
                        modelo=data["modelo"],
                        serie=data["serie"],
                        codigo_sap=data["codigo_sap"],
                        cpu=data["cpu"],
                        ram=data["ram"],
                        disco=data["disco"],
                        sistema_operativo=data["sistema_operativo"],
                        fecha_compra=(
                            date.fromisoformat(data["fecha_compra"])
                            if data["fecha_compra"]
                            else None
                        ),
                        fecha_vencimiento=(
                            date.fromisoformat(data["fecha_vencimiento"])
                            if data["fecha_vencimiento"]
                            else None
                        ),
                        valor=Decimal(data["valor"]) if data["valor"] is not None else None,
                        incluir_en_depreciacion=data["incluir_en_depreciacion"],
                        estado_activo_id=data["estado_activo_id"],
                        observaciones=data["observaciones"],
                    )
                    obj.save()
                    creados_ids.append(obj.codigo)
            except Exception as exc:
                raise ImportacionError(
                    f"Error al guardar la fila {fila}: {exc}. Se revirtió toda la importación."
                ) from exc

        registrar_evento(
            entidad="ImportacionMasiva",
            objeto_id=slug,
            accion=RegistroAuditoria.Accion.MIGRAR,
            resumen=(
                f"Importación masiva de {spec['title']} ({pais.codigo}): "
                f"{len(creados_ids)} registro(s) creado(s) desde {archivo}."
            ),
            usuario=user,
            detalle={
                "tipo": slug,
                "pais_codigo": pais.codigo,
                "pais_nombre": pais.nombre,
                "archivo": archivo,
                "total_creados": len(creados_ids),
                "muestra_creados": creados_ids[:25],
            },
        )

    return {
        "total_creados": len(creados_ids),
        "creados_muestra": creados_ids[:25],
        "pais_nombre": pais.nombre,
        "titulo": spec["title"],
    }
