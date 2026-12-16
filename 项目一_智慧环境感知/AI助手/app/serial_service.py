# -*- coding: utf-8 -*-
"""serial_service：串口读循环（线程 + protocol_v2 解析 + 自动重连）。"""
import time
import threading

try:
    import serial as _pyserial
except ImportError:
    _pyserial = None

from . import protocol_v2


class SerialService:
    def __init__(self, port, baud=115200, on_frame=None, on_status=None):
        self.port, self.baud = port, baud
        self.on_frame = on_frame or (lambda f: None)
        self.on_status = on_status or (lambda up: None)
        self._stop = threading.Event()
        self._thr = None
        self.connected = False

    def start(self):
        self._stop.clear()
        self._thr = threading.Thread(target=self._loop, daemon=True,
                                     name="serial-service")
        self._thr.start()

    def stop(self):
        self._stop.set()

    def _open(self):
        if _pyserial is None:
            return None
        try:
            ser = _pyserial.Serial(self.port, self.baud, timeout=1)
            self.connected = True
            self.on_status(True)
            return ser
        except Exception:
            self.connected = False
            return None

    def _loop(self):
        ser = None
        while not self._stop.is_set():
            if ser is None:
                ser = self._open()
                if ser is None:
                    time.sleep(2.0)
                    continue
            try:
                raw = ser.readline()
                if raw:
                    frame = protocol_v2.parse_line(
                        raw.decode("utf-8", "ignore"))
                    if protocol_v2.is_valid(frame):
                        self.on_frame(frame)
            except Exception:
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None
                if self.connected:
                    self.connected = False
                    self.on_status(False)
                time.sleep(2.0)
