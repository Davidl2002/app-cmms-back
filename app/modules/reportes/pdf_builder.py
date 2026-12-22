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
        "<b>Versión:</b> 01",
        f"<b>Emisión:</b> {now_ec}",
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
    """Convierte bytes de imagen a PNG RGB en memoria escalado proporcionalmente."""
    if not image_bytes:
        return None
    try:
        with PILImage.open(io.BytesIO(image_bytes)) as img:
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            orig_w, orig_h = img.size
            if orig_w <= 0 or orig_h <= 0:
                return None
            ratio = min(max_width / float(orig_w), max_height / float(orig_h), 1.0)
            draw_w = max(24.0, orig_w * ratio)
            draw_h = max(24.0, orig_h * ratio)

            out_buf = io.BytesIO()
            img.save(out_buf, format="PNG")
            out_buf.seek(0)
            return RLImage(out_buf, width=draw_w, height=draw_h)
    except Exception:
        return None


def _draw_page_footer(canvas_obj: Any, doc: Any, codigo_formato: str) -> None:
    canvas_obj.saveState()
    canvas_obj.setFont("Helvetica", 7.5)
    canvas_obj.setFillColor(SLATE)
    page_w = doc.pagesize[0]
    canvas_obj.drawString(
        doc.leftMargin,
        16,
        f"ANDESFOODS — Sistema CMMS | Formato Oficial {codigo_formato}",
    )
    canvas_obj.drawRightString(
        page_w - doc.rightMargin,
        16,
        f"Página {canvas_obj.getPageNumber()}",
    )
    canvas_obj.restoreState()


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
    rows: list[list[Any]] = [headers]

    if not tareas:
        rows.append(
            [
                Paragraph("Sin actividades registradas para esta semana.", styles["td_center"]),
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
        for t in tareas:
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
            rows.append(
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
    tbl = Table(rows, colWidths=col_w, repeatRows=1)
    ts = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
    ]
    if not tareas:
        ts.append(("SPAN", (0, 1), (-1, 1)))
    tbl.setStyle(TableStyle(ts))
    story.append(tbl)

    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, "RM-PSM-01"),
        onLaterPages=lambda c, d: _draw_page_footer(c, d, "RM-PSM-01"),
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
    estado_str = getattr(ot.estado, "value", str(ot.estado))
    tipo_str = getattr(ot.tipo_mantenimiento, "value", str(ot.tipo_mantenimiento))

    story.append(
        _official_header_table(
            styles=styles,
            codigo_formato="RM-OTC-01",
            titulo="REGISTRO DE ORDEN DE TRABAJO DE MANTENIMIENTO",
            subtitulo=f"Orden N° {ot.codigo_ot}  |  Estado: {estado_str}",
            total_width=total_w,
            referencia_extra=f"<b>OT:</b> {_safe_text(ot.codigo_ot)}",
        )
    )
    story.append(Spacer(1, 8))

    # Sección 1: Datos Generales del Activo e Intervención
    story.append(_section_banner(styles, "1. DATOS DEL EQUIPO Y EJECUCIÓN", total_w))
    activo_nombre = ot.activo.nombre if ot.activo else "Intervención de Área / General"
    cod_equipo = ot.codigo_interno_equipo or (ot.activo.codigo_activo if ot.activo else "—")
    unidad_txt = ot.unidad_ref or "—"
    if ot.cantidad_unidades:
        unidad_txt = f"{unidad_txt} ({ot.cantidad_unidades} u.)"

    info_rows = [
        [
            Paragraph(f"<b>Equipo / Activo:</b> {_safe_text(activo_nombre)}", styles["td"]),
            Paragraph(f"<b>Código Equipo:</b> {_safe_text(cod_equipo)}", styles["td"]),
        ],
        [
            Paragraph(f"<b>Área / Zona:</b> {_safe_text(ot.area_zona)}", styles["td"]),
            Paragraph(f"<b>Unidad / Lote:</b> {_safe_text(unidad_txt)}", styles["td"]),
        ],
        [
            Paragraph(f"<b>Tipo Mantenimiento:</b> {_safe_text(tipo_str)}", styles["td"]),
            Paragraph(f"<b>Fecha Emisión:</b> {_fmt_date(ot.fecha_emision)}", styles["td"]),
        ],
        [
            Paragraph(f"<b>Inicio Real:</b> {_fmt_dt(ot.fecha_inicio)}", styles["td"]),
            Paragraph(
                f"<b>Fin Real:</b> {_fmt_dt(ot.fecha_fin)}   |   "
                f"<b>Tiempo Invertido:</b> {ot.tiempo_real_min if ot.tiempo_real_min is not None else '—'} min",
                styles["td"],
            ),
        ],
    ]
    info_tbl = Table(info_rows, colWidths=[total_w * 0.52, total_w * 0.48])
    info_tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, LIGHT_BG]),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(info_tbl)
    story.append(Spacer(1, 9))

    # Sección 2: Checklist de Actividades
    story.append(_section_banner(styles, "2. LISTA DE VERIFICACIÓN DE TAREAS (CHECKLIST)", total_w))
    chk_rows: list[list[Any]] = [
        [
            Paragraph("#", styles["th"]),
            Paragraph("Cód. PM", styles["th"]),
            Paragraph("Descripción de la Actividad", styles["th"]),
            Paragraph("Cumple", styles["th"]),
            Paragraph("Auditoría (Usuario / Fecha)", styles["th"]),
        ]
    ]
    items = list(ot.checklist_items or [])
    if not items:
        chk_rows.append(
            [Paragraph("Sin ítems de checklist asociados.", styles["td_center"]), "", "", "", ""]
        )
    else:
        for idx, item in enumerate(items, start=1):
            cod_pm = item.plan_maestro.codigo_tarea if item.plan_maestro else "MANUAL"
            estado_chk = "SI" if item.completada else "PEND."
            audit_str = (
                f"{item.completada_por.nombre_completo} · {_fmt_dt(item.completada_at)}"
                if item.completada_por
                else "—"
            )
            chk_rows.append(
                [
                    Paragraph(str(idx), styles["td_center"]),
                    Paragraph(_safe_text(cod_pm), styles["td_center"]),
                    Paragraph(_safe_text(item.descripcion_tarea), styles["td"]),
                    Paragraph(f"<b>{estado_chk}</b>", styles["td_center"]),
                    Paragraph(_safe_text(audit_str), styles["td"]),
                ]
            )

    chk_tbl = Table(
        chk_rows,
        colWidths=[total_w * 0.06, total_w * 0.12, total_w * 0.42, total_w * 0.10, total_w * 0.30],
        repeatRows=1,
    )
    chk_style = [
        ("BACKGROUND", (0, 0), (-1, 0), SLATE),
        ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("PADDING", (0, 0), (-1, -1), 4),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
    ]
    if not items:
        chk_style.append(("SPAN", (0, 1), (-1, 1)))
    chk_tbl.setStyle(TableStyle(chk_style))
    story.append(chk_tbl)
    story.append(Spacer(1, 9))

    # Sección 3: Reporte Técnico y Observaciones
    story.append(_section_banner(styles, "3. REPORTE DE TRABAJO Y OBSERVACIONES", total_w))
    obs_rows = [
        [Paragraph(f"<b>Reporte Técnico Ejecutado:</b><br/>{_safe_text(ot.reporte_trabajo)}", styles["td"])],
        [Paragraph(f"<b>Observaciones Mantenimiento:</b><br/>{_safe_text(ot.observaciones_mtto)}", styles["td"])],
        [
            Paragraph(
                f"<b>Observaciones Producción / Inocuidad:</b><br/>{_safe_text(ot.observaciones_produccion)}",
                styles["td"],
            )
        ],
    ]
    obs_tbl = Table(obs_rows, colWidths=[total_w])
    obs_tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(obs_tbl)
    story.append(Spacer(1, 9))

    # Sección 4: Evidencias Fotográficas incrustadas desde MinIO
    story.append(_section_banner(styles, "4. EVIDENCIAS FOTOGRÁFICAS DE CAMPO", total_w))
    evidencias = list(ot.evidencias or [])
    if not evidencias:
        empty_ev = Table(
            [[Paragraph("No se adjuntaron fotografías en esta Orden de Trabajo.", styles["td_center"])]],
            colWidths=[total_w],
        )
        empty_ev.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY), ("PADDING", (0, 0), (-1, -1), 8)]))
        story.append(empty_ev)
    else:
        chk_obs_map = {
            (item.descripcion_tarea or "").strip()[:120]: (item.observacion or "").strip()
            for item in (ot.checklist_items or [])
        }
        grouped_evs: dict[str, list[Any]] = {}
        for ev in evidencias:
            key = (ev.area_equipo_detalle or "Evidencia General").strip()
            grouped_evs.setdefault(key, []).append(ev)

        ev_rows: list[list[Any]] = [
            [
                Paragraph("Fotografías de la Actividad", styles["th"]),
                Paragraph("Actividad, Observación y Trazabilidad", styles["th"]),
            ]
        ]
        photo_col_w = total_w * 0.44 - 12
        for idx, (act_label, group_evs) in enumerate(grouped_evs.items(), start=1):
            if len(group_evs) == 1:
                rl_img = _prepare_rl_image(
                    evidencias_bytes.get(group_evs[0].id),
                    max_width=min(185.0, photo_col_w),
                    max_height=125.0,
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
                        max_width=max(60.0, cell_w - 8),
                        max_height=90.0,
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
                            ("PADDING", (0, 0), (-1, -1), 3),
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

            desc_lines = [
                f"<b>Registro #{idx} ({len(group_evs)} foto{'s' if len(group_evs) != 1 else ''})</b>",
                f"<b>Actividad / Parte:</b> {_safe_text(act_label)}",
            ]
            if act_obs:
                desc_lines.append(f"<b>Observación de la Actividad:</b> {_safe_text(act_obs)}")
            desc_lines.append(f"<b>Registrado por:</b> {_safe_text(', '.join(autores))}")
            desc_lines.append(f"<b>Última carga:</b> {ultima_fecha}")

            ev_rows.append([img_cell, Paragraph("<br/>".join(desc_lines), styles["td"])])

        ev_tbl = Table(ev_rows, colWidths=[total_w * 0.44, total_w * 0.56], repeatRows=1)
        ev_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), SLATE),
                    ("GRID", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                    ("ALIGN", (0, 1), (0, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("PADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(ev_tbl)

    story.append(Spacer(1, 10))

    # Sección 5: Firmas Digitales (Técnico, Jefe Mantenimiento, Verificador Inocuidad)
    story.append(_section_banner(styles, "5. CONFORMIDAD Y FIRMAS DIGITALES DE LIBERACIÓN", total_w))

    def _sig_cell(
        titulo_rol: str,
        user_obj: Any,
        dt_firma: datetime | None,
        sello_ok: str,
        firma_data_url: str | None = None,
    ) -> list[Any]:
        sig_img = _prepare_rl_image(_decode_data_url(firma_data_url), max_width=120.0, max_height=44.0)
        if user_obj is not None:
            cod = f" ({user_obj.codigo_tecnico})" if getattr(user_obj, "codigo_tecnico", None) else ""
            html = (
                f"<font color='#15803D'><b>[{_safe_text(sello_ok)}]</b></font><br/>"
                f"<b>{_safe_text(user_obj.nombre_completo)}{_safe_text(cod, '')}</b><br/>"
                f"{_safe_text(titulo_rol)}<br/>"
                f"<font size='7'>Fecha: {_fmt_dt(dt_firma)}</font>"
            )
        else:
            html = (
                f"<font color='#B45309'><b>[PENDIENTE DE FIRMA]</b></font><br/><br/>"
                f"—<br/>{_safe_text(titulo_rol)}"
            )
        if sig_img is not None:
            sig_img.hAlign = "CENTER"
            return [sig_img, Spacer(1, 3), Paragraph(html, styles["sig_body"])]
        return [Paragraph(html, styles["sig_body"])]

    sig_table = Table(
        [
            [
                Paragraph("REALIZADO POR", styles["sig_title"]),
                Paragraph("APROBADO POR", styles["sig_title"]),
                Paragraph("VERIFICADO POR", styles["sig_title"]),
            ],
            [
                _sig_cell(
                    "Técnico de Mantenimiento",
                    ot.realizado_por,
                    ot.fecha_fin,
                    "FIRMADO DIGITALMENTE",
                    getattr(ot, "firma_realizado_img", None),
                ),
                _sig_cell(
                    "Jefe de Mantenimiento",
                    ot.aprobado_por,
                    ot.aprobado_at,
                    "APROBADO DIGITALMENTE",
                    getattr(ot, "firma_aprobado_img", None),
                ),
                _sig_cell(
                    "Inocuidad / Calidad",
                    ot.verificado_por,
                    ot.verificado_at,
                    "LIBERADO INOCUIDAD",
                    getattr(ot, "firma_verificado_img", None),
                ),
            ],
        ],
        colWidths=[total_w / 3.0] * 3,
    )
    sig_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.7, NAVY),
                ("BACKGROUND", (0, 0), (-1, 0), ACCENT_BG),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, 0), 5),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 5),
                ("TOPPADDING", (0, 1), (-1, 1), 10),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 10),
            ]
        )
    )
    story.append(sig_table)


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
        bottomMargin=32.0,
        title=f"RM-OTC-01_{ot.codigo_ot}",
    )
    story: list[Any] = []
    _append_ot_story(story, styles, total_w, ot, evidencias_bytes)
    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, "RM-OTC-01"),
        onLaterPages=lambda c, d: _draw_page_footer(c, d, "RM-OTC-01"),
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
        bottomMargin=32.0,
        title="RM-OTC-01_Lote_OTs",
    )
    story: list[Any] = []
    for idx, (ot, ev_bytes) in enumerate(bundle):
        if idx > 0:
            story.append(PageBreak())
        _append_ot_story(story, styles, total_w, ot, ev_bytes)
    doc.build(
        story,
        onFirstPage=lambda c, d: _draw_page_footer(c, d, "RM-OTC-01"),
        onLaterPages=lambda c, d: _draw_page_footer(c, d, "RM-OTC-01"),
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
    )
    return buf.getvalue()
