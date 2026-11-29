from pathlib import Path

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.forms import modelformset_factory

from apps.accounts.scope import filter_by_pais
from apps.catalogos.models import (
    AtributoActivo,
    EstadoActivo,
    OpcionAtributoActivo,
    TipoActivo,
    UbicacionFisicaActivo,
)
from apps.facturas.models import FacturaCompra
from apps.proveedores.models import Proveedor

from .attribute_services import configuraciones_para_tipo, validar_valor
from .models import (
    TIPOS_ACTIVO_CON_ESPECIFICACIONES,
    Activo,
    EventoActivo,
    FotoActivo,
)

BASE_INPUT_CLASS = (
    "w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 "
    "shadow-sm outline-none transition duration-200 focus:border-cyan-500 focus:ring-4 focus:ring-cyan-100"
)
CHECKBOX_CLASS = "h-5 w-5 rounded border-slate-300 text-cyan-600 focus:ring-cyan-500"
TEXTAREA_CLASS = BASE_INPUT_CLASS
FILE_INPUT_CLASS = (
    "block w-full text-sm text-slate-700 file:mr-4 file:rounded-lg file:border-0 "
    "file:bg-cyan-600 file:px-4 file:py-2 file:text-sm file:font-semibold file:text-white "
    "hover:file:bg-cyan-700"
)
FOTO_ACTIVO_MAX_FORMS = 8
FOTO_ACTIVO_INITIAL_FORMS = 2
FOTO_ACTIVO_ALLOWED_EXTENSIONS = ("jpg", "jpeg", "png", "webp")


def _widget_input_type(widget):
    if hasattr(widget, "input_type"):
        return widget.input_type
    nested_widget = getattr(widget, "widget", None)
    return getattr(nested_widget, "input_type", None)


class CommaDecimalField(forms.DecimalField):
    def to_python(self, value):
        if isinstance(value, str):
            value = value.replace(",", "").strip()
        return super().to_python(value)


class ActivoAdminForm(forms.ModelForm):
    campos_tecnicos = ("cpu", "ram", "disco", "sistema_operativo")
    confirmar_cambio_tipo = forms.BooleanField(
        required=False,
        label="Confirmo el cambio de tipo y la conservacion de valores historicos",
    )
    motivo_cambio_tipo = forms.CharField(
        required=False,
        label="Motivo del cambio de tipo",
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": "Ejemplo: El activo fue registrado como Monitor, pero corresponde al tipo Laptop.",
            }
        ),
    )

    class Meta:
        model = Activo
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        permitir_cambio_vigencia = kwargs.pop("permitir_cambio_vigencia", True)
        self.usuario = kwargs.pop("usuario", None)
        self.activo_base = kwargs.pop("activo_base", None)
        bloquear_tipo = kwargs.pop("bloquear_tipo", False)
        naturaleza_param = kwargs.pop("naturaleza", None)
        super().__init__(*args, **kwargs)
        self.configuraciones_dinamicas = []
        self.nombres_campos_dinamicos = []

        if self.instance and self.instance.pk:
            self.naturaleza_activa = self.instance.naturaleza
        elif self.activo_base:
            self.naturaleza_activa = self.activo_base.naturaleza
        elif naturaleza_param in Activo.Naturaleza.values:
            self.naturaleza_activa = naturaleza_param
        elif self.is_bound and self.data.get("naturaleza") in Activo.Naturaleza.values:
            self.naturaleza_activa = self.data.get("naturaleza")
        elif self.initial.get("naturaleza") in Activo.Naturaleza.values:
            self.naturaleza_activa = self.initial.get("naturaleza")
        else:
            self.naturaleza_activa = Activo.Naturaleza.TANGIBLE

        self.es_intangible = self.naturaleza_activa == Activo.Naturaleza.INTANGIBLE
        if not (self.instance and self.instance.pk):
            self.instance.naturaleza = self.naturaleza_activa

        if "naturaleza" in self.fields:
            self.initial["naturaleza"] = self.naturaleza_activa
            self.fields["naturaleza"].initial = self.naturaleza_activa
            self.fields["naturaleza"].disabled = True

        for nombre_campo in self.campos_tecnicos:
            self.fields[nombre_campo].required = False

        etiquetas = {
            "naturaleza": "Naturaleza del activo",
            "tipo_activo": "Tipo de activo",
            "empresa": "Empresa",
            "ubicacion_fisica": "Ubicacion fisica",
            "proveedor": "Proveedor de adquisicion",
            "factura_compra": "Factura de compra",
            "modalidad_tenencia": "Modalidad de tenencia",
            "proveedor_propietario": "Proveedor propietario",
            "marca": "Fabricante / Editor" if self.es_intangible else "Marca",
            "modelo": "Plan / Edicion / Version" if self.es_intangible else "Modelo",
            "serie": (
                "Clave / ID de suscripcion"
                if self.es_intangible
                else "Serie / identificador unico"
            ),
            "codigo_sap": "Codigo SAP",
            "cpu": "CPU",
            "ram": "RAM",
            "disco": "Disco",
            "sistema_operativo": "Sistema operativo",
            "fecha_compra": "Fecha de compra",
            "fecha_vencimiento": "Fecha de vencimiento / renovacion",
            "valor": "Valor de Compra",
            "incluir_en_depreciacion": "Incluir en depreciación",
            "estado_activo": "Estado del activo",
            "activo": "Activo en inventario",
            "observaciones": "Observaciones",
        }

        ayuda_tecnica = "Solo aplica para laptops, PC o equipos de escritorio."
        ayuda_codigo_sap = "Opcional por ahora. Si lo ingresas, debe ser unico."

        for nombre_campo, etiqueta in etiquetas.items():
            if nombre_campo in self.fields:
                self.fields[nombre_campo].label = etiqueta

        for nombre_campo in self.fields:
            widget = self.fields[nombre_campo].widget
            input_type = _widget_input_type(widget)
            if isinstance(widget, forms.Textarea):
                widget.attrs.setdefault("rows", 4)
                widget.attrs["class"] = TEXTAREA_CLASS
                if nombre_campo == "observaciones":
                    widget.attrs["rows"] = 2
                    widget.attrs["class"] = f"{TEXTAREA_CLASS} min-h-0"
            elif isinstance(widget, forms.CheckboxInput):
                widget.attrs["class"] = CHECKBOX_CLASS
            elif input_type == "file":
                widget.attrs["class"] = FILE_INPUT_CLASS
            else:
                widget.attrs["class"] = BASE_INPUT_CLASS

        if "fecha_compra" in self.fields:
            self.fields["fecha_compra"].widget = forms.DateInput(
                format="%Y-%m-%d",
                attrs={
                    "type": "date",
                    "class": BASE_INPUT_CLASS,
                },
            )
            self.fields["fecha_compra"].input_formats = ["%Y-%m-%d"]
            if self.instance and self.instance.pk and self.instance.fecha_compra:
                self.initial["fecha_compra"] = self.instance.fecha_compra.strftime("%Y-%m-%d")
        if "fecha_vencimiento" in self.fields:
            self.fields["fecha_vencimiento"].widget = forms.DateInput(
                format="%Y-%m-%d",
                attrs={
                    "type": "date",
                    "class": BASE_INPUT_CLASS,
                },
            )
            self.fields["fecha_vencimiento"].input_formats = ["%Y-%m-%d"]
            self.fields["fecha_vencimiento"].required = False
            self.fields[
                "fecha_vencimiento"
            ].help_text = "Opcional. Dejalo vacio si es una licencia perpetua o sin fecha de expiracion."
            if self.instance and self.instance.pk and self.instance.fecha_vencimiento:
                self.initial["fecha_vencimiento"] = self.instance.fecha_vencimiento.strftime(
                    "%Y-%m-%d"
                )
        if "valor" in self.fields:
            valor_field = self.fields["valor"]
            self.fields["valor"] = CommaDecimalField(
                max_digits=valor_field.max_digits,
                decimal_places=valor_field.decimal_places,
                required=valor_field.required,
                label="Valor de Compra",
                help_text=valor_field.help_text,
                widget=forms.TextInput(
                    attrs={
                        "class": BASE_INPUT_CLASS,
                        "inputmode": "decimal",
                        "placeholder": "Ej: 10,482.00",
                    }
                ),
            )

        self.fields["cpu"].help_text = ayuda_tecnica
        self.fields["ram"].help_text = ayuda_tecnica
        self.fields["disco"].help_text = ayuda_tecnica
        self.fields["sistema_operativo"].help_text = ayuda_tecnica
        if "valor" in self.fields:
            self.fields[
                "valor"
            ].help_text = "Usa coma para miles y punto para decimales, por ejemplo 10,482.00."
        if "codigo_sap" in self.fields:
            self.fields["codigo_sap"].help_text = ayuda_codigo_sap
        if "serie" in self.fields:
            self.fields["serie"].help_text = (
                "Identificador unico, numero de contrato o clave de suscripcion (o S/N)."
                if self.es_intangible
                else "Puede ser el S/N del fabricante u otro identificador unico del activo."
            )
        if self.es_intangible:
            if "marca" in self.fields:
                self.fields["marca"].widget.attrs.setdefault(
                    "placeholder", "Ej: Microsoft, Adobe, GoDaddy"
                )
            if "modelo" in self.fields:
                self.fields["modelo"].widget.attrs.setdefault(
                    "placeholder", "Ej: Business Standard, Enterprise"
                )
            if (
                "incluir_en_depreciacion" in self.fields
                and not (self.instance and self.instance.pk)
                and not self.activo_base
                and not self.is_bound
            ):
                self.initial["incluir_en_depreciacion"] = False
                self.fields["incluir_en_depreciacion"].initial = False

        if "estado_activo" in self.fields:
            estado_actual_id = (
                self.instance.estado_activo_id
                if self.instance and self.instance.pk
                else getattr(self.activo_base, "estado_activo_id", None)
            )
            estados = EstadoActivo.objects.filter(activo=True)
            if estado_actual_id:
                estados = EstadoActivo.objects.filter(Q(activo=True) | Q(pk=estado_actual_id))
            self.fields["estado_activo"].queryset = estados.order_by("nombre")
            self.fields[
                "estado_activo"
            ].help_text = (
                "“Dado de baja” mantiene el activo visible, pero impide nuevas asignaciones."
            )

        if "tipo_activo" in self.fields:
            tipo_actual_id = (
                self.instance.tipo_activo_id
                if self.instance and self.instance.pk
                else getattr(self.activo_base, "tipo_activo_id", None)
            )
            filtro_tipo = Q(activo=True, naturaleza=self.naturaleza_activa)
            if tipo_actual_id:
                filtro_tipo |= Q(pk=tipo_actual_id)
            self.fields["tipo_activo"].queryset = TipoActivo.objects.filter(filtro_tipo).order_by(
                "nombre"
            )
            if bloquear_tipo:
                # `disabled` tambien hace que Django ignore cualquier valor
                # manipulado en el POST y conserve el tipo del activo base.
                self.fields["tipo_activo"].disabled = True
                self.fields[
                    "tipo_activo"
                ].help_text = (
                    "El tipo se conserva porque este activo se esta creando a partir de otro."
                )

        if "empresa" in self.fields:
            self.fields["empresa"].queryset = filter_by_pais(
                self.fields["empresa"].queryset,
                self.usuario,
                "pais",
            )

        if "ubicacion_fisica" in self.fields:
            ubicacion_actual_id = (
                self.instance.ubicacion_fisica_id
                if self.instance and self.instance.pk
                else getattr(self.activo_base, "ubicacion_fisica_id", None)
            )
            filtro_ubicacion = Q(activo=True)
            if ubicacion_actual_id:
                filtro_ubicacion |= Q(pk=ubicacion_actual_id)
            self.fields["ubicacion_fisica"].queryset = filter_by_pais(
                UbicacionFisicaActivo.objects.filter(filtro_ubicacion).order_by("nombre"),
                self.usuario,
                "pais",
            )
            self.fields["ubicacion_fisica"].required = not self.es_intangible
            self.fields["ubicacion_fisica"].help_text = (
                "Opcional para activos intangibles."
                if self.es_intangible
                else "Ubicacion fisica real del activo dentro de la empresa."
            )

        if "proveedor" in self.fields:
            proveedor_actual_id = (
                self.instance.proveedor_id
                if self.instance and self.instance.pk
                else getattr(self.activo_base, "proveedor_id", None)
            )
            filtro = Q(activo=True)
            if proveedor_actual_id:
                filtro |= Q(pk=proveedor_actual_id)
            self.fields["proveedor"].queryset = filter_by_pais(
                Proveedor.objects.filter(filtro).order_by("razon_social"),
                self.usuario,
                "pais_operacion",
            )
            self.fields["proveedor"].required = False
            self.fields[
                "proveedor"
            ].help_text = "Opcional. En altas solo se muestran proveedores activos."

        if "proveedor_propietario" in self.fields:
            propietario_actual_id = (
                self.instance.proveedor_propietario_id
                if self.instance and self.instance.pk
                else getattr(self.activo_base, "proveedor_propietario_id", None)
            )
            filtro = Q(activo=True)
            if propietario_actual_id:
                filtro |= Q(pk=propietario_actual_id)
            self.fields["proveedor_propietario"].queryset = filter_by_pais(
                Proveedor.objects.filter(filtro).order_by("razon_social"),
                self.usuario,
                "pais_operacion",
            )
            self.fields["proveedor_propietario"].required = False
            self.fields[
                "proveedor_propietario"
            ].help_text = "Obligatorio solo para activos arrendados."

        if "modalidad_tenencia" in self.fields:
            self.fields["modalidad_tenencia"].required = False
            self.fields["modalidad_tenencia"].initial = Activo.ModalidadTenencia.PROPIO

        if "factura_compra" in self.fields:
            factura_actual_id = (
                self.instance.factura_compra_id
                if self.instance and self.instance.pk
                else getattr(self.activo_base, "factura_compra_id", None)
            )
            proveedor_id = (
                self.data.get("proveedor")
                or getattr(self.instance, "proveedor_id", None)
                or getattr(self.activo_base, "proveedor_id", None)
            )
            empresa_id = (
                self.data.get("empresa")
                or getattr(self.instance, "empresa_id", None)
                or getattr(self.activo_base, "empresa_id", None)
            )
            filtro_factura = Q(activa=True)
            if factura_actual_id:
                filtro_factura |= Q(pk=factura_actual_id)
            facturas = filter_by_pais(
                FacturaCompra.objects.filter(filtro_factura).select_related("proveedor", "empresa"),
                self.usuario,
                "empresa__pais",
            )
            if str(proveedor_id or "").isdigit():
                facturas = facturas.filter(proveedor_id=proveedor_id)
            if str(empresa_id or "").isdigit():
                facturas = facturas.filter(empresa_id=empresa_id)
            self.fields["factura_compra"].queryset = facturas.order_by(
                "-fecha_emision", "numero_factura"
            )
            self.fields["factura_compra"].required = False
            self.fields[
                "factura_compra"
            ].help_text = "Opcional. Solo se muestran facturas compatibles con proveedor y empresa."

        if not permitir_cambio_vigencia:
            self.fields.pop("activo", None)

        tipo_id = self.data.get("tipo_activo") if self.is_bound else None
        if bloquear_tipo and self.activo_base:
            tipo_id = self.activo_base.tipo_activo_id
        if not str(tipo_id or "").isdigit() and self.instance and self.instance.tipo_activo_id:
            tipo_id = self.instance.tipo_activo_id
        if str(tipo_id or "").isdigit():
            self._agregar_campos_dinamicos(int(tipo_id))

    @staticmethod
    def nombre_campo_atributo(clave):
        return f"atributo__{clave}"

    def clean_fecha_compra(self):
        fecha = self.cleaned_data.get("fecha_compra")
        if fecha is None and self.instance and self.instance.pk:
            fecha_existente = (
                Activo.objects.filter(pk=self.instance.pk)
                .values_list("fecha_compra", flat=True)
                .first()
            )
            if fecha_existente is not None:
                return fecha_existente
        return fecha

    def _valor_inicial(self, atributo):
        activo_origen = self.instance if self.instance and self.instance.pk else self.activo_base
        if not activo_origen:
            return None
        valor = activo_origen.valores_atributos.filter(atributo=atributo, vigente=True).first()
        if not valor:
            return None
        if atributo.tipo_dato == AtributoActivo.TipoDato.TEXTO_PROTEGIDO:
            return None
        return (
            valor.valor_opcion_id
            if atributo.tipo_dato == AtributoActivo.TipoDato.LISTA
            else valor.valor
        )

    def _tiene_valor_protegido(self, atributo):
        activo_origen = self.instance if self.instance and self.instance.pk else self.activo_base
        if not activo_origen:
            return False
        return activo_origen.valores_atributos.filter(
            atributo=atributo,
            vigente=True,
            valor_texto__gt="",
        ).exists()

    def _agregar_campos_dinamicos(self, tipo_id):
        self.configuraciones_dinamicas = list(configuraciones_para_tipo(tipo_id))
        if not self.configuraciones_dinamicas:
            return
        for nombre in self.campos_tecnicos:
            self.fields.pop(nombre, None)

        for configuracion in self.configuraciones_dinamicas:
            atributo = configuracion.atributo
            nombre = self.nombre_campo_atributo(atributo.clave)
            required = configuracion.obligatorio
            if (
                atributo.tipo_dato == AtributoActivo.TipoDato.TEXTO_PROTEGIDO
                and self._tiene_valor_protegido(atributo)
            ):
                required = False
            initial = self._valor_inicial(atributo)
            unidad = configuracion.unidad_efectiva
            ayuda = configuracion.texto_ayuda or atributo.descripcion
            if unidad and atributo.tipo_dato in {
                AtributoActivo.TipoDato.ENTERO,
                AtributoActivo.TipoDato.DECIMAL,
            }:
                instruccion = f"Ingresa solo el valor numerico; {unidad} se agrega automaticamente."
                ayuda = f"{ayuda} {instruccion}".strip()
            if initial in (None, "") and configuracion.valor_predeterminado is not None:
                initial = configuracion.valor_predeterminado
            comunes = {
                "label": atributo.nombre,
                "required": required,
                "help_text": ayuda,
                "initial": initial,
            }
            if atributo.tipo_dato == AtributoActivo.TipoDato.TEXTO_LARGO:
                campo = forms.CharField(widget=forms.Textarea(attrs={"rows": 4}), **comunes)
            elif atributo.tipo_dato == AtributoActivo.TipoDato.TEXTO_PROTEGIDO:
                campo = forms.CharField(
                    max_length=configuracion.longitud_maxima or 255,
                    widget=forms.PasswordInput(render_value=False),
                    **comunes,
                )
            elif atributo.tipo_dato == AtributoActivo.TipoDato.TEXTO_CORTO:
                campo = forms.CharField(max_length=configuracion.longitud_maxima or 255, **comunes)
            elif atributo.tipo_dato == AtributoActivo.TipoDato.ENTERO:
                campo = forms.IntegerField(
                    min_value=configuracion.valor_minimo,
                    max_value=configuracion.valor_maximo,
                    **comunes,
                )
            elif atributo.tipo_dato == AtributoActivo.TipoDato.DECIMAL:
                campo = forms.DecimalField(
                    max_digits=20,
                    decimal_places=6,
                    min_value=configuracion.valor_minimo,
                    max_value=configuracion.valor_maximo,
                    **comunes,
                )
            elif atributo.tipo_dato == AtributoActivo.TipoDato.FECHA:
                campo = forms.DateField(
                    widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
                    **comunes,
                )
            elif atributo.tipo_dato == AtributoActivo.TipoDato.BOOLEANO:
                choices = [("", "---------"), ("si", "Si"), ("no", "No")]
                campo = forms.TypedChoiceField(
                    choices=choices,
                    coerce=lambda value: {"si": True, "no": False}.get(value),
                    empty_value=None,
                    **comunes,
                )
            else:
                opciones = OpcionAtributoActivo.objects.filter(atributo=atributo, activo=True)
                if initial:
                    opciones = OpcionAtributoActivo.objects.filter(atributo=atributo).filter(
                        Q(activo=True) | Q(pk=initial)
                    )
                campo = forms.ModelChoiceField(
                    queryset=opciones.order_by("orden", "nombre"), **comunes
                )

            widget = campo.widget
            if isinstance(widget, forms.Textarea):
                widget.attrs["class"] = TEXTAREA_CLASS
            else:
                widget.attrs["class"] = BASE_INPUT_CLASS
            if unidad:
                widget.attrs["data-unidad"] = unidad
            if atributo.tipo_dato == AtributoActivo.TipoDato.ENTERO:
                widget.attrs.update(
                    {
                        "inputmode": "numeric",
                        "placeholder": f"Solo valor (sin {unidad})" if unidad else "Solo valor",
                    }
                )
            elif atributo.tipo_dato == AtributoActivo.TipoDato.DECIMAL:
                widget.attrs.update(
                    {
                        "inputmode": "decimal",
                        "placeholder": f"Solo valor (sin {unidad})" if unidad else "Solo valor",
                    }
                )
            self.fields[nombre] = campo
            self.nombres_campos_dinamicos.append(nombre)

    def clean(self):
        cleaned_data = super().clean()
        cleaned_data["naturaleza"] = self.naturaleza_activa
        if self.es_intangible:
            cleaned_data["ubicacion_fisica"] = cleaned_data.get("ubicacion_fisica") or None
            cleaned_data["codigo_sap"] = None
            for nombre_campo in self.campos_tecnicos:
                if nombre_campo in self.fields:
                    cleaned_data[nombre_campo] = ""
        else:
            cleaned_data["fecha_vencimiento"] = None
        tipo_activo = cleaned_data.get("tipo_activo")
        if tipo_activo and tipo_activo.naturaleza != self.naturaleza_activa:
            self.add_error(
                "tipo_activo",
                f"El tipo seleccionado es {tipo_activo.get_naturaleza_display().lower()} y no corresponde a un activo {Activo.Naturaleza(self.naturaleza_activa).label.lower()}.",
            )
        nombre_tipo = (tipo_activo.nombre if tipo_activo else "").strip().lower()
        requiere_especificaciones = (not self.es_intangible) and any(
            clave in nombre_tipo for clave in TIPOS_ACTIVO_CON_ESPECIFICACIONES
        )

        if not requiere_especificaciones and not self.instance.pk:
            for nombre_campo in self.campos_tecnicos:
                if nombre_campo in self.fields:
                    cleaned_data[nombre_campo] = ""

        for configuracion in self.configuraciones_dinamicas:
            atributo = configuracion.atributo
            nombre = self.nombre_campo_atributo(atributo.clave)
            if (
                atributo.tipo_dato == AtributoActivo.TipoDato.TEXTO_PROTEGIDO
                and self._tiene_valor_protegido(atributo)
                and cleaned_data.get(nombre) in (None, "")
            ):
                continue
            try:
                cleaned_data[nombre] = validar_valor(configuracion, cleaned_data.get(nombre))
            except ValidationError as exc:
                self.add_error(nombre, exc)

        if self.instance and self.instance.pk and tipo_activo:
            tipo_anterior_id = (
                type(self.instance)
                .objects.filter(pk=self.instance.pk)
                .values_list("tipo_activo_id", flat=True)
                .first()
            )
            if tipo_anterior_id and tipo_anterior_id != tipo_activo.pk:
                if not cleaned_data.get("confirmar_cambio_tipo"):
                    self.add_error(
                        "confirmar_cambio_tipo", "Debes confirmar expresamente el cambio de tipo."
                    )
                tiene_historial = (
                    self.instance.eventos.exists()
                    or self.instance.detalles_asignacion.exists()
                    or self.instance.detalles_asignacion.filter(
                        asignacion__actas__isnull=False
                    ).exists()
                )
                if tiene_historial:
                    if not self.usuario or not self.usuario.has_perm(
                        "activos.change_asset_type_controlled"
                    ):
                        self.add_error(
                            "tipo_activo",
                            "El activo tiene historial. Se requiere el permiso especial para cambiar su tipo.",
                        )
                    motivo = (cleaned_data.get("motivo_cambio_tipo") or "").strip()
                    if len(motivo) < 10:
                        self.add_error(
                            "motivo_cambio_tipo",
                            "Explica el motivo administrativo del cambio con al menos 10 caracteres.",
                        )

        codigo_sap = (cleaned_data.get("codigo_sap") or "").strip()
        if codigo_sap:
            cleaned_data["codigo_sap"] = codigo_sap.upper()
        else:
            cleaned_data["codigo_sap"] = None

        proveedor = cleaned_data.get("proveedor")
        proveedor_actual_id = (
            self.instance.proveedor_id
            if self.instance and self.instance.pk
            else getattr(self.activo_base, "proveedor_id", None)
        )
        if proveedor and not proveedor.activo and proveedor.pk != proveedor_actual_id:
            self.add_error("proveedor", "El proveedor seleccionado esta inactivo.")

        modalidad_tenencia = (
            cleaned_data.get("modalidad_tenencia") or Activo.ModalidadTenencia.PROPIO
        )
        cleaned_data["modalidad_tenencia"] = modalidad_tenencia
        proveedor_propietario = cleaned_data.get("proveedor_propietario")
        propietario_actual_id = (
            self.instance.proveedor_propietario_id
            if self.instance and self.instance.pk
            else getattr(self.activo_base, "proveedor_propietario_id", None)
        )
        if modalidad_tenencia == Activo.ModalidadTenencia.ARRENDADO and not proveedor_propietario:
            self.add_error(
                "proveedor_propietario",
                "El proveedor propietario es obligatorio para activos arrendados.",
            )
        if (
            proveedor_propietario
            and not proveedor_propietario.activo
            and proveedor_propietario.pk != propietario_actual_id
        ):
            self.add_error(
                "proveedor_propietario", "El proveedor propietario seleccionado esta inactivo."
            )

        factura = cleaned_data.get("factura_compra")
        empresa = cleaned_data.get("empresa")
        factura_actual_id = (
            self.instance.factura_compra_id
            if self.instance and self.instance.pk
            else getattr(self.activo_base, "factura_compra_id", None)
        )
        if factura:
            if not factura.activa and factura.pk != factura_actual_id:
                self.add_error("factura_compra", "La factura seleccionada esta archivada.")
            if proveedor and factura.proveedor_id != proveedor.pk:
                self.add_error(
                    "factura_compra", "La factura no corresponde al proveedor seleccionado."
                )
            if empresa and factura.empresa_id != empresa.pk:
                self.add_error(
                    "factura_compra", "La factura no corresponde a la empresa seleccionada."
                )
            if not proveedor:
                cleaned_data["proveedor"] = factura.proveedor
            if not empresa:
                cleaned_data["empresa"] = factura.empresa

        return cleaned_data

    def valores_atributos_limpios(self):
        return {
            configuracion.atributo.clave: self.cleaned_data.get(
                self.nombre_campo_atributo(configuracion.atributo.clave)
            )
            for configuracion in self.configuraciones_dinamicas
        }

    @property
    def campos_atributos(self):
        return [
            {
                "configuracion": configuracion,
                "campo": self[self.nombre_campo_atributo(configuracion.atributo.clave)],
            }
            for configuracion in self.configuraciones_dinamicas
        ]


class FotoActivoInlineForm(forms.ModelForm):
    class Meta:
        model = FotoActivo
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "imagen" in self.fields:
            self.fields["imagen"].required = False
        for nombre_campo in self.fields:
            widget = self.fields[nombre_campo].widget
            input_type = _widget_input_type(widget)
            if input_type == "file":
                widget.attrs["class"] = FILE_INPUT_CLASS
                widget.attrs["accept"] = "image/*,.jpg,.jpeg,.png,.webp"
            elif isinstance(widget, forms.Textarea):
                widget.attrs.setdefault("rows", 3)
                widget.attrs["class"] = TEXTAREA_CLASS
            else:
                widget.attrs["class"] = BASE_INPUT_CLASS

    def clean_imagen(self):
        imagen = self.cleaned_data.get("imagen")
        if self.instance.pk and not imagen:
            return self.instance.imagen
        if not imagen:
            return imagen

        extension = Path(getattr(imagen, "name", "")).suffix.lower().lstrip(".")
        if extension not in FOTO_ACTIVO_ALLOWED_EXTENSIONS:
            raise ValidationError("Solo se permiten imagenes en formato JPG, JPEG, PNG o WEBP.")

        content_type = getattr(imagen, "content_type", "") or ""
        if content_type and not content_type.startswith("image/"):
            raise ValidationError("El archivo cargado debe ser una imagen valida.")

        return imagen


class EventoActivoAdminForm(forms.ModelForm):
    class Meta:
        model = EventoActivo
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if "nuevo_estado_activo" in self.fields:
            self.fields["nuevo_estado_activo"].queryset = EstadoActivo.objects.filter(
                activo=True
            ).order_by("nombre")

        etiquetas = {
            "activo": "Activo afectado",
            "tipo_evento": "Tipo de evento",
            "fecha_evento": "Fecha del evento",
            "detalle": "Detalle del trabajo realizado",
            "campo_afectado": "Dato del activo que se actualizara",
            "valor_nuevo": "Nuevo valor final del dato seleccionado",
            "costo_adicional": "Costo del repuesto o mejora",
            "sumar_costo_al_valor": "Sumar este costo al valor del activo",
            "nuevo_estado_activo": "Estado final del activo",
            "usuario_responsable": "Responsable del registro",
        }
        ayudas = {
            "campo_afectado": (
                "Elige RAM, disco, procesador o sistema operativo solo si este evento debe "
                "modificar la ficha actual del activo."
            ),
            "valor_nuevo": (
                "No es el precio. Es el dato tecnico final que quedara en el activo, "
                "por ejemplo: 16 GB, 512 GB SSD o Windows 11."
            ),
            "costo_adicional": (
                "Usa este campo solo si se compro una pieza o mejora. Para mantenimiento "
                "o limpieza simple, dejalo vacio."
            ),
            "sumar_costo_al_valor": (
                "Activalo solo cuando el costo adicional deba aumentar el valor registrado del activo."
            ),
            "nuevo_estado_activo": (
                "Opcional. Úsalo si el evento deja el activo en otro estado operativo, "
                "por ejemplo Mantenimiento o Dado de baja."
            ),
        }
        placeholders = {
            "valor_nuevo": "Ej: 16 GB, 1 TB SSD, Intel Core i7, Windows 11",
            "costo_adicional": "Ej: 40.00",
        }

        for nombre_campo, etiqueta in etiquetas.items():
            if nombre_campo in self.fields:
                self.fields[nombre_campo].label = etiqueta

        for nombre_campo, ayuda in ayudas.items():
            if nombre_campo in self.fields:
                self.fields[nombre_campo].help_text = ayuda

        for nombre_campo, placeholder in placeholders.items():
            if nombre_campo in self.fields:
                self.fields[nombre_campo].widget.attrs["placeholder"] = placeholder


FotoActivoCreateFormSet = modelformset_factory(
    FotoActivo,
    form=FotoActivoInlineForm,
    fields=("imagen", "descripcion", "orden"),
    extra=FOTO_ACTIVO_INITIAL_FORMS,
    max_num=FOTO_ACTIVO_MAX_FORMS,
    validate_max=True,
    can_delete=False,
)
