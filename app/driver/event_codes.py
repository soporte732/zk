"""Spanish translations and metadata for ZKTeco inBio/C3 event codes."""

EVENT_TYPES_ES = {
    -1: ("N/A", "info"),
    0: ("Acceso concedido (Tarjeta)", "success"),
    1: ("Marcación en horario Normal Abierto", "success"),
    2: ("Primera tarjeta: Normal Abierto", "success"),
    3: ("Apertura Multi-Tarjeta", "success"),
    4: ("Apertura por contraseña de emergencia", "warning"),
    5: ("Puerta abierta en horario Normal Abierto", "info"),
    6: ("Evento de vinculación disparado", "info"),
    7: ("Alarma cancelada", "info"),
    8: ("Apertura remota", "success"),
    9: ("Cierre remoto", "info"),
    10: ("Desactivar horario Normal Abierto del día", "info"),
    11: ("Activar horario Normal Abierto del día", "info"),
    12: ("Salida auxiliar abierta", "info"),
    13: ("Salida auxiliar cerrada", "info"),
    14: ("Acceso concedido (Huella)", "success"),
    15: ("Apertura Multi-Tarjeta (Huella)", "success"),
    16: ("Huella en horario Normal Abierto", "success"),
    17: ("Acceso concedido (Tarjeta + Huella)", "success"),
    18: ("Primera tarjeta: Normal Abierto (Huella)", "success"),
    19: ("Primera tarjeta: Normal Abierto (Tarjeta + Huella)", "success"),
    20: ("Intervalo de marcación muy corto", "warning"),
    21: ("Puerta inactiva en este horario (Tarjeta)", "danger"),
    22: ("Horario no permitido", "danger"),
    23: ("Acceso denegado", "danger"),
    24: ("Anti-Passback denegado", "danger"),
    25: ("Bloqueo Interlock activo", "warning"),
    26: ("Autenticación Multi-Tarjeta en curso", "info"),
    27: ("Tarjeta no registrada", "danger"),
    28: ("Tiempo de puerta abierta excedido", "warning"),
    29: ("Tarjeta expirada", "danger"),
    30: ("Contraseña incorrecta", "danger"),
    31: ("Intervalo de huella muy corto", "warning"),
    32: ("Autenticación Multi-Tarjeta (Huella)", "info"),
    33: ("Huella expirada", "danger"),
    34: ("Huella no registrada", "danger"),
    35: ("Puerta inactiva en este horario (Huella)", "danger"),
    36: ("Puerta inactiva en este horario (Botón salida)", "warning"),
    37: ("Fallo al cerrar en horario Normal Abierto", "warning"),
    41: ("Tipo de verificación inválido", "danger"),
    42: ("Error de formato Wiegand", "danger"),
    101: ("Apertura por contraseña de coacción", "danger"),
    102: ("Puerta abierta forzada / accidentalmente", "danger"),
    103: ("Apertura por huella de coacción", "danger"),
    200: ("Puerta abierta correctamente", "info"),
    201: ("Puerta cerrada correctamente", "info"),
    202: ("Apertura por botón de salida", "success"),
    203: ("Apertura Multi-Tarjeta (Tarjeta + Huella)", "success"),
    204: ("Fin de horario Normal Abierto", "info"),
    205: ("Apertura remota en modo Normal Abierto", "warning"),
    206: ("Inicio / reinicio del panel", "warning"),
    208: ("Puerta abierta por superusuario", "success"),
    220: ("Entrada auxiliar desconectada", "info"),
    221: ("Entrada auxiliar en corto / activada", "warning"),
    255: ("Estado de puertas y alarmas", "info"),
}

VERIFY_MODES_ES = {
    0: "Ninguno",
    1: "Solo Huella",
    3: "Solo Contraseña",
    4: "Solo Tarjeta",
    6: "Tarjeta o Huella",
    10: "Tarjeta y Huella",
    11: "Tarjeta y Contraseña",
    200: "Otros",
}

SENSOR_TYPES_ES = {
    0: "Sin sensor",
    1: "Normal Abierto (NO)",
    2: "Normal Cerrado (NC)",
}

IN_OUT_ES = {
    0: "Entrada",
    1: "Salida",
    2: "N/A",
    3: "Salida",
    15: "Desconocido",
}


def describe_event(event_type: int) -> tuple[str, str]:
    return EVENT_TYPES_ES.get(event_type, (f"Evento #{event_type}", "info"))


def describe_verify(verify_mode: int) -> str:
    return VERIFY_MODES_ES.get(verify_mode, f"Modo {verify_mode}")


def describe_direction(direction: int) -> str:
    return IN_OUT_ES.get(direction, "N/A")
