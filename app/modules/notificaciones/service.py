from typing import Any

from fastapi import HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.ws_manager import ws_manager
from app.modules.auth.models import RolUsuario, Usuario
from app.modules.notificaciones.models import Notificacion

EVENT_TITLES: dict[str, str] = {
    "planificacion.tarea_asignada": "Nueva tarea asignada",
    "planificacion.tarea_actualizada": "Tarea planificada actualizada",
    "planificacion.tarea_desasignada": "Tarea reasignada",
    "planificacion.tarea_estado_actualizado": "Avance de tarea actualizado",
    "planificacion.tarea_pausada": "Tarea en pausa",
    "planificacion.tarea_reanudada": "Tarea reanudada",
    "ot.asignada": "Nueva Orden de Trabajo asignada",
    "ot.pendiente_aprobacion": "OT pendiente de aprobación",
    "ot.lista_verificacion": "OT lista para verificación de inocuidad",
    "ot.cerrada": "Orden de Trabajo cerrada",
    "ot.observada": "OT devuelta con observaciones",
    "bitacora.registrada": "Nuevo hallazgo en Bitácora",
    "bitacora.escalada_ot": "Bitácora escalada a OT formal",
}


def _build_message_and_route(event: str, data: dict[str, Any], rol: str) -> tuple[str, str | None, str]:
    titulo = EVENT_TITLES.get(event, "Notificación del sistema")

    mensaje: str | None = None
    if data.get("codigo_ot"):
        eq = data.get("activo_nombre") or data.get("area_zona")
        mensaje = f"{data['codigo_ot']}" + (f" • {eq}" if eq else "")
    elif data.get("actividad"):
        eq = data.get("activo_nombre") or data.get("area_equipo_texto") or "Equipo"
        mensaje = f"{eq} • {data['actividad']}"
    elif data.get("actividad_realizada"):
        eq = data.get("activo_nombre") or data.get("equipo_texto") or "Bitácora"
        mensaje = f"{eq} • {data['actividad_realizada']}"

    if event.startswith("planificacion."):
        if rol != RolUsuario.TECNICO.value and event in (
            "planificacion.tarea_estado_actualizado",
            "planificacion.tarea_pausada",
            "planificacion.tarea_reanudada",
        ):
            ruta = "/planificacion"
        else:
            ruta = "/mis-tareas"
    elif event.startswith("ot."):
        ot_id = data.get("ot_id")
        ruta = f"/ordenes-trabajo?ot_id={ot_id}" if ot_id else "/ordenes-trabajo"
    elif event.startswith("bitacora."):
        if event == "bitacora.escalada_ot" and data.get("ot_id"):
            ruta = f"/ordenes-trabajo?ot_id={data['ot_id']}"
        else:
            b_id = data.get("bitacora_id")
            ruta = f"/bitacora?bitacora_id={b_id}" if b_id else "/bitacora"
    else:
        ruta = "/notificaciones"

    return titulo, mensaje, ruta


def _persist_notifications_sync(notifications: list[Any]) -> list[tuple[int, dict[str, Any]]]:
    """Guarda cada notificación en PostgreSQL para todos los destinatarios (conectados o desconectados)."""
    if not notifications:
        return []

    to_send: list[tuple[int, dict[str, Any]]] = []
    with SessionLocal() as db:
        for item in notifications:
            payload = dict(item.payload or {})
            event = str(payload.get("event") or "info")
            data = dict(payload.get("data") or {})

            recipient_map: dict[int, str] = {}
            if item.target_user_ids:
                users = db.scalars(
                    select(Usuario).where(
                        Usuario.id.in_(item.target_user_ids),
                        Usuario.activo.is_(True),
                    )
                ).all()
                for u in users:
                    rol_val = u.rol.value if isinstance(u.rol, RolUsuario) else str(u.rol)
                    recipient_map[u.id] = rol_val

            if item.target_role:
                role_users = db.scalars(
                    select(Usuario).where(
                        Usuario.rol == item.target_role,
                        Usuario.activo.is_(True),
                    )
                ).all()
                for u in role_users:
                    rol_val = u.rol.value if isinstance(u.rol, RolUsuario) else str(u.rol)
                    recipient_map[u.id] = rol_val

            for uid, rol_val in recipient_map.items():
                titulo, mensaje, ruta = _build_message_and_route(event, data, rol_val)
                notif = Notificacion(
                    usuario_id=uid,
                    event=event,
                    titulo=titulo,
                    mensaje=mensaje,
                    ruta=ruta,
                    leida=False,
                )
                db.add(notif)
                db.flush()

                enriched_payload = {
                    **payload,
                    "notificacion": {
                        "id": notif.id,
                        "event": notif.event,
                        "titulo": notif.titulo,
                        "mensaje": notif.mensaje,
                        "ruta": notif.ruta,
                        "leida": False,
                        "created_at": notif.created_at.isoformat() if notif.created_at else payload.get("timestamp"),
                    },
                }
                to_send.append((uid, enriched_payload))

        db.commit()
    return to_send


async def dispatch_and_persist_notifications(notifications: list[Any]) -> None:
    """Persiste en BD (soporte offline) y despacha por WebSocket a conexiones activas."""
    if not notifications:
        return
    to_send = await run_in_threadpool(_persist_notifications_sync, notifications)
    for uid, enriched_payload in to_send:
        await ws_manager.send_to_user(uid, enriched_payload)


def list_user_notificaciones(
    db: Session,
    usuario_id: int,
    limit: int = 50,
    solo_no_leidas: bool = False,
) -> dict[str, Any]:
    unread_count = int(
        db.scalar(
            select(func.count())
            .select_from(Notificacion)
            .where(Notificacion.usuario_id == usuario_id, Notificacion.leida.is_(False))
        )
        or 0
    )

    stmt = select(Notificacion).where(Notificacion.usuario_id == usuario_id)
    if solo_no_leidas:
        stmt = stmt.where(Notificacion.leida.is_(False))
    stmt = stmt.order_by(Notificacion.leida.asc(), Notificacion.created_at.desc()).limit(limit)
    items = list(db.scalars(stmt).all())
    return {"unread_count": unread_count, "items": items}


def mark_notificacion_leida(db: Session, usuario_id: int, notificacion_id: int) -> Notificacion:
    notif = db.scalar(
        select(Notificacion).where(
            Notificacion.id == notificacion_id,
            Notificacion.usuario_id == usuario_id,
        )
    )
    if notif is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notificación no encontrada.",
        )
    notif.leida = True
    db.commit()
    db.refresh(notif)
    return notif


def mark_all_leidas(db: Session, usuario_id: int) -> int:
    res = db.execute(
        update(Notificacion)
        .where(Notificacion.usuario_id == usuario_id, Notificacion.leida.is_(False))
        .values(leida=True)
    )
    db.commit()
    return int(res.rowcount or 0)


def clear_user_notificaciones(db: Session, usuario_id: int) -> int:
    res = db.execute(delete(Notificacion).where(Notificacion.usuario_id == usuario_id))
    db.commit()
    return int(res.rowcount or 0)
