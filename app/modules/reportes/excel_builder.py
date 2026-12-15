from datetime import date, datetime, timedelta, timezone
import io
from typing import Any

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from PIL import Image as PILImage

EC_TZ = timezone(timedelta(hours=-5))

FILL_NAVY = PatternFill("solid", fgColor="0F2942")
FILL_SLATE = PatternFill("solid", fgColor="334155")
FILL_SUB = PatternFill("solid", fgColor="E0F2FE")
FILL_ZEBRA = PatternFill("solid", fgColor="F8FAFC")
FILL_OK = PatternFill("solid", fgColor="DCFCE7")
FILL_PEND = PatternFill("solid", fgColor="FEF3C7")

FONT_WHITE_BOLD = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
FONT_TITLE = Font(name="Calibri", size=13, bold=True, color="0F2942")
FONT_BOLD = Font(name="Calibri", size=10, bold=True, color="0F172A")
FONT_NORMAL = Font(name="Calibri", size=10, bold=False, color="0F172A")

THIN_SIDE = Side(style="thin", color="CBD5E1")
NAVY_SIDE = Side(style="medium", color="0F2942")
GRID_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
HEADER_BORDER = Border(left=NAVY_SIDE, right=NAVY_SIDE, top=NAVY_SIDE, bottom=NAVY_SIDE)

ALIGN_CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
ALIGN_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)


def _fmt_dt(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    if dt.tzinfo is not None:
        dt = dt.astimezone(EC_TZ)
    return dt.strftime("%Y-%m-%d %H:%M")


def _fmt_date(d: date | None) -> str:
    return d.strftime("%Y-%m-%d") if d is not None else "—"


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

    ws.merge_cells(f"A1:B2")
    ws.merge_cells(f"C1:{mid_end_letter}2")
    ws.merge_cells(f"{meta_start_letter}1:{last_col}2")

    ws["A1"] = "ANDESFOODS\nGESTIÓN DE MANTENIMIENTO"
    ws["A1"].font = Font(name="Calibri", size=11, bold=True, color="0F2942")
    ws["A1"].alignment = ALIGN_CENTER
    ws["A1"].fill = FILL_SUB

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
def build_ot_excel(ot: Any, evidencias_bytes: dict[int, bytes | None]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = ot.codigo_ot[:31]

    estado_val = getattr(ot.estado, "value", str(ot.estado))
    tipo_val = getattr(ot.tipo_mantenimiento, "value", str(ot.tipo_mantenimiento))

    _apply_official_banner(
        ws=ws,
        total_cols=6,
        codigo_formato="RM-OTC-01",
        titulo="REGISTRO DE ORDEN DE TRABAJO DE MANTENIMIENTO",
        subtitulo=f"Orden N° {ot.codigo_ot}  |  Estado: {estado_val}",
    )

    activo_nombre = ot.activo.nombre if ot.activo else "Intervención General"
    cod_equipo = ot.codigo_interno_equipo or (ot.activo.codigo_activo if ot.activo else "—")
    unidad_txt = ot.unidad_ref or "—"
    if ot.cantidad_unidades:
        unidad_txt = f"{unidad_txt} ({ot.cantidad_unidades} u.)"

    meta_pairs = [
        ("Equipo / Activo:", activo_nombre, "Código Equipo:", cod_equipo, "Tipo Mtto:", tipo_val),
        ("Área / Zona:", ot.area_zona or "—", "Unidad / Lote:", unidad_txt, "Emisión:", _fmt_date(ot.fecha_emision)),
        (
            "Inicio Real:",
            _fmt_dt(ot.fecha_inicio),
            "Fin Real:",
            _fmt_dt(ot.fecha_fin),
            "Tiempo Real (min):",
            ot.tiempo_real_min if ot.tiempo_real_min is not None else "—",
        ),
    ]
    r_idx = 4
    for row_tuple in meta_pairs:
        ws.row_dimensions[r_idx].height = 22
        for c_idx, val in enumerate(row_tuple, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.border = GRID_BORDER
            if c_idx % 2 == 1:
                cell.font = FONT_BOLD
                cell.fill = FILL_ZEBRA
                cell.alignment = ALIGN_LEFT
            else:
                cell.font = FONT_NORMAL
                cell.alignment = ALIGN_LEFT
        r_idx += 1

    # Checklist
    r_idx += 1
    ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=6)
    sec_chk = ws.cell(row=r_idx, column=1, value="CHECKLIST DE ACTIVIDADES EJECUTADAS")
    sec_chk.font = FONT_WHITE_BOLD
    sec_chk.fill = FILL_NAVY
    sec_chk.alignment = ALIGN_LEFT
    ws.row_dimensions[r_idx].height = 22
    r_idx += 1

    chk_headers = ["#", "Código PM", "Descripción de Actividad", "Cumple", "Observación", "Auditado Por / Fecha"]
    ws.row_dimensions[r_idx].height = 24
    for c_idx, h in enumerate(chk_headers, start=1):
        cell = ws.cell(row=r_idx, column=c_idx, value=h)
        cell.font = FONT_WHITE_BOLD
        cell.fill = FILL_SLATE
        cell.alignment = ALIGN_CENTER
        cell.border = GRID_BORDER
    r_idx += 1

    for idx, item in enumerate(ot.checklist_items or [], start=1):
        ws.row_dimensions[r_idx].height = 25
        cod_pm = item.plan_maestro.codigo_tarea if item.plan_maestro else "MANUAL"
        audit = (
            f"{item.completada_por.nombre_completo} ({_fmt_dt(item.completada_at)})"
            if item.completada_por
            else "—"
        )
        vals = [
            idx,
            cod_pm,
            item.descripcion_tarea,
            "SÍ" if item.completada else "PENDIENTE",
            item.observacion or "—",
            audit,
        ]
        for c_idx, val in enumerate(vals, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.border = GRID_BORDER
            cell.font = FONT_BOLD if c_idx == 4 else FONT_NORMAL
            cell.alignment = ALIGN_CENTER if c_idx in (1, 2, 4) else ALIGN_LEFT
            if c_idx == 4:
                cell.fill = FILL_OK if item.completada else FILL_PEND
        r_idx += 1

    # Reporte y Observaciones
    r_idx += 1
    for label, content in [
        ("Reporte Técnico de Trabajo:", ot.reporte_trabajo or "—"),
        ("Observaciones Mantenimiento:", ot.observaciones_mtto or "—"),
        ("Observaciones Producción / Inocuidad:", ot.observaciones_produccion or "—"),
    ]:
        ws.row_dimensions[r_idx].height = 30
        ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=2)
        ws.merge_cells(start_row=r_idx, start_column=3, end_row=r_idx, end_column=6)
        lbl_c = ws.cell(row=r_idx, column=1, value=label)
        lbl_c.font = FONT_BOLD
        lbl_c.fill = FILL_ZEBRA
        lbl_c.alignment = ALIGN_LEFT
        val_c = ws.cell(row=r_idx, column=3, value=content)
        val_c.font = FONT_NORMAL
        val_c.alignment = ALIGN_LEFT
        for col in range(1, 7):
            ws.cell(row=r_idx, column=col).border = GRID_BORDER
        r_idx += 1

    # Evidencias Fotográficas incrustadas desde MinIO
    if ot.evidencias:
        r_idx += 1
        ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=6)
        sec_ev = ws.cell(row=r_idx, column=1, value="EVIDENCIAS FOTOGRÁFICAS INCRUSTADAS")
        sec_ev.font = FONT_WHITE_BOLD
        sec_ev.fill = FILL_NAVY
        ws.row_dimensions[r_idx].height = 22
        r_idx += 1

        for idx, ev in enumerate(ot.evidencias, start=1):
            ws.row_dimensions[r_idx].height = 105
            ws.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=2)
            ws.merge_cells(start_row=r_idx, start_column=3, end_row=r_idx, end_column=6)
            autor = ev.subido_por.nombre_completo if ev.subido_por else f"Usuario #{ev.subido_por_id}"
            detail = (
                f"Evidencia #{idx}\n"
                f"Área / Detalle: {ev.area_equipo_detalle or '—'}\n"
                f"Observación: {ev.observacion}\n"
                f"Subido por: {autor} ({_fmt_dt(ev.created_at)})"
            )
            c_txt = ws.cell(row=r_idx, column=3, value=detail)
            c_txt.font = FONT_NORMAL
            c_txt.alignment = ALIGN_LEFT
            for col in range(1, 7):
                ws.cell(row=r_idx, column=col).border = GRID_BORDER

            xl_img = _prepare_xl_image(evidencias_bytes.get(ev.id), max_w=175, max_h=120)
            if xl_img is not None:
                ws.add_image(xl_img, f"A{r_idx}")
            else:
                ws.cell(row=r_idx, column=1, value="[Imagen no disponible]").alignment = ALIGN_CENTER
            r_idx += 1

    # Firmas Digitales
    r_idx += 1
    ws.row_dimensions[r_idx].height = 22
    sig_blocks = [
        (1, 2, "REALIZADO POR (Técnico)", ot.realizado_por, ot.fecha_fin),
        (3, 4, "APROBADO POR (Jefe Mtto)", ot.aprobado_por, ot.aprobado_at),
        (5, 6, "VERIFICADO POR (Inocuidad)", ot.verificado_por, ot.verificado_at),
    ]
    for c_start, c_end, title, user_obj, dt_val in sig_blocks:
        ws.merge_cells(start_row=r_idx, start_column=c_start, end_row=r_idx, end_column=c_end)
        h_cell = ws.cell(row=r_idx, column=c_start, value=title)
        h_cell.font = FONT_BOLD
        h_cell.fill = FILL_SUB
        h_cell.alignment = ALIGN_CENTER

        ws.merge_cells(start_row=r_idx + 1, start_column=c_start, end_row=r_idx + 1, end_column=c_end)
        body_txt = (
            f"FIRMADO: {user_obj.nombre_completo}\nFecha: {_fmt_dt(dt_val)}"
            if user_obj
            else "PENDIENTE DE FIRMA"
        )
        b_cell = ws.cell(row=r_idx + 1, column=c_start, value=body_txt)
        b_cell.font = FONT_BOLD if user_obj else FONT_NORMAL
        b_cell.fill = FILL_OK if user_obj else FILL_PEND
        b_cell.alignment = ALIGN_CENTER

    ws.row_dimensions[r_idx + 1].height = 38
    for rr in (r_idx, r_idx + 1):
        for cc in range(1, 7):
            ws.cell(row=rr, column=cc).border = GRID_BORDER

    widths = [18, 22, 34, 16, 26, 26]
    for idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w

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
