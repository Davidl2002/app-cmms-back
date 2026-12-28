import base64
from datetime import date, datetime, timedelta, timezone
import io
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    Image as RLImage,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

EC_TZ = timezone(timedelta(hours=-5))
LOGO_PATH = Path(__file__).resolve().parents[2] / "assets" / "logo_andesfoods.png"

NAVY = colors.HexColor("#D91E1E")        # Rojo corporativo ANDESFOODS
SLATE = colors.HexColor("#18181B")       # Carbón oscuro (zinc-900)
BRAND_GOLD = colors.HexColor("#F8B028")  # Dorado ANDESFOODS
LIGHT_BG = colors.HexColor("#FAFAFA")
ACCENT_BG = colors.HexColor("#FEF2F2")   # Rojo suave (red-50)
BORDER_GRAY = colors.HexColor("#D4D4D8")
GREEN_OK = colors.HexColor("#15803D")
AMBER_WARN = colors.HexColor("#B45309")


def _load_logo_bytes() -> bytes | None:
    try:
        if LOGO_PATH.exists():
            return LOGO_PATH.read_bytes()
    except Exception:
        pass
    return None


def _decode_data_url(data_url: str | None) -> bytes | None:
    if not data_url or not isinstance(data_url, str):
        return None
    try:
        if "," in data_url and data_url.startswith("data:"):
            _, b64 = data_url.split(",", 1)
            return base64.b64decode(b64)
        return base64.b64decode(data_url)
    except Exception:
        return None


def _fmt_dt(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    if dt.tzinfo is not None:
        dt = dt.astimezone(EC_TZ)
    return dt.strftime("%Y-%m-%d %H:%M")


def _fmt_date(d: date | None) -> str:
    return d.strftime("%Y-%m-%d") if d is not None else "—"


def _safe_text(val: Any, fallback: str = "—") -> str:
    if val is None:
        return fallback
    raw = str(val).strip()
    if not raw:
        return fallback
    # Garantizar caracteres compatibles con fuentes estándar PDF (Latin-1 / Español)
    latin_safe = raw.encode("latin-1", errors="replace").decode("latin-1")
    return escape(latin_safe).replace("\n", "<br/>")


def _build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "brand": ParagraphStyle(
            "Brand",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=14,
            textColor=NAVY,
            alignment=TA_CENTER,
        ),
        "doc_title": ParagraphStyle(
            "DocTitle",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=11,
            leading=14,
            textColor=NAVY,
            alignment=TA_CENTER,
        ),
        "doc_meta": ParagraphStyle(
            "DocMeta",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=10,
            textColor=SLATE,
            alignment=TA_LEFT,
        ),
        "section": ParagraphStyle(
            "Section",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9.5,
            leading=12,
            textColor=colors.white,
            alignment=TA_LEFT,
        ),
        "th": ParagraphStyle(
            "TH",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10,
            textColor=colors.white,
            alignment=TA_CENTER,
        ),
        "td": ParagraphStyle(
            "TD",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=10,
            textColor=colors.HexColor("#0F172A"),
            alignment=TA_LEFT,
        ),
        "td_center": ParagraphStyle(
            "TDCenter",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=10,
            textColor=colors.HexColor("#0F172A"),
            alignment=TA_CENTER,
        ),
        "td_bold": ParagraphStyle(
            "TDBold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10,
            textColor=NAVY,
            alignment=TA_LEFT,
        ),
        "sig_title": ParagraphStyle(
            "SigTitle",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11,
            textColor=NAVY,
            alignment=TA_CENTER,
        ),
        "sig_body": ParagraphStyle(
            "SigBody",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.8,
            leading=10.5,
            textColor=SLATE,
            alignment=TA_CENTER,
        ),
        "footer": ParagraphStyle(
            "Footer",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=9,
            textColor=SLATE,
            alignment=TA_RIGHT,
        ),
    }


def _official_header_table(
    styles: dict[str, ParagraphStyle],
    codigo_formato: str,
    titulo: str,
    subtitulo: str,
    total_width: float,
    referencia_extra: str | None = None,
) -> Table:
    now_ec = datetime.now(EC_TZ).strftime("%Y-%m-%d %H:%M")
    meta_lines = [
        f"<b>Código:</b> {_safe_text(codigo_formato)}",
    ]
    if referencia_extra:
        meta_lines.append(referencia_extra)

    col_w = [total_width * 0.22, total_width * 0.52, total_width * 0.26]
    logo_rl = _prepare_rl_image(_load_logo_bytes(), max_width=col_w[0] - 20, max_height=34)
    brand_cell: Any = (
        logo_rl
        if logo_rl is not None
        else Paragraph("<b>ANDESFOODS</b><br/><font size='7.5'>GESTIÓN DE MANTENIMIENTO</font>", styles["brand"])
    )
    data = [
        [
            brand_cell,
            Paragraph(
                f"<b>{_safe_text(titulo)}</b><br/><font size='8' color='#3F3F46'>{_safe_text(subtitulo)}</font>",
                styles["doc_title"],
            ),
            Paragraph("<br/>".join(meta_lines), styles["doc_meta"]),
        ]
    ]
    tbl = Table(data, colWidths=col_w)
    tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.9, NAVY),
                ("BACKGROUND", (0, 0), (0, 0), colors.white),
                ("BACKGROUND", (2, 0), (2, 0), LIGHT_BG),
                ("ALIGN", (0, 0), (0, 0), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return tbl


def _section_banner(styles: dict[str, ParagraphStyle], title: str, total_width: float) -> Table:
    tbl = Table([[Paragraph(_safe_text(title), styles["section"])]], colWidths=[total_width])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), NAVY),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return tbl


def _prepare_rl_image(
    image_bytes: bytes | None,
    max_width: float = 175.0,
    max_height: float = 125.0,
) -> RLImage | None:
    """Redimensiona la imagen a resolución óptima de impresión y la comprime en memoria."""
    if not image_bytes:
        return None
    try:
        with PILImage.open(io.BytesIO(image_bytes)) as img:
            has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
            if has_alpha:
                rgba = img.convert("RGBA")
                bg = PILImage.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")

            orig_w, orig_h = img.size
            if orig_w <= 0 or orig_h <= 0:
                return None

            # Redimensionar a ~2.5x puntos (~180 DPI) antes de incrustar para acelerar ReportLab y reducir peso
            target_px_w = max(120, int(max_width * 2.5))
            target_px_h = max(120, int(max_height * 2.5))
            if orig_w > target_px_w or orig_h > target_px_h:
                img.thumbnail((target_px_w, target_px_h), PILImage.Resampling.LANCZOS)

            ratio = min(max_width / float(orig_w), max_height / float(orig_h), 1.0)
            draw_w = max(24.0, orig_w * ratio)
            draw_h = max(24.0, orig_h * ratio)

            out_buf = io.BytesIO()
            img.save(out_buf, format="JPEG", quality=82, optimize=True)
            out_buf.seek(0)
            return RLImage(out_buf, width=draw_w, height=draw_h)
    except Exception:
        return None


class _NumberedCanvas(rl_canvas.Canvas):
    """Canvas personalizado para imprimir numeración 'X de Y' y pie oficial ANDESFOODS."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_official_footer(num_pages)
            super().showPage()
        super().save()

    def _draw_official_footer(self, page_count: int) -> None:
        self.saveState()
        page_w, _ = self._pagesize
        margin_x = 26.0
        self.setStrokeColor(BORDER_GRAY)
        self.setLineWidth(0.5)
        self.line(margin_x, 31, page_w - margin_x, 31)

        self.setFont("Helvetica", 7.2)
        self.setFillColor(SLATE)
        footer_left = getattr(self, "_footer_left", "REV: 05/ 08-05-2026")
        self.drawString(margin_x, 21, footer_left)
        self.drawRightString(page_w - margin_x, 21, f"{self._pageNumber} de {page_count}")

        self.setFont("Helvetica", 6.5)
        self.drawCentredString(
            page_w / 2.0,
            11,
            "La información del presente documento es propiedad exclusiva de ANDESFOODS Cía. Ltda. "
            "y está prohibida su reproducción parcial y/o total sin autorización.",
        )
        self.restoreState()


def _draw_page_footer(
    canvas_obj: Any,
    doc: Any,
    codigo_formato: str,
    footer_left: str = "REV: 05/ 08-05-2026",
) -> None:
    if not getattr(canvas_obj, "_footer_left", None):
        canvas_obj._footer_left = footer_left
    return None


# =========================================================
# 1. PDF PLANIFICACIÓN SEMANAL (RM-PSM-01)
# =========================================================
def build_planificacion_pdf(semana: Any) -> bytes:
    buf = io.BytesIO()
    page_size = landscape(A4)
    margin = 26.0
    total_w = page_size[0] - (margin * 2)
    styles = _build_styles()

    doc = SimpleDocTemplate(
        buf,
        pagesize=page_size,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=30.0,
        title=f"RM-PSM-01_{semana.anio}_S{semana.numero_semana:02d}",
    )

    story: list[Any] = []
    story.append(
        _official_header_table(
            styles=styles,
            codigo_formato="RM-PSM-01",
            titulo="PLANIFICACIÓN SEMANAL DE MANTENIMIENTO",
            subtitulo=f"Año {semana.anio} — Semana Operativa N° {semana.numero_semana:02d} "
            f"({_fmt_date(semana.fecha_inicio)} al {_fmt_date(semana.fecha_fin)})",
            total_width=total_w,
        )
    )
    story.append(Spacer(1, 8))

    tareas = list(semana.tareas or [])
    completadas = sum(
        1 for t in tareas if getattr(t.estado, "value", str(t.estado)) == "COMPLETADA"
    )
    tiempo_total = sum(int(t.tiempo_estimado_min or 0) for t in tareas)
    avance_pct = round((completadas / len(tareas)) * 100, 1) if tareas else 0.0
    creador = semana.creado_por.nombre_completo if semana.creado_por else "—"

    summary_rows = [
        [
            Paragraph(f"<b>Elaborado por:</b> {_safe_text(creador)}", styles["td"]),
            Paragraph(f"<b>Total Actividades:</b> {len(tareas)}", styles["td"]),
            Paragraph(f"<b>Completadas:</b> {completadas} ({avance_pct}%)", styles["td"]),
            Paragraph(f"<b>Carga Estimada:</b> {tiempo_total} min", styles["td"]),
        ],
        [
            Paragraph(
                f"<b>Observaciones Generales:</b> {_safe_text(semana.observaciones, 'Sin observaciones')}",
                styles["td"],
            ),
            "",
            "",
            "",
        ],
    ]
    sum_tbl = Table(summary_rows, colWidths=[total_w * 0.30, total_w * 0.22, total_w * 0.24, total_w * 0.24])
    sum_tbl.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 1), (3, 1)),
                ("GRID", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
                ("BACKGROUND", (0, 0), (-1, 0), ACCENT_BG),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(sum_tbl)
    story.append(Spacer(1, 10))

    def _build_tareas_table(items: list[Any], empty_msg: str, header_bg: Any) -> Table:
        headers = [
            Paragraph("Fecha", styles["th"]),
            Paragraph("Código / Equipo o Área", styles["th"]),
            Paragraph("Actividad Programada", styles["th"]),
            Paragraph("Unidad / Lote", styles["th"]),
            Paragraph("Frec.", styles["th"]),
            Paragraph("Min.", styles["th"]),
            Paragraph("Responsables / Apoyo", styles["th"]),
            Paragraph("Estado", styles["th"]),
        ]
        t_rows: list[list[Any]] = [headers]
        if not items:
            t_rows.append(
                [Paragraph(empty_msg, styles["td_center"]), "", "", "", "", "", "", ""]
            )
        else:
            for t in items:
                if t.activo:
                    equipo_str = f"<b>{_safe_text(t.activo.codigo_activo)}</b><br/>{_safe_text(t.activo.nombre)}"
                else:
                    equipo_str = _safe_text(t.area_equipo_texto)

                pm_tag = f"<b>[{_safe_text(t.plan_maestro.codigo_tarea)}]</b> " if t.plan_maestro else ""
                unidad_parts = []
                if t.unidad_ref:
                    unidad_parts.append(_safe_text(t.unidad_ref))
                if t.cantidad_unidades:
                    unidad_parts.append(f"({t.cantidad_unidades} u.)")
                unidad_str = " ".join(unidad_parts) if unidad_parts else "—"

                resp_names = [
                    f"{u.codigo_tecnico + ' - ' if u.codigo_tecnico else ''}{u.nombre_completo}"
                    for u in (t.responsables or [])
                ]
                resp_str = ", ".join(resp_names) if resp_names else "Sin asignar"
                if t.apoyo_externo:
                    resp_str += f"\n[Apoyo: {t.apoyo_externo}]"

                estado_str = getattr(t.estado, "value", str(t.estado))
                t_rows.append(
                    [
                        Paragraph(_fmt_date(t.fecha_programada), styles["td_center"]),
                        Paragraph(equipo_str, styles["td"]),
                        Paragraph(f"{pm_tag}{_safe_text(t.actividad)}", styles["td"]),
                        Paragraph(unidad_str, styles["td_center"]),
                        Paragraph(_safe_text(t.frecuencia), styles["td_center"]),
                        Paragraph(str(t.tiempo_estimado_min or 0), styles["td_center"]),
                        Paragraph(_safe_text(resp_str), styles["td"]),
                        Paragraph(f"<b>{_safe_text(estado_str)}</b>", styles["td_center"]),
                    ]
                )

        col_w = [
            total_w * 0.09,
            total_w * 0.19,
            total_w * 0.27,
            total_w * 0.10,
            total_w * 0.08,
            total_w * 0.05,
            total_w * 0.13,
            total_w * 0.09,
        ]
        tbl = Table(t_rows, colWidths=col_w, repeatRows=1)
        ts = [
            ("BACKGROUND", (0, 0), (-1, 0), header_bg),
            ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
        ]
        if not items:
            ts.append(("SPAN", (0, 1), (-1, 1)))
        tbl.setStyle(TableStyle(ts))
        return tbl

    tareas_si = [
        t for t in tareas if getattr(t.estado, "value", str(t.estado)) == "COMPLETADA"
    ]
    tareas_no = [
        t for t in tareas if getattr(t.estado, "value", str(t.estado)) != "COMPLETADA"
    ]

    story.append(
        _section_banner(
            styles,
            f"1. ACTIVIDADES COMPLETADAS / EJECUTADAS ({len(tareas_si)})",
            total_w,
        )
    )
    story.append(Spacer(1, 4))
    story.append(
        _build_tareas_table(
            tareas_si,
            "No hay actividades completadas en esta semana.",
            GREEN_OK,
        )
    )
    story.append(Spacer(1, 10))

    story.append(
        _section_banner(
            styles,
            f"2. ACTIVIDADES NO COMPLETADAS / PENDIENTES ({len(tareas_no)})",
            total_w,
        )
    )
    story.append(Spacer(1, 4))
    story.append(
        _build_tareas_table(
            tareas_no,
            "Todas las actividades planificadas de esta semana fueron completadas.",
            NAVY,
        )
    )

    historial_items = list(getattr(semana, "historial", None) or [])
    if historial_items:
        PLANIF_ACCION_LABELS = {
            "SEMANA_CREADA": "Semana creada",
            "SEMANA_ACTUALIZADA": "Semana actualizada",
            "TAREA_PROGRAMADA": "Actividad programada",
            "TAREA_MANUAL_CREADA": "Actividad manual creada",
            "TAREA_ACTUALIZADA": "Actividad modificada",
            "ESTADO_CAMBIADO": "Cambio de estado",
            "TAREA_MOVIDA_SALIDA": "Reprogramada a otra semana",
            "TAREA_MOVIDA_ENTRADA": "Recibida de otra semana",
        }
        story.append(Spacer(1, 10))
        story.append(
            _section_banner(
                styles,
                f"3. HISTORIAL DE AUDITORÍA Y REPROGRAMACIONES ({len(historial_items)})",
                total_w,
            )
        )
        story.append(Spacer(1, 4))
        h_rows: list[list[Any]] = [
            [
                Paragraph("Fecha / Hora", styles["th"]),
                Paragraph("Usuario", styles["th"]),
                Paragraph("Acción", styles["th"]),
                Paragraph("Detalle de Auditoría", styles["th"]),
            ]
        ]
        for h in historial_items[:30]:
            u_name = h.usuario.nombre_completo if h.usuario else "Sistema"
            accion_label = PLANIF_ACCION_LABELS.get(h.accion, h.accion)
            h_rows.append(
                [
                    Paragraph(_fmt_dt(h.created_at), styles["td_center"]),
                    Paragraph(_safe_text(u_name), styles["td"]),
                    Paragraph(f"<b>{_safe_text(accion_label)}</b>", styles["td_center"]),
                    Paragraph(_safe_text(h.detalle), styles["td"]),
                ]
            )
        h_tbl = Table(
            h_rows,
            colWidths=[total_w * 0.14, total_w * 0.18, total_w * 0.18, total_w * 0.50],
            repeatRows=1,
        )
        h_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), SLATE),
                    ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
                ]
            )
        )
        story.append(h_tbl)

    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, "RM-PSM-01"),
        onLaterPages=lambda c, d: _draw_page_footer(c, d, "RM-PSM-01"),
        canvasmaker=_NumberedCanvas,
    )
    return buf.getvalue()


# =========================================================
# 2. PDF ORDEN DE TRABAJO CON FOTOS Y FIRMAS (RM-OTC-01)
# =========================================================
def _append_ot_story(
    story: list[Any],
    styles: dict[str, ParagraphStyle],
    total_w: float,
    ot: Any,
    evidencias_bytes: dict[int, bytes | None],
) -> None:
    """Genera el formato oficial RM-OTC-01 idéntico a formato.pdf."""
    tipo_str = getattr(ot.tipo_mantenimiento, "value", str(ot.tipo_mantenimiento)).upper()

    # 1. Encabezado idéntico a formato.pdf
    story.append(
        _official_header_table(
            styles=styles,
            codigo_formato="RM-OTC-01",
            titulo="REGISTRO DE ORDEN DE TRABAJO Y LIBERACIÓN DE EQUIPOS Y ÁREAS",
            subtitulo=f"Orden de Trabajo N° {ot.codigo_ot}",
            total_width=total_w,
            referencia_extra=f"<b>OT:</b> {_safe_text(ot.codigo_ot)}",
        )
    )

    # 2. Bloque de Datos Generales (idéntico a formato.pdf)
    activo_nombre = ot.activo.nombre if ot.activo else "Intervención de Área / General"
    cod_equipo = ot.codigo_interno_equipo or (ot.activo.codigo_activo if ot.activo else "—")
    resp_nombre = ot.realizado_por.nombre_completo if ot.realizado_por else "—"
    if ot.realizado_por and getattr(ot.realizado_por, "codigo_tecnico", None):
        resp_nombre = f"{ot.realizado_por.codigo_tecnico} · {resp_nombre}"

    f_emision = ot.fecha_emision
    dia_s = f"{f_emision.day:02d}" if f_emision else "—"
    mes_s = f"{f_emision.month:02d}" if f_emision else "—"
    anio_s = f"{f_emision.year}" if f_emision else "—"

    def _chk(target: str) -> str:
        return "X" if tipo_str == target else " "

    tipo_row = [
        Paragraph("<b>Tipo de Mantenimiento</b>", styles["td"]),
        Paragraph(f"<b>Preventivo:</b> [{_chk('PREVENTIVO')}]", styles["td_center"]),
        Paragraph(f"<b>Correctivo:</b> [{_chk('CORRECTIVO')}]", styles["td_center"]),
        Paragraph(f"<b>Temporal:</b> [{_chk('TEMPORAL')}]", styles["td_center"]),
        Paragraph(f"<b>Otro:</b> [{_chk('OTRO')}]", styles["td_center"]),
    ]
    tipo_tbl = Table(
        [tipo_row],
        colWidths=[total_w * 0.24, total_w * 0.19, total_w * 0.19, total_w * 0.19, total_w * 0.19],
    )
    tipo_tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.6, SLATE),
                ("BACKGROUND", (0, 0), (0, 0), ACCENT_BG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(tipo_tbl)

    gen_rows = [
        [
            Paragraph("<b>Equipo/Maquina</b>", styles["td"]),
            Paragraph(_safe_text(activo_nombre), styles["td"]),
            Paragraph("<b>FECHA DE EMISIÓN</b>", styles["td_center"]),
            "",
            "",
        ],
        [
            Paragraph("<b>Area/Zona</b>", styles["td"]),
            Paragraph(_safe_text(ot.area_zona), styles["td"]),
            Paragraph("<b>DÍA</b>", styles["td_center"]),
            Paragraph("<b>MES</b>", styles["td_center"]),
            Paragraph("<b>AÑO</b>", styles["td_center"]),
        ],
        [
            Paragraph("<b>Codigo Interno</b>", styles["td"]),
            Paragraph(_safe_text(cod_equipo), styles["td"]),
            Paragraph(dia_s, styles["td_center"]),
            Paragraph(mes_s, styles["td_center"]),
            Paragraph(anio_s, styles["td_center"]),
        ],
        [
            Paragraph("<b>Responsable Mantenimiento:</b>", styles["td"]),
            Paragraph(_safe_text(resp_nombre), styles["td"]),
            "",
            "",
            "",
        ],
    ]
    gen_tbl = Table(
        gen_rows,
        colWidths=[total_w * 0.24, total_w * 0.52, total_w * 0.08, total_w * 0.08, total_w * 0.08],
    )
    gen_tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.6, SLATE),
                ("BACKGROUND", (0, 0), (0, -1), ACCENT_BG),
                ("BACKGROUND", (2, 0), (4, 1), ACCENT_BG),
                ("SPAN", (2, 0), (4, 0)),
                ("SPAN", (1, 3), (4, 3)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(gen_tbl)

    # 3. CONCILIACION DE PIEZAS Y PARTES (mínimo 7 filas como formato.pdf)
    story.append(_section_banner(styles, "CONCILIACION DE PIEZAS Y PARTES", total_w))
    piezas_list = list(getattr(ot, "conciliacion_piezas", None) or [])
    total_piezas_rows = max(7, len(piezas_list))
    piezas_rows: list[list[Any]] = [
        [
            Paragraph("Item", styles["th"]),
            Paragraph("Ingreso", styles["th"]),
            Paragraph("Egreso", styles["th"]),
            Paragraph("Justificacion", styles["th"]),
        ]
    ]
    for i in range(total_piezas_rows):
        p = piezas_list[i] if i < len(piezas_list) else {}
        piezas_rows.append(
            [
                Paragraph(str(i + 1), styles["td_center"]),
                Paragraph(_safe_text(p.get("ingreso"), ""), styles["td"]),
                Paragraph(_safe_text(p.get("egreso"), ""), styles["td"]),
                Paragraph(_safe_text(p.get("justificacion"), ""), styles["td"]),
            ]
        )
    piezas_tbl = Table(
        piezas_rows,
        colWidths=[total_w * 0.08, total_w * 0.24, total_w * 0.24, total_w * 0.44],
    )
    piezas_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), SLATE),
                ("GRID", (0, 0), (-1, -1), 0.5, SLATE),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 3.5),
            ]
        )
    )
    story.append(piezas_tbl)

    # 4. ACTIVIDADES (Observación | Área | Fotografia)
    story.append(_section_banner(styles, "ACTIVIDADES", total_w))
    evidencias = list(ot.evidencias or [])
    items = list(ot.checklist_items or [])
    chk_obs_map = {
        (item.descripcion_tarea or "").strip()[:120]: (item.observacion or "").strip()
        for item in items
    }
    grouped_evs: dict[str, list[Any]] = {}
    for ev in evidencias:
        key = (ev.area_equipo_detalle or "Evidencia General").strip()
        grouped_evs.setdefault(key, []).append(ev)

    act_rows: list[list[Any]] = [
        [
            Paragraph("Observación", styles["th"]),
            Paragraph("Área", styles["th"]),
            Paragraph("Fotografia", styles["th"]),
        ]
    ]
    photo_col_w = total_w * 0.36 - 10
    if not grouped_evs and not items:
        act_rows.append(
            [
                Paragraph("Sin actividades registradas.", styles["td_center"]),
                Paragraph("—", styles["td_center"]),
                Paragraph("—", styles["td_center"]),
            ]
        )
    else:
        rendered_keys: set[str] = set()
        for act_label, group_evs in grouped_evs.items():
            rendered_keys.add(act_label)
            if len(group_evs) == 1:
                rl_img = _prepare_rl_image(
                    evidencias_bytes.get(group_evs[0].id),
                    max_width=min(165.0, photo_col_w),
                    max_height=110.0,
                )
                img_cell: Any = (
                    rl_img
                    if rl_img is not None
                    else Paragraph("<i>[Imagen no disponible]</i>", styles["td_center"])
                )
            else:
                sub_cols = 2
                cell_w = photo_col_w / sub_cols
                sub_rows: list[list[Any]] = []
                curr_row: list[Any] = []
                for ev in group_evs:
                    rl_img = _prepare_rl_image(
                        evidencias_bytes.get(ev.id),
                        max_width=max(55.0, cell_w - 6),
                        max_height=80.0,
                    )
                    curr_row.append(
                        rl_img
                        if rl_img is not None
                        else Paragraph("<i>[N/D]</i>", styles["td_center"])
                    )
                    if len(curr_row) == sub_cols:
                        sub_rows.append(curr_row)
                        curr_row = []
                if curr_row:
                    while len(curr_row) < sub_cols:
                        curr_row.append("")
                    sub_rows.append(curr_row)
                img_cell = Table(sub_rows, colWidths=[cell_w] * sub_cols)
                img_cell.setStyle(
                    TableStyle(
                        [
                            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("PADDING", (0, 0), (-1, -1), 2),
                        ]
                    )
                )

            act_obs = chk_obs_map.get(act_label, "")
            autores = []
            for ev in group_evs:
                autor = ev.subido_por.nombre_completo if ev.subido_por else f"Usuario #{ev.subido_por_id}"
                if autor not in autores:
                    autores.append(autor)
            ultima_fecha = _fmt_dt(group_evs[-1].created_at)

            obs_lines = [f"<b>{_safe_text(act_label)}</b>"]
            if act_obs:
                obs_lines.append(_safe_text(act_obs))
            obs_lines.append(
                f"<font size='7'>Por: {_safe_text(', '.join(autores))} · {ultima_fecha}</font>"
            )
            area_lbl = ot.area_zona or (ot.activo.ubicacion.nombre if ot.activo and ot.activo.ubicacion else activo_nombre)
            act_rows.append(
                [
                    Paragraph("<br/>".join(obs_lines), styles["td"]),
                    Paragraph(_safe_text(area_lbl), styles["td_center"]),
                    img_cell,
                ]
            )

        for item in items:
            lbl = (item.descripcion_tarea or "").strip()[:120]
            if lbl in rendered_keys:
                continue
            obs_lines = [f"<b>{_safe_text(item.descripcion_tarea)}</b>"]
            if item.observacion:
                obs_lines.append(_safe_text(item.observacion))
            area_lbl = ot.area_zona or activo_nombre
            act_rows.append(
                [
                    Paragraph("<br/>".join(obs_lines), styles["td"]),
                    Paragraph(_safe_text(area_lbl), styles["td_center"]),
                    Paragraph("—", styles["td_center"]),
                ]
            )

    act_tbl = Table(act_rows, colWidths=[total_w * 0.44, total_w * 0.20, total_w * 0.36], repeatRows=1)
    act_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), SLATE),
                ("GRID", (0, 0), (-1, -1), 0.5, SLATE),
                ("ALIGN", (2, 1), (2, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(act_tbl)

    # 5. REPORTE DEL TRABAJO y OBSERVACIONES DE MANTENIMIENTO
    rep_obs_rows = [
        [Paragraph(f"<b>REPORTE DEL TRABAJO</b><br/>{_safe_text(ot.reporte_trabajo)}", styles["td"])],
        [Paragraph(f"<b>OBSERVACIONES DE MANTENIMIENTO</b><br/>{_safe_text(ot.observaciones_mtto)}", styles["td"])],
    ]
    if ot.observaciones_produccion:
        rep_obs_rows.append(
            [Paragraph(f"<b>OBSERVACIONES DE CALIDAD / INOCUIDAD</b><br/>{_safe_text(ot.observaciones_produccion)}", styles["td"])]
        )
    rep_obs_tbl = Table(rep_obs_rows, colWidths=[total_w])
    rep_obs_tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.6, SLATE),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(rep_obs_tbl)
    story.append(Spacer(1, 5))

    # 6. INSTRUCCIONES DE SEGURIDAD (4 ítems idénticos a formato.pdf)
    def _checklist_box(title: str, criteria: list[str]) -> Table:
        rows_c: list[list[Any]] = [
            [Paragraph(f"<b>{_safe_text(title)}</b>", styles["td"]), "", "", "", "", ""]
        ]
        for c in criteria:
            rows_c.append(
                [
                    Paragraph(_safe_text(c), styles["td"]),
                    Paragraph("SI", styles["td_center"]),
                    Paragraph(" ", styles["td_center"]),
                    Paragraph("NO", styles["td_center"]),
                    Paragraph(" ", styles["td_center"]),
                    Paragraph("OBS", styles["td"]),
                ]
            )
        t_box = Table(
            rows_c,
            colWidths=[total_w * 0.48, total_w * 0.04, total_w * 0.05, total_w * 0.04, total_w * 0.05, total_w * 0.34],
        )
        t_box.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.7, SLATE),
                    ("SPAN", (0, 0), (-1, 0)),
                    ("BACKGROUND", (0, 0), (-1, 0), ACCENT_BG),
                    ("GRID", (2, 1), (2, -1), 0.6, SLATE),
                    ("GRID", (4, 1), (4, -1), 0.6, SLATE),
                    ("LINEBELOW", (5, 1), (5, -1), 0.5, BORDER_GRAY),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                ]
            )
        )
        return t_box

    story.append(
        _checklist_box(
            "INSTRUCCIONES DE SEGURIDAD",
            [
                "MAQUINA DESENERGIZADA",
                "MATERIAL O PRODUCTO CERCANO DEBE SER AISLADO",
                "TODOS LOS EPP Y AST, PARA EL TRABAJO SOLICITADO",
                "AREA CERCADA CON CONOS Y CINTAS DE PELIGRO",
            ],
        )
    )
    story.append(Spacer(1, 5))

    # 7. CRITERIOS DE VERIFICACIÓN DE LIMPIEZA Y SANITIZACIÓN (7 ítems idénticos a formato.pdf)
    story.append(
        _checklist_box(
            "CRITERIOS DE VERIFICACIÓN DE LIMPIEZA Y SANITIZACIÓN",
            [
                "ÁREA LIMPIA Y ORDENADA",
                "LIBRE DE HERRAMIENTAS Y MATERIALES",
                "AUSENCIA DE MATERIAL METÁLICO/PLÁSTICO",
                "EQUIPO CORRECTAMENTO ARMADO/INSTALADO",
                "GUARDAS/PROTECCIONES ASEGURADAS",
                "ÁREA/EQUIPO APTO PARA SU USO",
                "LIMPIEZA REALIZADA",
            ],
        )
    )
    story.append(Spacer(1, 5))

    # 8. LIBERA LIMPIEZA PRODUCCIÓN / VERIFICA LIMPIEZA CALIDAD
    verif_nombre = ot.verificado_por.nombre_completo if ot.verificado_por else "________________________"
    verif_fecha = _fmt_dt(ot.verificado_at) if ot.verificado_at else "________________"
    aprob_nombre = ot.aprobado_por.nombre_completo if ot.aprobado_por else "________________________"
    aprob_fecha = _fmt_dt(ot.aprobado_at) if ot.aprobado_at else "________________"

    lib_rows = [
        [
            Paragraph("<b>LIBERA LIMPIEZA PRODUCCIÓN</b>", styles["td"]),
            Paragraph(_safe_text(aprob_nombre), styles["td"]),
            Paragraph("<b>FECHA LIBERACIÓN</b>", styles["td"]),
            Paragraph(_safe_text(aprob_fecha), styles["td"]),
        ],
        [
            Paragraph("<b>VERIFICA LIMPIEZA CALIDAD</b>", styles["td"]),
            Paragraph(_safe_text(verif_nombre), styles["td"]),
            Paragraph("<b>FECHA VERIFICACIÓN:</b>", styles["td"]),
            Paragraph(_safe_text(verif_fecha), styles["td"]),
        ],
    ]
    lib_tbl = Table(lib_rows, colWidths=[total_w * 0.28, total_w * 0.26, total_w * 0.22, total_w * 0.24])
    lib_tbl.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (1, 0), (1, 1), 0.6, SLATE),
                ("LINEBELOW", (3, 0), (3, 1), 0.6, SLATE),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(lib_tbl)
    story.append(Spacer(1, 6))

    # 9. Firmas Digitales (REALIZA | APROBACIÓN | VERIFICACIÓN)
    def _sig_cell(
        titulo_rol: str,
        subtitulo_cargo: str,
        user_obj: Any,
        dt_firma: datetime | None,
        firma_data_url: str | None = None,
    ) -> list[Any]:
        sig_img = _prepare_rl_image(_decode_data_url(firma_data_url), max_width=115.0, max_height=40.0)
        nombre_line = (
            f"<b>{_safe_text(user_obj.nombre_completo)}</b><br/>"
            f"<font size='7'>Fecha: {_fmt_dt(dt_firma)}</font><br/>"
            if user_obj is not None
            else "<br/>"
        )
        html = (
            f"{nombre_line}"
            f"<b>{_safe_text(titulo_rol)}</b><br/>"
            f"<font size='7.5'>{_safe_text(subtitulo_cargo)}</font>"
        )
        if sig_img is not None:
            sig_img.hAlign = "CENTER"
            return [sig_img, Spacer(1, 2), Paragraph(html, styles["sig_body"])]
        return [Spacer(1, 26), Paragraph(html, styles["sig_body"])]

    sig_table = Table(
        [
            [
                _sig_cell(
                    "REALIZA",
                    "Analista de mantenimiento",
                    ot.realizado_por,
                    ot.fecha_fin,
                    getattr(ot, "firma_realizado_img", None),
                ),
                _sig_cell(
                    "APROBACIÓN",
                    "Responsable de área",
                    ot.aprobado_por,
                    ot.aprobado_at,
                    getattr(ot, "firma_aprobado_img", None),
                ),
                _sig_cell(
                    "VERIFICACIÓN",
                    "Aseguramiento de la calidad e inocuidad",
                    ot.verificado_por,
                    ot.verificado_at,
                    getattr(ot, "firma_verificado_img", None),
                ),
            ],
        ],
        colWidths=[total_w / 3.0] * 3,
    )
    sig_table.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, 0), (-1, 0), 0.7, SLATE),
                ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(sig_table)
    story.append(Spacer(1, 16))

    # 10. CONTROL DE CAMBIOS DE LA OT
    story.append(_section_banner(styles, "CONTROL DE CAMBIOS", total_w))
    historial = list(getattr(ot, "historial", None) or [])
    cc_rows: list[list[Any]] = [
        [
            Paragraph("Fecha / Hora", styles["th"]),
            Paragraph("Usuario", styles["th"]),
            Paragraph("Acción", styles["th"]),
            Paragraph("Detalle del Cambio", styles["th"]),
        ]
    ]
    if not historial:
        cc_rows.append(
            [
                Paragraph("—", styles["td_center"]),
                Paragraph("—", styles["td_center"]),
                Paragraph("—", styles["td_center"]),
                Paragraph("Sin modificaciones registradas.", styles["td"]),
            ]
        )
    else:
        for h in historial:
            u_name = h.usuario.nombre_completo if getattr(h, "usuario", None) else "Sistema"
            accion_txt = str(getattr(h, "accion", "") or "").replace("_", " ").strip()
            cc_rows.append(
                [
                    Paragraph(_fmt_dt(getattr(h, "created_at", None)), styles["td_center"]),
                    Paragraph(_safe_text(u_name), styles["td"]),
                    Paragraph(f"<b>{_safe_text(accion_txt)}</b>", styles["td_center"]),
                    Paragraph(_safe_text(getattr(h, "detalle", "")), styles["td"]),
                ]
            )
    cc_tbl = Table(
        cc_rows,
        colWidths=[total_w * 0.16, total_w * 0.22, total_w * 0.18, total_w * 0.44],
        repeatRows=1,
    )
    cc_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), SLATE),
                ("GRID", (0, 0), (-1, -1), 0.5, SLATE),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 3.5),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
            ]
        )
    )
    story.append(cc_tbl)


def _format_ot_rev_footer(ot: Any) -> str:
    codigo = str(getattr(ot, "codigo_ot", "") or "")
    last_part = codigo.split("-")[-1] if "-" in codigo else codigo
    try:
        rev_num = f"{int(last_part):02d}"
    except ValueError:
        rev_num = f"{int(getattr(ot, 'id', 1) or 1):02d}"
    fecha_ot = ot.fecha_emision.strftime("%d-%m-%Y") if getattr(ot, "fecha_emision", None) else "—"
    return f"REV {rev_num}/ {fecha_ot}"


def build_ot_pdf(ot: Any, evidencias_bytes: dict[int, bytes | None]) -> bytes:
    buf = io.BytesIO()
    page_size = A4
    margin = 26.0
    total_w = page_size[0] - (margin * 2)
    styles = _build_styles()
    doc = SimpleDocTemplate(
        buf,
        pagesize=page_size,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=40.0,
        title=f"RM-OTC-01_{ot.codigo_ot}",
    )
    story: list[Any] = []
    _append_ot_story(story, styles, total_w, ot, evidencias_bytes)
    footer_left = _format_ot_rev_footer(ot)
    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, "RM-OTC-01", footer_left=footer_left),
        onLaterPages=lambda c, d: _draw_page_footer(c, d, "RM-OTC-01", footer_left=footer_left),
        canvasmaker=_NumberedCanvas,
    )
    return buf.getvalue()


def build_ot_lote_pdf(bundle: list[tuple[Any, dict[int, bytes | None]]]) -> bytes:
    buf = io.BytesIO()
    page_size = A4
    margin = 26.0
    total_w = page_size[0] - (margin * 2)
    styles = _build_styles()
    doc = SimpleDocTemplate(
        buf,
        pagesize=page_size,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=40.0,
        title="RM-OTC-01_Lote_OTs",
    )
    story: list[Any] = []
    for idx, (ot, ev_bytes) in enumerate(bundle):
        if idx > 0:
            story.append(PageBreak())
        _append_ot_story(story, styles, total_w, ot, ev_bytes)
    first_ot = bundle[0][0] if bundle else None
    if first_ot is not None:
        lote_footer_left = _format_ot_rev_footer(first_ot) if len(bundle) == 1 else f"REV Lote ({len(bundle)} OTs)"
    else:
        lote_footer_left = "REV 01"
    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, "RM-OTC-01", footer_left=lote_footer_left),
        onLaterPages=lambda c, d: _draw_page_footer(c, d, "RM-OTC-01", footer_left=lote_footer_left),
        canvasmaker=_NumberedCanvas,
    )
    return buf.getvalue()


# =========================================================
# 3. PDF BITÁCORA DE MANTENIMIENTO (RM-BTM-01)
# =========================================================
def build_bitacora_pdf(
    registros: list[Any],
    filtros_descripcion: str,
    evidencias_bytes: dict[int, bytes | None],
) -> bytes:
    buf = io.BytesIO()
    page_size = landscape(A4)
    margin = 24.0
    total_w = page_size[0] - (margin * 2)
    styles = _build_styles()

    doc = SimpleDocTemplate(
        buf,
        pagesize=page_size,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=30.0,
        title="RM-BTM-01_Bitacora_Mantenimiento",
    )

    story: list[Any] = []
    story.append(
        _official_header_table(
            styles=styles,
            codigo_formato="RM-BTM-01",
            titulo="BITÁCORA DE MANTENIMIENTO Y TRABAJOS NO PLANIFICADOS",
            subtitulo=f"Alcance: {filtros_descripcion}  |  Registros: {len(registros)}",
            total_width=total_w,
        )
    )
    story.append(Spacer(1, 10))

    headers = [
        Paragraph("#", styles["th"]),
        Paragraph("Fecha / Sem", styles["th"]),
        Paragraph("Equipo / Área", styles["th"]),
        Paragraph("Hallazgo Detectado", styles["th"]),
        Paragraph("Actividad Realizada", styles["th"]),
        Paragraph("Tipo / Prior.", styles["th"]),
        Paragraph("Min.", styles["th"]),
        Paragraph("Responsables", styles["th"]),
        Paragraph("OT / Estado", styles["th"]),
    ]
    rows: list[list[Any]] = [headers]

    if not registros:
        rows.append(
            [
                Paragraph("No existen registros de bitácora para los filtros seleccionados.", styles["td_center"]),
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
            ]
        )
    else:
        for r in registros:
            if r.activo:
                eq = f"<b>{_safe_text(r.activo.codigo_activo)}</b><br/>{_safe_text(r.activo.nombre)}"
            else:
                eq = _safe_text(r.equipo_texto)
            if r.unidad_ref:
                eq += f"<br/><i>({_safe_text(r.unidad_ref)})</i>"

            tipo = getattr(r.tipo_mantenimiento, "value", str(r.tipo_mantenimiento))
            prio = getattr(r.prioridad, "value", str(r.prioridad))
            est = getattr(r.estado, "value", str(r.estado))
            ot_txt = r.orden_trabajo.codigo_ot if r.orden_trabajo else "Sin OT"
            resps = ", ".join(
                f"{u.codigo_tecnico or u.nombre_completo}" for u in (r.responsables or [])
            ) or "—"

            rows.append(
                [
                    Paragraph(str(r.id), styles["td_center"]),
                    Paragraph(f"{_fmt_date(r.fecha_inicio)}<br/>S{r.numero_semana:02d}-{r.anio}", styles["td_center"]),
                    Paragraph(eq, styles["td"]),
                    Paragraph(_safe_text(r.descripcion_hallazgo), styles["td"]),
                    Paragraph(_safe_text(r.actividad_realizada), styles["td"]),
                    Paragraph(f"{_safe_text(tipo)}<br/><b>{_safe_text(prio)}</b>", styles["td_center"]),
                    Paragraph(str(r.tiempo_empleado_min or "—"), styles["td_center"]),
                    Paragraph(_safe_text(resps), styles["td"]),
                    Paragraph(f"<b>{_safe_text(ot_txt)}</b><br/>{_safe_text(est)}", styles["td_center"]),
                ]
            )

    col_w = [
        total_w * 0.04,
        total_w * 0.09,
        total_w * 0.16,
        total_w * 0.19,
        total_w * 0.21,
        total_w * 0.09,
        total_w * 0.05,
        total_w * 0.09,
        total_w * 0.08,
    ]
    tbl = Table(rows, colWidths=col_w, repeatRows=1)
    ts = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("PADDING", (0, 0), (-1, -1), 4),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
    ]
    if not registros:
        ts.append(("SPAN", (0, 1), (-1, 1)))
    tbl.setStyle(TableStyle(ts))
    story.append(tbl)

    # Anexo fotográfico cuando existan evidencias descargadas
    ev_entries: list[tuple[Any, Any]] = []
    for r in registros:
        for ev in (r.evidencias or []):
            if ev.id in evidencias_bytes:
                ev_entries.append((r, ev))

    if ev_entries:
        story.append(Spacer(1, 12))
        story.append(_section_banner(styles, "ANEXO FOTOGRÁFICO DE BITÁCORA", total_w))
        ev_rows: list[list[Any]] = [
            [
                Paragraph("Registro # / Equipo", styles["th"]),
                Paragraph("Fotografía", styles["th"]),
                Paragraph("Observación y Autor", styles["th"]),
            ]
        ]
        for reg, ev in ev_entries:
            eq_label = reg.activo.nombre if reg.activo else (reg.equipo_texto or "—")
            rl_img = _prepare_rl_image(evidencias_bytes.get(ev.id), max_width=165.0, max_height=110.0)
            img_cell = (
                rl_img
                if rl_img is not None
                else Paragraph("<i>[Imagen no disponible]</i>", styles["td_center"])
            )
            autor = ev.subido_por.nombre_completo if ev.subido_por else f"Usuario #{ev.subido_por_id}"
            ev_rows.append(
                [
                    Paragraph(
                        f"<b>Bitácora #{reg.id}</b><br/>{_safe_text(eq_label)}<br/>{_fmt_date(reg.fecha_inicio)}",
                        styles["td"],
                    ),
                    img_cell,
                    Paragraph(
                        f"<b>Observación:</b> {_safe_text(ev.observacion)}<br/>"
                        f"<b>Subido por:</b> {_safe_text(autor)} ({_fmt_dt(ev.created_at)})",
                        styles["td"],
                    ),
                ]
            )
        ev_tbl = Table(ev_rows, colWidths=[total_w * 0.25, total_w * 0.32, total_w * 0.43], repeatRows=1)
        ev_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), SLATE),
                    ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                    ("ALIGN", (1, 1), (1, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(ev_tbl)

    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, "RM-BTM-01"),
        onLaterPages=lambda c, d: _draw_page_footer(c, d, "RM-BTM-01"),
        canvasmaker=_NumberedCanvas,
    )
    return buf.getvalue()


# =========================================================
# 4. PDF REPORTE POR TÉCNICOS (HORAS Y TAREAS)
# =========================================================
def build_tecnicos_pdf(data: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    page_size = landscape(A4)
    margin = 26.0
    total_w = page_size[0] - (margin * 2)
    styles = _build_styles()

    doc = SimpleDocTemplate(
        buf,
        pagesize=page_size,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=30.0,
        title="Reporte_Tecnicos_Horas_Tareas",
    )

    f_desde = data.get("fecha_desde") or "Inicio"
    f_hasta = data.get("fecha_hasta") or "Hoy"
    story: list[Any] = [
        _official_header_table(
            styles=styles,
            codigo_formato="KPI-TEC-01",
            titulo="REPORTE DE PRODUCTIVIDAD POR TÉCNICO (HORAS Y TAREAS)",
            subtitulo=f"Período: {f_desde} al {f_hasta}",
            total_width=total_w,
        ),
        Spacer(1, 10),
    ]

    headers = [
        Paragraph("Código / Técnico", styles["th"]),
        Paragraph("Rol", styles["th"]),
        Paragraph("Planificación (Comp/Tot)", styles["th"]),
        Paragraph("Bitácora (Comp/Tot)", styles["th"]),
        Paragraph("OTs (Cerr/Tot)", styles["th"]),
        Paragraph("Total Tareas", styles["th"]),
        Paragraph("Horas Trabajadas", styles["th"]),
        Paragraph("Cumplimiento", styles["th"]),
    ]
    rows: list[list[Any]] = [headers]
    items = data.get("items") or []
    if not items:
        rows.append([Paragraph("Sin registros.", styles["td_center"]), "", "", "", "", "", "", ""])
    else:
        for r in items:
            cod = f"{r['codigo_tecnico']} · " if r.get("codigo_tecnico") else ""
            rows.append(
                [
                    Paragraph(f"<b>{_safe_text(cod + r['nombre_completo'])}</b>", styles["td"]),
                    Paragraph(_safe_text(r["rol"]), styles["td_center"]),
                    Paragraph(f"{r['plan_completadas']} / {r['plan_total']}", styles["td_center"]),
                    Paragraph(f"{r['bitacora_completadas']} / {r['bitacora_total']}", styles["td_center"]),
                    Paragraph(f"{r['ots_cerradas']} / {r['ots_total']}", styles["td_center"]),
                    Paragraph(f"<b>{r['total_completadas']} / {r['total_tareas']}</b>", styles["td_center"]),
                    Paragraph(f"<b>{r['total_horas']} h</b> ({r['total_minutos']} min)", styles["td_center"]),
                    Paragraph(f"<b>{r['cumplimiento_pct']}%</b>", styles["td_center"]),
                ]
            )

    tbl = Table(
        rows,
        colWidths=[
            total_w * 0.24,
            total_w * 0.09,
            total_w * 0.12,
            total_w * 0.12,
            total_w * 0.11,
            total_w * 0.11,
            total_w * 0.12,
            total_w * 0.09,
        ],
        repeatRows=1,
    )
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 5),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
            ]
        )
    )
    story.append(tbl)

    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, "KPI-TEC-01"),
        onLaterPages=lambda c, d: _draw_page_footer(c, d, "KPI-TEC-01"),
        canvasmaker=_NumberedCanvas,
    )
    return buf.getvalue()
