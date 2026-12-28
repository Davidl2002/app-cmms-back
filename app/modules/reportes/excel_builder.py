import base64
from datetime import date, datetime, timedelta, timezone
import io
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from PIL import Image as PILImage

EC_TZ = timezone(timedelta(hours=-5))
LOGO_PATH = Path(__file__).resolve().parents[2] / "assets" / "logo_andesfoods.png"

FILL_NAVY = PatternFill("solid", fgColor="D91E1E")      # Rojo corporativo ANDESFOODS
FILL_SLATE = PatternFill("solid", fgColor="18181B")     # Carbón oscuro (zinc-900)
FILL_SUB = PatternFill("solid", fgColor="FEF2F2")       # Rojo suave (red-50)
FILL_ZEBRA = PatternFill("solid", fgColor="FAFAFA")
FILL_WHITE = PatternFill("solid", fgColor="FFFFFF")
FILL_OK = PatternFill("solid", fgColor="DCFCE7")
FILL_PEND = PatternFill("solid", fgColor="FEF3C7")

FONT_WHITE_BOLD = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
FONT_TITLE = Font(name="Calibri", size=13, bold=True, color="D91E1E")
FONT_BOLD = Font(name="Calibri", size=10, bold=True, color="18181B")
FONT_NORMAL = Font(name="Calibri", size=10, bold=False, color="18181B")

THIN_SIDE = Side(style="thin", color="D4D4D8")
NAVY_SIDE = Side(style="medium", color="D91E1E")
GRID_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
HEADER_BORDER = Border(left=NAVY_SIDE, right=NAVY_SIDE, top=NAVY_SIDE, bottom=NAVY_SIDE)

ALIGN_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
ALIGN_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)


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


def _apply_official_footer(ws: Any, footer_left: str = "REV: 05/ 08-05-2026") -> None:
    """Configura el pie de página oficial de impresión en Excel."""
    ws.oddFooter.left.text = footer_left
    ws.oddFooter.left.size = 8
    ws.oddFooter.right.text = "&P de &N"
    ws.oddFooter.right.size = 8
    ws.oddFooter.center.text = (
        "\nLa información del presente documento es propiedad exclusiva de ANDESFOODS Cía. Ltda. "
        "y está prohibida su reproducción parcial y/o total sin autorización."
    )
    ws.oddFooter.center.size = 7


def _apply_official_banner(
    ws: Any,
    total_cols: int,
    codigo_formato: str,
    titulo: str,
    subtitulo: str,
) -> None:
    last_col = get_column_letter(total_cols)
    mid_end = max(2, total_cols - 2)
    mid_end_letter = get_column_letter(mid_end)
    meta_start_letter = get_column_letter(mid_end + 1)

    ws.merge_cells("A1:B2")
    ws.merge_cells(f"C1:{mid_end_letter}2")
    ws.merge_cells(f"{meta_start_letter}1:{last_col}2")

    ws["A1"].fill = FILL_WHITE
    logo_xl = _prepare_xl_image(_load_logo_bytes(), max_w=175, max_h=44)
    if logo_xl is not None:
        ws.add_image(logo_xl, "A1")
    else:
        ws["A1"] = "ANDESFOODS\nGESTIÓN DE MANTENIMIENTO"
        ws["A1"].font = Font(name="Calibri", size=11, bold=True, color="D91E1E")
        ws["A1"].alignment = ALIGN_CENTER

    ws["C1"] = f"{titulo}\n{subtitulo}"
    ws["C1"].font = FONT_TITLE
    ws["C1"].alignment = ALIGN_CENTER

    now_ec = datetime.now(EC_TZ).strftime("%Y-%m-%d %H:%M")
    ws[f"{meta_start_letter}1"] = f"Código: {codigo_formato}  |  Versión: 01\nEmisión: {now_ec}"
    ws[f"{meta_start_letter}1"].font = FONT_BOLD
    ws[f"{meta_start_letter}1"].alignment = ALIGN_CENTER
    ws[f"{meta_start_letter}1"].fill = FILL_SUB

    ws.row_dimensions[1].height = 22
    ws.row_dimensions[2].height = 22
    for r in (1, 2):
        for c in range(1, total_cols + 1):
            ws.cell(row=r, column=c).border = HEADER_BORDER
    _apply_official_footer(ws)


def _prepare_xl_image(
    image_bytes: bytes | None,
    max_w: int = 190,
    max_h: int = 125,
) -> XLImage | None:
    if not image_bytes:
        return None
    try:
        with PILImage.open(io.BytesIO(image_bytes)) as img:
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            img.thumbnail((max_w, max_h))
            out = io.BytesIO()
            img.save(out, format="PNG")
            out.seek(0)
            return XLImage(out)
    except Exception:
        return None


# =========================================================
# 1. EXCEL PLANIFICACIÓN SEMANAL (RM-PSM-01)
# =========================================================
def build_planificacion_excel(semana: Any) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = f"RM-PSM-01_S{semana.numero_semana:02d}"

    _apply_official_banner(
        ws=ws,
        total_cols=10,
        codigo_formato="RM-PSM-01",
        titulo="PLANIFICACIÓN SEMANAL DE MANTENIMIENTO",
        subtitulo=f"Año {semana.anio} - Semana {semana.numero_semana:02d} "
        f"({_fmt_date(semana.fecha_inicio)} al {_fmt_date(semana.fecha_fin)})",
    )

    creador = semana.creado_por.nombre_completo if semana.creado_por else "—"
    ws.merge_cells("A3:E3")
    ws.merge_cells("F3:J3")
    ws["A3"] = f"Elaborado por: {creador}"
    ws["F3"] = f"Observaciones: {semana.observaciones or 'Sin observaciones'}"
    for col in range(1, 11):
        cell = ws.cell(row=3, column=col)
        cell.font = FONT_BOLD
        cell.fill = FILL_ZEBRA
        cell.border = GRID_BORDER
        cell.alignment = ALIGN_LEFT
    ws.row_dimensions[3].height = 22

    headers = [
        "Fecha Programada",
        "Código Activo",
        "Equipo / Área",
        "Cód. PM",
        "Actividad Programada",
        "Unidad / Lote",
        "Frecuencia",
        "Tiempo Est. (min)",
        "Responsables / Apoyo Externo",
        "Estado",
    ]
    ws.row_dimensions[5].height = 26
    for idx, h in enumerate(headers, start=1):
        c = ws.cell(row=5, column=idx, value=h)
        c.font = FONT_WHITE_BOLD
        c.fill = FILL_NAVY
        c.alignment = ALIGN_CENTER
        c.border = GRID_BORDER

    tareas = list(semana.tareas or [])
    row_num = 6
    for t in tareas:
        cod_act = t.activo.codigo_activo if t.activo else "MANUAL"
        nom_act = t.activo.nombre if t.activo else (t.area_equipo_texto or "—")
        cod_pm = t.plan_maestro.codigo_tarea if t.plan_maestro else "—"
        unidad = t.unidad_ref or "—"
        if t.cantidad_unidades:
            unidad = f"{unidad} ({t.cantidad_unidades} u.)"

        resps = ", ".join(
            f"{u.codigo_tecnico + ' - ' if u.codigo_tecnico else ''}{u.nombre_completo}"
            for u in (t.responsables or [])
        ) or "Sin asignar"
        if t.apoyo_externo:
            resps += f" | Apoyo: {t.apoyo_externo}"
        estado_val = getattr(t.estado, "value", str(t.estado))

        values = [
            _fmt_date(t.fecha_programada),
            cod_act,
            nom_act,
            cod_pm,
            t.actividad,
            unidad,
            t.frecuencia or "—",
            t.tiempo_estimado_min or 0,
            resps,
            estado_val,
        ]
        ws.row_dimensions[row_num].height = 28
        for col_idx, val in enumerate(values, start=1):
            c = ws.cell(row=row_num, column=col_idx, value=val)
            c.font = FONT_BOLD if col_idx in (2, 10) else FONT_NORMAL
            c.border = GRID_BORDER
            c.alignment = ALIGN_CENTER if col_idx in (1, 2, 4, 6, 7, 8, 10) else ALIGN_LEFT
            if col_idx == 10:
                c.fill = FILL_OK if estado_val == "COMPLETADA" else FILL_PEND
            elif row_num % 2 == 1:
                c.fill = FILL_ZEBRA
        row_num += 1

    widths = [15, 16, 26, 12, 42, 18, 14, 16, 28, 16]
    for idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
    ws.freeze_panes = "A6"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# =========================================================
# 2. EXCEL ORDEN DE TRABAJO CON FOTOS INCRUSTADAS (RM-OTC-01)
# =========================================================
def _populate_ot_sheet(
    ws: Any,
    ot: Any,
    evidencias_bytes: dict[int, bytes | None],
) -> None:
    """Genera la hoja Excel de OT idéntica al formato oficial RM-OTC-01 (formato.pdf)."""
    tipo_str = getattr(ot.tipo_mantenimiento, "value", str(ot.tipo_mantenimiento)).upper()

    _apply_official_banner(
        ws=ws,
        total_cols=6,
        codigo_formato="RM-OTC-01",
        titulo="REGISTRO DE ORDEN DE TRABAJO Y LIBERACIÓN DE EQUIPOS Y ÁREAS",
        subtitulo=f"Orden de Trabajo N° {ot.codigo_ot}",
    )

    def _chk(target: str) -> str:
        return "X" if tipo_str == target else " "

    def _style_range(row: int, c_start: int, c_end: int, border=GRID_BORDER, fill=None, font=None, alignment=None) -> None:
        for cc in range(c_start, c_end + 1):
            cell = ws.cell(row=row, column=cc)
            if border is not None:
                cell.border = border
            if fill is not None:
                cell.fill = fill
            if font is not None:
                cell.font = font
            if alignment is not None:
                cell.alignment = alignment

    def _section_banner(row: int, title: str) -> None:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        c = ws.cell(row=row, column=1, value=title)
        c.font = FONT_WHITE_BOLD
        c.fill = FILL_NAVY
        c.alignment = ALIGN_CENTER
        _style_range(row, 1, 6, border=GRID_BORDER, fill=FILL_NAVY)
        ws.row_dimensions[row].height = 20

    # 1. Tipo de Mantenimiento (5 bloques en 6 columnas)
    r_idx = 3
    ws.row_dimensions[r_idx].height = 22
    ws.cell(row=r_idx, column=1, value="Tipo de Mantenimiento")
    _style_range(r_idx, 1, 1, fill=FILL_SUB, font=FONT_BOLD, alignment=ALIGN_LEFT)

    ws.cell(row=r_idx, column=2, value=f"Preventivo: [{_chk('PREVENTIVO')}]")
    _style_range(r_idx, 2, 2, font=FONT_BOLD, alignment=ALIGN_CENTER)

    ws.cell(row=r_idx, column=3, value=f"Correctivo: [{_chk('CORRECTIVO')}]")
    _style_range(r_idx, 3, 3, font=FONT_BOLD, alignment=ALIGN_CENTER)

    ws.merge_cells(start_row=r_idx, start_column=4, end_row=r_idx, end_column=5)
    ws.cell(row=r_idx, column=4, value=f"Temporal: [{_chk('TEMPORAL')}]")
    _style_range(r_idx, 4, 5, font=FONT_BOLD, alignment=ALIGN_CENTER)

    ws.cell(row=r_idx, column=6, value=f"Otro: [{_chk('OTRO')}]")
    _style_range(r_idx, 6, 6, font=FONT_BOLD, alignment=ALIGN_CENTER)
    r_idx += 1

    # 2. Datos Generales (idéntico a formato.pdf)
    activo_nombre = ot.activo.nombre if ot.activo else "Intervención de Área / General"
    cod_equipo = ot.codigo_interno_equipo or (ot.activo.codigo_activo if ot.activo else "—")
    resp_nombre = ot.realizado_por.nombre_completo if ot.realizado_por else "—"
    if ot.realizado_por and getattr(ot.realizado_por, "codigo_tecnico", None):
        resp_nombre = f"{ot.realizado_por.codigo_tecnico} · {resp_nombre}"

    f_emision = ot.fecha_emision
    dia_s = f"{f_emision.day:02d}" if f_emision else "—"
    mes_s = f"{f_emision.month:02d}" if f_emision else "—"
    anio_s = f"{f_emision.year}" if f_emision else "—"

    # Fila Equipo/Maquina + FECHA DE EMISIÓN
    ws.row_dimensions[r_idx].height = 22
    ws.cell(row=r_idx, column=1, value="Equipo/Maquina")
    _style_range(r_idx, 1, 1, fill=FILL_SUB, font=FONT_BOLD, alignment=ALIGN_LEFT)
    ws.merge_cells(start_row=r_idx, start_column=2, end_row=r_idx, end_column=3)
    ws.cell(row=r_idx, column=2, value=activo_nombre)
    _style_range(r_idx, 2, 3, font=FONT_NORMAL, alignment=ALIGN_LEFT)
    ws.merge_cells(start_row=r_idx, start_column=4, end_row=r_idx, end_column=6)
    ws.cell(row=r_idx, column=4, value="FECHA DE EMISIÓN")
    _style_range(r_idx, 4, 6, fill=FILL_SUB, font=FONT_BOLD, alignment=ALIGN_CENTER)
    r_idx += 1

    # Fila Area/Zona + DÍA | MES | AÑO
    ws.row_dimensions[r_idx].height = 22
    ws.cell(row=r_idx, column=1, value="Area/Zona")
    _style_range(r_idx, 1, 1, fill=FILL_SUB, font=FONT_BOLD, alignment=ALIGN_LEFT)
    ws.merge_cells(start_row=r_idx, start_column=2, end_row=r_idx, end_column=3)
    ws.cell(row=r_idx, column=2, value=ot.area_zona or "—")
    _style_range(r_idx, 2, 3, font=FONT_NORMAL, alignment=ALIGN_LEFT)
    for offset, lbl in enumerate(["DÍA", "MES", "AÑO"], start=4):
        ws.cell(row=r_idx, column=offset, value=lbl)
        _style_range(r_idx, offset, offset, fill=FILL_SUB, font=FONT_BOLD, alignment=ALIGN_CENTER)
    r_idx += 1

    # Fila Codigo Interno + valores fecha
    ws.row_dimensions[r_idx].height = 22
    ws.cell(row=r_idx, column=1, value="Codigo Interno")
    _style_range(r_idx, 1, 1, fill=FILL_SUB, font=FONT_BOLD, alignment=ALIGN_LEFT)
    ws.merge_cells(start_row=r_idx, start_column=2, end_row=r_idx, end_column=3)
    ws.cell(row=r_idx, column=2, value=cod_equipo)
    _style_range(r_idx, 2, 3, font=FONT_NORMAL, alignment=ALIGN_LEFT)
    for offset, val in enumerate([dia_s, mes_s, anio_s], start=4):
        ws.cell(row=r_idx, column=offset, value=val)
        _style_range(r_idx, offset, offset, font=FONT_NORMAL, alignment=ALIGN_CENTER)
    r_idx += 1

    # Fila Responsable Mantenimiento
    ws.row_dimensions[r_idx].height = 22
    ws.cell(row=r_idx, column=1, value="Responsable Mantenimiento:")
    _style_range(r_idx, 1, 1, fill=FILL_SUB, font=FONT_BOLD, alignment=ALIGN_LEFT)
    ws.merge_cells(start_row=r_idx, start_column=2, end_row=r_idx, end_column=6)
    ws.cell(row=r_idx, column=2, value=resp_nombre)
    _style_range(r_idx, 2, 6, font=FONT_NORMAL, alignment=ALIGN_LEFT)
    r_idx += 1

    # 3. CONCILIACION DE PIEZAS Y PARTES (mínimo 7 filas como formato.pdf)
    _section_banner(r_idx, "CONCILIACION DE PIEZAS Y PARTES")
    r_idx += 1

    ws.row_dimensions[r_idx].height = 22
    ws.cell(row=r_idx, column=1, value="Item")
    ws.cell(row=r_idx, column=2, value="Ingreso")
    ws.cell(row=r_idx, column=3, value="Egreso")
    ws.merge_cells(start_row=r_idx, start_column=4, end_row=r_idx, end_column=6)
    ws.cell(row=r_idx, column=4, value="Justificacion")
    _style_range(r_idx, 1, 6, fill=FILL_SLATE, font=FONT_WHITE_BOLD, alignment=ALIGN_CENTER)
    r_idx += 1

    piezas_list = list(getattr(ot, "conciliacion_piezas", None) or [])
    total_piezas_rows = max(7, len(piezas_list))
    for i in range(total_piezas_rows):
        p = piezas_list[i] if i < len(piezas_list) else {}
        ws.row_dimensions[r_idx].height = 20
        ws.cell(row=r_idx, column=1, value=i + 1)
        _style_range(r_idx, 1, 1, font=FONT_NORMAL, alignment=ALIGN_CENTER)
        ws.cell(row=r_idx, column=2, value=str(p.get("ingreso") or ""))
        _style_range(r_idx, 2, 2, font=FONT_NORMAL, alignment=ALIGN_LEFT)
        ws.cell(row=r_idx, column=3, value=str(p.get("egreso") or ""))
        _style_range(r_idx, 3, 3, font=FONT_NORMAL, alignment=ALIGN_LEFT)
        ws.merge_cells(start_row=r_idx, start_column=4, end_row=r_idx, end_column=6)
        ws.cell(row=r_idx, column=4, value=str(p.get("justificacion") or ""))
        _style_range(r_idx, 4, 6, font=FONT_NORMAL, alignment=ALIGN_LEFT)
        r_idx += 1

    # 4. ACTIVIDADES (Observación | Área | Fotografia)
    _section_banner(r_idx, "ACTIVIDADES")
    r_idx += 1

    ws.row_dimensions[r_idx].height = 22
    ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=3)
    ws.cell(row=r_idx, column=1, value="Observación")
    ws.cell(row=r_idx, column=4, value="Área")
    ws.merge_cells(start_row=r_idx, start_column=5, end_row=r_idx, end_column=6)
    ws.cell(row=r_idx, column=5, value="Fotografia")
    _style_range(r_idx, 1, 6, fill=FILL_SLATE, font=FONT_WHITE_BOLD, alignment=ALIGN_CENTER)
    r_idx += 1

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

    area_lbl = ot.area_zona or (ot.activo.ubicacion.nombre if ot.activo and ot.activo.ubicacion else activo_nombre)

    if not grouped_evs and not items:
        ws.row_dimensions[r_idx].height = 24
        ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=3)
        ws.cell(row=r_idx, column=1, value="Sin actividades registradas.")
        ws.cell(row=r_idx, column=4, value="—")
        ws.merge_cells(start_row=r_idx, start_column=5, end_row=r_idx, end_column=6)
        ws.cell(row=r_idx, column=5, value="—")
        _style_range(r_idx, 1, 6, font=FONT_NORMAL, alignment=ALIGN_CENTER)
        r_idx += 1
    else:
        rendered_keys: set[str] = set()
        for act_label, group_evs in grouped_evs.items():
            rendered_keys.add(act_label)
            act_obs = chk_obs_map.get(act_label, "")
            autores = []
            for ev in group_evs:
                autor = ev.subido_por.nombre_completo if ev.subido_por else f"Usuario #{ev.subido_por_id}"
                if autor not in autores:
                    autores.append(autor)
            ultima_fecha = _fmt_dt(group_evs[-1].created_at)

            obs_lines = [act_label]
            if act_obs:
                obs_lines.append(act_obs)
            obs_lines.append(f"Por: {', '.join(autores)} · {ultima_fecha}")

            ws.row_dimensions[r_idx].height = 105
            ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=3)
            ws.cell(row=r_idx, column=1, value="\n".join(obs_lines))
            _style_range(r_idx, 1, 3, font=FONT_NORMAL, alignment=ALIGN_LEFT)

            ws.cell(row=r_idx, column=4, value=area_lbl)
            _style_range(r_idx, 4, 4, font=FONT_NORMAL, alignment=ALIGN_CENTER)

            ws.merge_cells(start_row=r_idx, start_column=5, end_row=r_idx, end_column=6)
            _style_range(r_idx, 5, 6, font=FONT_NORMAL, alignment=ALIGN_CENTER)

            imgs_added = 0
            for photo_idx, ev in enumerate(group_evs[:2]):
                col_let = get_column_letter(5 + photo_idx)
                xl_img = _prepare_xl_image(evidencias_bytes.get(ev.id), max_w=125, max_h=95)
                if xl_img is not None:
                    ws.add_image(xl_img, f"{col_let}{r_idx}")
                    imgs_added += 1
            if imgs_added == 0:
                ws.cell(row=r_idx, column=5, value="[Imagen no disponible]")
            r_idx += 1

        for item in items:
            lbl = (item.descripcion_tarea or "").strip()[:120]
            if lbl in rendered_keys:
                continue
            obs_lines = [item.descripcion_tarea or ""]
            if item.observacion:
                obs_lines.append(item.observacion)
            ws.row_dimensions[r_idx].height = 36
            ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=3)
            ws.cell(row=r_idx, column=1, value="\n".join(obs_lines))
            _style_range(r_idx, 1, 3, font=FONT_NORMAL, alignment=ALIGN_LEFT)
            ws.cell(row=r_idx, column=4, value=area_lbl)
            _style_range(r_idx, 4, 4, font=FONT_NORMAL, alignment=ALIGN_CENTER)
            ws.merge_cells(start_row=r_idx, start_column=5, end_row=r_idx, end_column=6)
            ws.cell(row=r_idx, column=5, value="—")
            _style_range(r_idx, 5, 6, font=FONT_NORMAL, alignment=ALIGN_CENTER)
            r_idx += 1

    # 5. REPORTE DEL TRABAJO y OBSERVACIONES DE MANTENIMIENTO
    rep_blocks = [
        ("REPORTE DEL TRABAJO", ot.reporte_trabajo or "—"),
        ("OBSERVACIONES DE MANTENIMIENTO", ot.observaciones_mtto or "—"),
    ]
    if ot.observaciones_produccion:
        rep_blocks.append(("OBSERVACIONES DE CALIDAD / INOCUIDAD", ot.observaciones_produccion))

    for title_b, body_b in rep_blocks:
        ws.row_dimensions[r_idx].height = 36
        ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=6)
        ws.cell(row=r_idx, column=1, value=f"{title_b}\n{body_b}")
        _style_range(r_idx, 1, 6, font=FONT_NORMAL, alignment=ALIGN_LEFT)
        r_idx += 1

    # 6 y 7. Checklists de Seguridad y Limpieza/Sanitización (idénticos a formato.pdf)
    def _write_checklist_box(title: str, criteria: list[str]) -> None:
        nonlocal r_idx
        r_idx += 1
        ws.row_dimensions[r_idx].height = 20
        ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=6)
        ws.cell(row=r_idx, column=1, value=title)
        _style_range(r_idx, 1, 6, fill=FILL_SUB, font=FONT_BOLD, alignment=ALIGN_LEFT)
        r_idx += 1

        for crit in criteria:
            ws.row_dimensions[r_idx].height = 19
            ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=2)
            ws.cell(row=r_idx, column=1, value=crit)
            _style_range(r_idx, 1, 2, font=FONT_NORMAL, alignment=ALIGN_LEFT)

            ws.cell(row=r_idx, column=3, value="SI  [   ]")
            _style_range(r_idx, 3, 3, font=FONT_NORMAL, alignment=ALIGN_CENTER)

            ws.cell(row=r_idx, column=4, value="NO  [   ]")
            _style_range(r_idx, 4, 4, font=FONT_NORMAL, alignment=ALIGN_CENTER)

            ws.merge_cells(start_row=r_idx, start_column=5, end_row=r_idx, end_column=6)
            ws.cell(row=r_idx, column=5, value="OBS: ________________________")
            _style_range(r_idx, 5, 6, font=FONT_NORMAL, alignment=ALIGN_LEFT)
            r_idx += 1

    _write_checklist_box(
        "INSTRUCCIONES DE SEGURIDAD",
        [
            "MAQUINA DESENERGIZADA",
            "MATERIAL O PRODUCTO CERCANO DEBE SER AISLADO",
            "TODOS LOS EPP Y AST, PARA EL TRABAJO SOLICITADO",
            "AREA CERCADA CON CONOS Y CINTAS DE PELIGRO",
        ],
    )

    _write_checklist_box(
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

    # 8. LIBERA LIMPIEZA PRODUCCIÓN / VERIFICA LIMPIEZA CALIDAD
    r_idx += 1
    verif_nombre = ot.verificado_por.nombre_completo if ot.verificado_por else "________________________"
    verif_fecha = _fmt_dt(ot.verificado_at) if ot.verificado_at else "________________"
    aprob_nombre = ot.aprobado_por.nombre_completo if ot.aprobado_por else "________________________"
    aprob_fecha = _fmt_dt(ot.aprobado_at) if ot.aprobado_at else "________________"

    for lbl_izq, val_izq, lbl_der, val_der in [
        ("LIBERA LIMPIEZA PRODUCCIÓN", aprob_nombre, "FECHA LIBERACIÓN", aprob_fecha),
        ("VERIFICA LIMPIEZA CALIDAD", verif_nombre, "FECHA VERIFICACIÓN:", verif_fecha),
    ]:
        ws.row_dimensions[r_idx].height = 20
        ws.cell(row=r_idx, column=1, value=lbl_izq)
        _style_range(r_idx, 1, 1, fill=FILL_SUB, font=FONT_BOLD, alignment=ALIGN_LEFT)
        ws.merge_cells(start_row=r_idx, start_column=2, end_row=r_idx, end_column=3)
        ws.cell(row=r_idx, column=2, value=val_izq)
        _style_range(r_idx, 2, 3, font=FONT_NORMAL, alignment=ALIGN_LEFT)
        ws.cell(row=r_idx, column=4, value=lbl_der)
        _style_range(r_idx, 4, 4, fill=FILL_SUB, font=FONT_BOLD, alignment=ALIGN_LEFT)
        ws.merge_cells(start_row=r_idx, start_column=5, end_row=r_idx, end_column=6)
        ws.cell(row=r_idx, column=5, value=val_der)
        _style_range(r_idx, 5, 6, font=FONT_NORMAL, alignment=ALIGN_CENTER)
        r_idx += 1

    # 9. Firmas Digitales (REALIZA | APROBACIÓN | VERIFICACIÓN)
    r_idx += 1
    sig_blocks = [
        (1, 2, "A", "REALIZA", "Analista de mantenimiento", ot.realizado_por, ot.fecha_fin, getattr(ot, "firma_realizado_img", None)),
        (3, 4, "C", "APROBACIÓN", "Responsable de área", ot.aprobado_por, ot.aprobado_at, getattr(ot, "firma_aprobado_img", None)),
        (5, 6, "E", "VERIFICACIÓN", "Aseguramiento de la calidad e inocuidad", ot.verificado_por, ot.verificado_at, getattr(ot, "firma_verificado_img", None)),
    ]
    ws.row_dimensions[r_idx].height = 52
    ws.row_dimensions[r_idx + 1].height = 38
    for c_start, c_end, col_let, titulo_rol, subtitulo_cargo, user_obj, dt_val, sig_data in sig_blocks:
        ws.merge_cells(start_row=r_idx, start_column=c_start, end_row=r_idx, end_column=c_end)
        _style_range(r_idx, c_start, c_end, fill=FILL_WHITE, alignment=ALIGN_CENTER)
        sig_xl = _prepare_xl_image(_decode_data_url(sig_data), max_w=135, max_h=44)
        if sig_xl is not None:
            ws.add_image(sig_xl, f"{col_let}{r_idx}")

        ws.merge_cells(start_row=r_idx + 1, start_column=c_start, end_row=r_idx + 1, end_column=c_end)
        nombre_line = (
            f"{user_obj.nombre_completo} (Fecha: {_fmt_dt(dt_val)})\n"
            if user_obj is not None
            else ""
        )
        ws.cell(
            row=r_idx + 1,
            column=c_start,
            value=f"{nombre_line}{titulo_rol}\n{subtitulo_cargo}",
        )
        _style_range(
            r_idx + 1,
            c_start,
            c_end,
            fill=FILL_OK if user_obj is not None else FILL_WHITE,
            font=FONT_BOLD if user_obj is not None else FONT_NORMAL,
            alignment=ALIGN_CENTER,
        )
    r_idx += 2

    # Espacio entre firmas y cuadro de control de cambios
    ws.row_dimensions[r_idx].height = 18
    r_idx += 1

    # 10. CONTROL DE CAMBIOS DE LA OT
    _section_banner(r_idx, "CONTROL DE CAMBIOS")
    r_idx += 1

    ws.row_dimensions[r_idx].height = 20
    ws.cell(row=r_idx, column=1, value="Fecha / Hora")
    ws.cell(row=r_idx, column=2, value="Usuario")
    ws.cell(row=r_idx, column=3, value="Acción")
    ws.merge_cells(start_row=r_idx, start_column=4, end_row=r_idx, end_column=6)
    ws.cell(row=r_idx, column=4, value="Detalle del Cambio")
    _style_range(r_idx, 1, 6, fill=FILL_SLATE, font=FONT_WHITE_BOLD, alignment=ALIGN_CENTER)
    r_idx += 1

    historial = list(getattr(ot, "historial", None) or [])
    if not historial:
        ws.row_dimensions[r_idx].height = 20
        ws.cell(row=r_idx, column=1, value="—")
        _style_range(r_idx, 1, 1, font=FONT_NORMAL, alignment=ALIGN_CENTER)
        ws.cell(row=r_idx, column=2, value="—")
        _style_range(r_idx, 2, 2, font=FONT_NORMAL, alignment=ALIGN_CENTER)
        ws.cell(row=r_idx, column=3, value="—")
        _style_range(r_idx, 3, 3, font=FONT_NORMAL, alignment=ALIGN_CENTER)
        ws.merge_cells(start_row=r_idx, start_column=4, end_row=r_idx, end_column=6)
        ws.cell(row=r_idx, column=4, value="Sin modificaciones registradas.")
        _style_range(r_idx, 4, 6, font=FONT_NORMAL, alignment=ALIGN_LEFT)
        r_idx += 1
    else:
        for h in historial:
            u_name = h.usuario.nombre_completo if getattr(h, "usuario", None) else "Sistema"
            accion_txt = str(getattr(h, "accion", "") or "").replace("_", " ").strip()
            ws.row_dimensions[r_idx].height = 22
            ws.cell(row=r_idx, column=1, value=_fmt_dt(getattr(h, "created_at", None)))
            _style_range(r_idx, 1, 1, font=FONT_NORMAL, alignment=ALIGN_CENTER)
            ws.cell(row=r_idx, column=2, value=u_name)
            _style_range(r_idx, 2, 2, font=FONT_NORMAL, alignment=ALIGN_LEFT)
            ws.cell(row=r_idx, column=3, value=accion_txt)
            _style_range(r_idx, 3, 3, font=FONT_BOLD, alignment=ALIGN_CENTER)
            ws.merge_cells(start_row=r_idx, start_column=4, end_row=r_idx, end_column=6)
            ws.cell(row=r_idx, column=4, value=str(getattr(h, "detalle", "") or ""))
            _style_range(r_idx, 4, 6, font=FONT_NORMAL, alignment=ALIGN_LEFT)
            r_idx += 1

    codigo = str(getattr(ot, "codigo_ot", "") or "")
    last_part = codigo.split("-")[-1] if "-" in codigo else codigo
    try:
        rev_num = f"{int(last_part):02d}"
    except ValueError:
        rev_num = f"{int(getattr(ot, 'id', 1) or 1):02d}"
    fecha_ot = ot.fecha_emision.strftime("%d-%m-%Y") if getattr(ot, "fecha_emision", None) else "—"
    footer_left = f"REV {rev_num}/ {fecha_ot}"
    _apply_official_footer(ws, footer_left=footer_left)

    # Pie de página visible al final de la hoja (además de oddFooter)
    r_idx += 1
    ws.row_dimensions[r_idx].height = 18
    ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=3)
    ws.cell(row=r_idx, column=1, value=footer_left)
    ws.cell(row=r_idx, column=1).font = Font(name="Calibri", size=8, bold=True, color="18181B")
    ws.cell(row=r_idx, column=1).alignment = ALIGN_LEFT
    ws.merge_cells(start_row=r_idx, start_column=4, end_row=r_idx, end_column=6)
    ws.cell(row=r_idx, column=4, value="1 de 1")
    ws.cell(row=r_idx, column=4).font = Font(name="Calibri", size=8, bold=True, color="18181B")
    ws.cell(row=r_idx, column=4).alignment = Alignment(horizontal="right", vertical="center")
    r_idx += 1
    ws.row_dimensions[r_idx].height = 22
    ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=6)
    ws.cell(
        row=r_idx,
        column=1,
        value=(
            "La información del presente documento es propiedad exclusiva de ANDESFOODS Cía. Ltda. "
            "y está prohibida su reproducción parcial y/o total sin autorización."
        ),
    )
    ws.cell(row=r_idx, column=1).font = Font(name="Calibri", size=8, italic=True, color="52525B")
    ws.cell(row=r_idx, column=1).alignment = ALIGN_CENTER

    widths = [24, 22, 22, 16, 18, 18]
    for idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w

    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def build_ot_excel(ot: Any, evidencias_bytes: dict[int, bytes | None]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = ot.codigo_ot[:31]
    _populate_ot_sheet(ws, ot, evidencias_bytes)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def build_ot_lote_excel(bundle: list[tuple[Any, dict[int, bytes | None]]]) -> bytes:
    wb = Workbook()
    for idx, (ot, ev_bytes) in enumerate(bundle):
        ws = wb.active if idx == 0 else wb.create_sheet()
        ws.title = ot.codigo_ot[:31]
        _populate_ot_sheet(ws, ot, ev_bytes)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# =========================================================
# 3. EXCEL BITÁCORA DE MANTENIMIENTO (RM-BTM-01)
# =========================================================
def build_bitacora_excel(
    registros: list[Any],
    filtros_descripcion: str,
    evidencias_bytes: dict[int, bytes | None],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "RM-BTM-01_Bitacora"

    _apply_official_banner(
        ws=ws,
        total_cols=11,
        codigo_formato="RM-BTM-01",
        titulo="BITÁCORA DE MANTENIMIENTO Y HALLAZGOS NO PLANIFICADOS",
        subtitulo=f"Filtros: {filtros_descripcion}  |  Total: {len(registros)} registros",
    )

    headers = [
        "ID",
        "Fecha Inicio",
        "Fecha Fin",
        "Año-Sem",
        "Equipo / Área",
        "Hallazgo Detectado",
        "Actividad Realizada",
        "Tipo / Prioridad",
        "Tiempo (min)",
        "Responsables",
        "OT / Estado",
    ]
    ws.row_dimensions[4].height = 26
    for idx, h in enumerate(headers, start=1):
        c = ws.cell(row=4, column=idx, value=h)
        c.font = FONT_WHITE_BOLD
        c.fill = FILL_NAVY
        c.alignment = ALIGN_CENTER
        c.border = GRID_BORDER

    row_num = 5
    ev_items: list[tuple[Any, Any]] = []
    for r in registros:
        for ev in (r.evidencias or []):
            if ev.id in evidencias_bytes:
                ev_items.append((r, ev))

        eq = (
            f"{r.activo.codigo_activo} - {r.activo.nombre}"
            if r.activo
            else (r.equipo_texto or "—")
        )
        if r.unidad_ref:
            eq += f" ({r.unidad_ref})"
        tipo = getattr(r.tipo_mantenimiento, "value", str(r.tipo_mantenimiento))
        prio = getattr(r.prioridad, "value", str(r.prioridad))
        est = getattr(r.estado, "value", str(r.estado))
        ot_code = r.orden_trabajo.codigo_ot if r.orden_trabajo else "Sin OT"
        resps = ", ".join(u.nombre_completo for u in (r.responsables or [])) or "—"

        vals = [
            r.id,
            _fmt_date(r.fecha_inicio),
            _fmt_date(r.fecha_fin),
            f"{r.anio}-S{r.numero_semana:02d}",
            eq,
            r.descripcion_hallazgo or "—",
            r.actividad_realizada,
            f"{tipo} / {prio}",
            r.tiempo_empleado_min if r.tiempo_empleado_min is not None else "—",
            resps,
            f"{ot_code} ({est})",
        ]
        ws.row_dimensions[row_num].height = 30
        for col_idx, val in enumerate(vals, start=1):
            c = ws.cell(row=row_num, column=col_idx, value=val)
            c.font = FONT_BOLD if col_idx in (1, 11) else FONT_NORMAL
            c.border = GRID_BORDER
            c.alignment = ALIGN_CENTER if col_idx in (1, 2, 3, 4, 8, 9, 11) else ALIGN_LEFT
            if row_num % 2 == 0:
                c.fill = FILL_ZEBRA
        row_num += 1

    widths = [8, 14, 14, 12, 28, 32, 36, 20, 14, 26, 22]
    for idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
    ws.freeze_panes = "A5"

    # Pestaña secundaria con fotografías incrustadas si existen
    if ev_items:
        ws_ev = wb.create_sheet("Evidencias_Fotos")
        ws_ev.column_dimensions["A"].width = 28
        ws_ev.column_dimensions["B"].width = 24
        ws_ev.column_dimensions["C"].width = 45
        for c_idx, h in enumerate(["Fotografía", "Bitácora / Equipo", "Observación y Autor"], start=1):
            hc = ws_ev.cell(row=1, column=c_idx, value=h)
            hc.font = FONT_WHITE_BOLD
            hc.fill = FILL_NAVY
            hc.alignment = ALIGN_CENTER
            hc.border = GRID_BORDER
        ws_ev.row_dimensions[1].height = 24

        er = 2
        for reg, ev in ev_items:
            ws_ev.row_dimensions[er].height = 105
            eq_name = reg.activo.nombre if reg.activo else (reg.equipo_texto or "—")
            autor = ev.subido_por.nombre_completo if ev.subido_por else f"Usuario #{ev.subido_por_id}"
            ws_ev.cell(
                row=er,
                column=2,
                value=f"Bitácora #{reg.id}\n{eq_name}\n{_fmt_date(reg.fecha_inicio)}",
            ).alignment = ALIGN_LEFT
            ws_ev.cell(
                row=er,
                column=3,
                value=f"Observación: {ev.observacion or '—'}\nSubido por: {autor}\nFecha: {_fmt_dt(ev.created_at)}",
            ).alignment = ALIGN_LEFT
            for col in (1, 2, 3):
                ws_ev.cell(row=er, column=col).border = GRID_BORDER

            xl_img = _prepare_xl_image(evidencias_bytes.get(ev.id), max_w=175, max_h=120)
            if xl_img is not None:
                ws_ev.add_image(xl_img, f"A{er}")
            er += 1

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# =========================================================
# 4. EXCEL REPORTE POR TÉCNICOS (HORAS Y TAREAS)
# =========================================================
def build_tecnicos_excel(data: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Tecnicos_Horas_Tareas"

    f_desde = data.get("fecha_desde") or "Inicio"
    f_hasta = data.get("fecha_hasta") or "Hoy"
    _apply_official_banner(
        ws=ws,
        total_cols=8,
        codigo_formato="KPI-TEC-01",
        titulo="REPORTE DE PRODUCTIVIDAD POR TÉCNICO (HORAS Y TAREAS)",
        subtitulo=f"Período: {f_desde} al {f_hasta}",
    )

    headers = [
        "Código",
        "Nombre Completo",
        "Rol",
        "Planificación (Comp/Tot)",
        "Bitácora (Comp/Tot)",
        "OTs (Cerr/Tot)",
        "Total Horas",
        "Cumplimiento (%)",
    ]
    ws.row_dimensions[4].height = 24
    for c_idx, h in enumerate(headers, start=1):
        c = ws.cell(row=4, column=c_idx, value=h)
        c.font = FONT_WHITE_BOLD
        c.fill = FILL_NAVY
        c.alignment = ALIGN_CENTER
        c.border = GRID_BORDER

    r_idx = 5
    for r in data.get("items") or []:
        ws.row_dimensions[r_idx].height = 22
        vals = [
            r.get("codigo_tecnico") or "—",
            r["nombre_completo"],
            r["rol"],
            f"{r['plan_completadas']} / {r['plan_total']}",
            f"{r['bitacora_completadas']} / {r['bitacora_total']}",
            f"{r['ots_cerradas']} / {r['ots_total']}",
            r["total_horas"],
            r["cumplimiento_pct"],
        ]
        for c_idx, v in enumerate(vals, start=1):
            c = ws.cell(row=r_idx, column=c_idx, value=v)
            c.font = FONT_BOLD if c_idx in (2, 7, 8) else FONT_NORMAL
            c.alignment = ALIGN_LEFT if c_idx == 2 else ALIGN_CENTER
            c.border = GRID_BORDER
            if r_idx % 2 == 0:
                c.fill = FILL_ZEBRA
        r_idx += 1

    for idx, w in enumerate([12, 30, 12, 22, 20, 16, 14, 16], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
