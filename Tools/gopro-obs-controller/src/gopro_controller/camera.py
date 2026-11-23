from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass


class CameraError(RuntimeError):
    pass


@dataclass
class CameraStatus:
    raw: dict
    status: int | None
    error: int | None


class GoProCamera:
    def __init__(self, ip: str, port: int = 8080, timeout: float = 5.0):
        self.ip = ip
        self.port = port
        self.timeout = timeout

    @property
    def base_url(self) -> str:
        return f"http://{self.ip}:{self.port}"

    def _get(self, path: str) -> dict:
        url = f"{self.base_url}{path}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
        except Exception as e:
            raise CameraError(f"No se pudo consultar {url}: {e}") from e
        try:
            data = json.loads(body)
        except Exception as e:
            raise CameraError(f"Respuesta no JSON de {url}: {body[:200]}") from e
        if not isinstance(data, dict):
            raise CameraError(f"Respuesta inesperada de {url}")
        return data

    def status(self) -> CameraStatus:
        data = self._get("/gopro/webcam/status")
        return CameraStatus(raw=data, status=data.get("status"), error=data.get("error"))

    def start(self, port: int | None = None, protocol: str = "TS") -> dict:
        params = []
        if port is not None:
            params.append(f"port={int(port)}")
        if protocol:
            params.append(f"protocol={protocol}")
        path = "/gopro/webcam/start"
        if params:
            path += "?" + "&".join(params)
        return self._get(path)

    def stop(self) -> dict:
        return self._get("/gopro/webcam/stop")
