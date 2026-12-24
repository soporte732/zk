"""Pure-Python native TCP driver for ZKTeco inBio460 / C3 access control panels.

Runs natively on Linux (Proxmox LXC) and Windows without Wine or plcommpro.dll.
Uses a single thread-safe persistent TCP session because inBio panels only allow
one active Pull protocol session at a time.
"""

from __future__ import annotations

import logging
import socket
import struct
import threading
import time
from datetime import datetime
from typing import Any, Optional

from c3 import C3, consts, controldevice, rtlog, utils

from app.driver.event_codes import describe_direction, describe_event, describe_verify

logger = logging.getLogger("zkpanel.driver")

# Extended C3/inBio Pull binary protocol commands
CMD_SET_PARAM = 0x03
CMD_GET_PARAM = 0x04
CMD_CONTROL = 0x05
CMD_DATATABLE_CFG = 0x06
CMD_SET_DATA = 0x07
CMD_GET_DATA = 0x08
CMD_DELETE_DATA = 0x09


class NativeInBioClient(C3):
    """Extends zkaccess-c3's C3 class with reliable full-packet TCP reads,
    SetDeviceParam, SetDeviceData, and DeleteDeviceData.
    """

    receive_timeout = 5.0
    receive_retries = 3

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._cached_table_cfgs = None

    def _get_device_data_cfg(self):
        if self._cached_table_cfgs is None:
            self._cached_table_cfgs = super()._get_device_data_cfg()
        return self._cached_table_cfgs

    def disconnect(self):
        self._cached_table_cfgs = None
        super().disconnect()

    def _recv_exact(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = self._sock.recv(n - len(buf))
            if not chunk:
                break
            buf.extend(chunk)
        return bytes(buf)

    def _receive(self) -> tuple[bytearray, int, int]:
        self._sock.settimeout(self.receive_timeout)
        header = b""
        for _ in range(self.receive_retries):
            try:
                header = self._recv_exact(5)
                if len(header) == 5:
                    break
            except socket.timeout:
                continue

        if len(header) != 5:
            raise ConnectionError(
                f"Respuesta incompleta del panel; esperados 5 bytes de cabecera, recibidos {len(header)}"
            )

        received_command, data_size, protocol_version = self._get_message_header(header)
        payload = self._recv_exact(data_size + 3)
        if len(payload) != data_size + 3:
            raise ConnectionError(
                f"Payload incompleto del panel; esperados {data_size + 3} bytes, recibidos {len(payload)}"
            )

        message = bytearray()
        if data_size > 0:
            message = self._get_message(header + payload)

        if len(message) != data_size:
            raise ValueError(
                f"Longitud de mensaje ({len(message)}) no coincide con cabecera ({data_size})"
            )

        if received_command == consts.C3_REPLY_ERROR:
            error = utils.byte_to_signed_int(message[-1]) if message else -1
            desc = consts.Errors.get(error, f"Código de error {error}")
            raise ConnectionError(f"Error del panel ({error}): {desc}")

        return message, data_size, protocol_version

    def set_device_param(self, params: dict[str, Any]) -> None:
        """Write one or more panel parameters via CMD_SET_PARAM (0x03)."""
        if not self.is_connected():
            raise ConnectionError("Sin conexión al panel inBio")
        payload = self._kv_to_message(params)
        self._send_receive(CMD_SET_PARAM, payload)

    def _get_table_cfg(self, table_name: str):
        cfgs = self._get_device_data_cfg()
        cfg = next((c for c in cfgs if c.name == table_name), None)
        if not cfg:
            available = ", ".join(c.name for c in cfgs)
            raise ValueError(f"Tabla '{table_name}' no disponible. Disponibles: {available}")
        return cfg

    @staticmethod
    def _encode_field_value(field_type: str, value: Any) -> bytes:
        if field_type == "i":
            iv = int(value or 0)
            # 4-byte little-endian unsigned/signed int
            return struct.pack("<I", iv & 0xFFFFFFFF)
        if field_type == "s":
            sv = "" if value is None else str(value)
            return sv.encode("ascii", errors="ignore") + b"\x00"
        if field_type == "B":
            if isinstance(value, (bytes, bytearray)):
                return bytes(value)
            if isinstance(value, str):
                import base64
                return base64.b64decode(value)
            return b""
        return str(value).encode("ascii", errors="ignore") + b"\x00"

    def set_device_data(self, table_name: str, records: list[dict[str, Any]]) -> None:
        """Write/upsert records into a panel table via CMD_SET_DATA (0x07).

        Uses the C3 Pull binary table layout matching GETDATA (0x08):
        [table_index, field_count, *field_indexes, *encoded_records]
        where each field value is length-prefixed (1 byte for <=254, or binary payload).
        """
        if not self.is_connected():
            raise ConnectionError("Sin conexión al panel inBio")
        if not records:
            return

        cfg = self._get_table_cfg(table_name)
        field_map = {f.name: f for f in cfg.fields}

        # Determine which fields are provided (in ascending index order)
        provided_names = [k for k in records[0].keys() if k in field_map]
        if not provided_names:
            raise ValueError(f"Ningún campo válido para tabla '{table_name}'")

        selected_fields = sorted((field_map[n] for n in provided_names), key=lambda f: f.index)
        header = bytearray([cfg.index, len(selected_fields)])
        header.extend(f.index for f in selected_fields)

        body = bytearray()
        for rec in records:
            for f in selected_fields:
                raw = self._encode_field_value(f.type, rec.get(f.name))
                if len(raw) > 255:
                    raise ValueError(
                        f"Campo '{f.name}' excede 255 bytes ({len(raw)} bytes) en paquete simple"
                    )
                body.append(len(raw))
                body.extend(raw)

        self._send_receive(CMD_SET_DATA, bytes(header + body))

    def delete_device_data(self, table_name: str, key_filter: dict[str, Any]) -> None:
        """Delete records matching key_filter from a panel table via CMD_DELETE_DATA (0x09)."""
        if not self.is_connected():
            raise ConnectionError("Sin conexión al panel inBio")
        if not key_filter:
            raise ValueError("Se requiere filtro de clave para borrar registros")

        cfg = self._get_table_cfg(table_name)
        field_map = {f.name: f for f in cfg.fields}
        selected_fields = sorted(
            (field_map[k] for k in key_filter.keys() if k in field_map),
            key=lambda f: f.index,
        )
        if not selected_fields:
            raise ValueError(f"Filtro inválido para tabla '{table_name}'")

        payload = bytearray([cfg.index, len(selected_fields)])
        payload.extend(f.index for f in selected_fields)
        for f in selected_fields:
            raw = self._encode_field_value(f.type, key_filter[f.name])
            payload.append(len(raw))
            payload.extend(raw)

        self._send_receive(CMD_DELETE_DATA, bytes(payload))


class InBioManager:
    """Thread-safe singleton manager for a single ZKTeco inBio460 panel."""

    def __init__(self, host: str, port: int = 4370, password: str = "", timeout: float = 5.0):
        self.host = host
        self.port = port
        self.password = password or None
        self.timeout = timeout
        self._lock = threading.RLock()
        self._client: Optional[NativeInBioClient] = None
        self._last_error: Optional[str] = None
        self._last_connected_at: Optional[str] = None
        self._door_states: dict[int, dict[str, Any]] = {
            i: {"door_id": i, "sensor": "Desconocido", "alarm": "Ninguna"}
            for i in range(1, 5)
        }

    def _ensure_connected(self) -> NativeInBioClient:
        if self._client is not None and self._client.is_connected():
            return self._client

        self._disconnect_locked()
        client = NativeInBioClient(self.host, self.port)
        client.receive_timeout = self.timeout
        if not client.connect(self.password):
            self._last_error = f"No se pudo conectar al panel en {self.host}:{self.port}"
            raise ConnectionError(self._last_error)

        self._client = client
        self._last_error = None
        self._last_connected_at = datetime.now().isoformat(timespec="seconds")
        return client

    def _disconnect_locked(self) -> None:
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:
                pass
            self._client = None

    def _run(self, fn):
        """Execute fn(client) under the panel lock with automatic reconnect retries."""
        with self._lock:
            for attempt in range(3):
                try:
                    client = self._ensure_connected()
                    return fn(client)
                except Exception as exc:
                    self._last_error = str(exc)
                    self._disconnect_locked()
                    if attempt == 2:
                        raise
                    time.sleep(0.35 * (attempt + 1))

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            connected = False
            info = {}
            try:
                def _query(c: NativeInBioClient):
                    params = c.get_device_param([
                        "~SerialNumber", "FirmVer", "DeviceName", "IPAddress",
                        "NetMask", "GATEIPAddress", "LockCount", "AuxInCount",
                        "AuxOutCount", "AntiPassback", "InterLock", "WatchDog",
                    ])
                    return {
                        "serial_number": c.serial_number,
                        "firmware_version": c.firmware_version,
                        "device_name": c.device_name if c.device_name != "?" else "inBio460",
                        "nr_of_locks": c.nr_of_locks or 4,
                        "nr_aux_in": c.nr_aux_in or 4,
                        "nr_aux_out": c.nr_aux_out or 4,
                        "params": params,
                    }
                info = self._run(_query)
                connected = True
            except Exception as exc:
                self._last_error = str(exc)

            return {
                "connected": connected,
                "host": self.host,
                "port": self.port,
                "last_connected_at": self._last_connected_at,
                "last_error": self._last_error,
                "door_states": list(self._door_states.values()),
                **info,
            }

    def get_door_settings(self) -> list[dict[str, Any]]:
        def _query(c: NativeInBioClient):
            n_locks = c.nr_of_locks or 4
            param_names = []
            for i in range(1, n_locks + 1):
                param_names.extend([
                    f"Door{i}SensorType",
                    f"Door{i}Drivertime",
                    f"Door{i}Detectortime",
                    f"Door{i}VerifyType",
                    f"Door{i}ValidTZ",
                    f"Door{i}KeepOpenTimeZone",
                    f"Door{i}CloseAndLock",
                ])
            raw = c.get_device_param(param_names)
            doors = []
            for i in range(1, n_locks + 1):
                doors.append({
                    "door_id": i,
                    "sensor_type": int(raw.get(f"Door{i}SensorType", 0)),
                    "lock_drive_time": int(raw.get(f"Door{i}Drivertime", 5)),
                    "door_alarm_timeout": int(raw.get(f"Door{i}Detectortime", 15)),
                    "verify_type": int(raw.get(f"Door{i}VerifyType", 0)),
                    "valid_tz": int(raw.get(f"Door{i}ValidTZ", 1)),
                    "keep_open_tz": int(raw.get(f"Door{i}KeepOpenTimeZone", 0)),
                    "close_and_lock": int(raw.get(f"Door{i}CloseAndLock", 0)),
                    "live_state": self._door_states.get(i, {}),
                })
            return doors

        return self._run(_query)

    def update_door_settings(self, door_id: int, settings_dict: dict[str, int]) -> None:
        mapping = {
            "sensor_type": f"Door{door_id}SensorType",
            "lock_drive_time": f"Door{door_id}Drivertime",
            "door_alarm_timeout": f"Door{door_id}Detectortime",
            "verify_type": f"Door{door_id}VerifyType",
            "valid_tz": f"Door{door_id}ValidTZ",
            "keep_open_tz": f"Door{door_id}KeepOpenTimeZone",
            "close_and_lock": f"Door{door_id}CloseAndLock",
        }
        payload = {
            mapping[k]: int(v)
            for k, v in settings_dict.items()
            if k in mapping and v is not None
        }
        if not payload:
            return
        self._run(lambda c: c.set_device_param(payload))

    def open_door(self, door_id: int, duration: int = 5) -> None:
        """Trigger door lock relay. duration: 1-254 seconds, 0=close, 255=normal open."""
        duration = max(0, min(255, int(duration)))
        cmd = controldevice.ControlDeviceOutput(
            door_id, consts.ControlOutputAddress.DOOR_OUTPUT, duration
        )
        self._run(lambda c: c.control_device(cmd))

    def control_aux_output(self, aux_id: int, duration: int = 5) -> None:
        duration = max(0, min(255, int(duration)))
        cmd = controldevice.ControlDeviceOutput(
            aux_id, consts.ControlOutputAddress.AUX_OUTPUT, duration
        )
        self._run(lambda c: c.control_device(cmd))

    def cancel_alarm(self) -> None:
        cmd = controldevice.ControlDeviceCancelAlarm()
        self._run(lambda c: c.control_device(cmd))

    def set_normal_open(self, door_id: int, enable: bool) -> None:
        cmd = controldevice.ControlDeviceNormalOpen(door_id, enable)
        self._run(lambda c: c.control_device(cmd))

    def reboot(self) -> None:
        cmd = controldevice.ControlDeviceReboot()
        self._run(lambda c: c.control_device(cmd))

    def sync_datetime(self, dt: Optional[datetime] = None) -> str:
        target = dt or datetime.now()
        self._run(lambda c: c.set_device_datetime(target))
        return target.isoformat(timespec="seconds")

    def get_table(self, table_name: str) -> list[dict[str, Any]]:
        return self._run(lambda c: c.get_device_data(table_name))

    def set_table_records(self, table_name: str, records: list[dict[str, Any]]) -> None:
        self._run(lambda c: c.set_device_data(table_name, records))

    def delete_table_record(self, table_name: str, key_filter: dict[str, Any]) -> None:
        self._run(lambda c: c.delete_device_data(table_name, key_filter))

    def poll_rtlog(self) -> list[dict[str, Any]]:
        """Poll real-time logs and update live door sensor/alarm states."""
        records = self._run(lambda c: c.get_rt_log())
        parsed_events: list[dict[str, Any]] = []

        for rec in records:
            if isinstance(rec, rtlog.DoorAlarmStatusRecord):
                for door_id in range(1, 5):
                    try:
                        sensor = rec.door_sensor_status(door_id)
                    except Exception:
                        sensor = consts.InOutStatus.UNKNOWN
                    alarm_byte = rec.alarm_status[door_id - 1] if len(rec.alarm_status) >= door_id else 0
                    if alarm_byte & consts.AlarmStatus.ALARM:
                        alarm_label = "Alarma"
                    elif alarm_byte & consts.AlarmStatus.DOOR_OPEN_TIMEOUT:
                        alarm_label = "Tiempo excedido"
                    else:
                        alarm_label = "Ninguna"

                    sensor_label = {
                        consts.InOutStatus.OPEN: "Abierta",
                        consts.InOutStatus.CLOSED: "Cerrada",
                    }.get(sensor, "Desconocido")
                    self._door_states[door_id] = {
                        "door_id": door_id,
                        "sensor": sensor_label,
                        "alarm": alarm_label,
                        "updated_at": datetime.now().isoformat(timespec="seconds"),
                    }
            elif isinstance(rec, rtlog.EventRecord):
                ev_code = int(rec.event_type)
                ev_label, severity = describe_event(ev_code)
                ts_obj = getattr(rec, "time_second", None)
                if hasattr(ts_obj, "isoformat"):
                    ts = ts_obj.isoformat(sep=" ", timespec="seconds")
                else:
                    ts = datetime.now().isoformat(sep=" ", timespec="seconds")

                pin_raw = getattr(rec, "pin", 0)
                card_raw = getattr(rec, "card_no", 0)
                verify_raw = int(getattr(rec, "verified", 0) or 0)
                dir_raw = int(getattr(rec, "in_out_state", 0) or 0)

                parsed_events.append({
                    "event_time": ts,
                    "pin": "" if not pin_raw else str(pin_raw),
                    "card_no": "" if not card_raw else str(card_raw),
                    "door_id": int(getattr(rec, "port_nr", 0) or 0),
                    "event_type": ev_code,
                    "event_label": ev_label,
                    "severity": severity,
                    "verify_mode": verify_raw,
                    "verify_label": describe_verify(verify_raw),
                    "direction": dir_raw,
                    "direction_label": describe_direction(dir_raw),
                })

        return parsed_events

    def close(self) -> None:
        with self._lock:
            self._disconnect_locked()
