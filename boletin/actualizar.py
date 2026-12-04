"""Búsqueda de actualizaciones en las versiones (Releases) publicadas en GitHub.

Consulta https://api.github.com/repos/<REPOSITORIO>/releases/latest, compara el número de
versión con el de esta copia y, si hay una más nueva, indica qué archivo descargar para este
equipo (Windows, Mac con chip Apple, Mac Intel o Linux).

Usa QtNetwork en lugar de urllib: así los certificados HTTPS los maneja el sistema operativo,
lo que evita errores de SSL en la aplicación empaquetada.
"""
from __future__ import annotations

import json
import platform
import re

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from .version import REPOSITORIO, VERSION

API_GITHUB = "https://api.github.com"


def numero_version(texto: str) -> tuple[int, ...]:
    """'v1.2' → (1, 2, 0); 'v1.10.3' → (1, 10, 3). Lo que no sea número se ignora."""
    partes = [int(x) for x in re.findall(r"\d+", texto or "")][:3]
    return tuple(partes + [0] * (3 - len(partes)))


def clave_de_este_equipo() -> tuple[str, str]:
    """Texto que identifica el archivo de este sistema en la versión publicada, y su nombre."""
    sistema = platform.system()
    if sistema == "Windows":
        return "windows", "Windows"
    if sistema == "Darwin":
        if platform.machine().lower() in ("arm64", "aarch64"):
            return "macos_apple", "Mac con chip Apple"
        return "macos_intel", "Mac Intel"
    return "linux", "Linux"


class BuscadorActualizaciones(QObject):
    """Emite `resultado` con un diccionario:

    {"estado": "nueva", "version": "1.2.0", "notas": "...", "pagina": url, "descarga": url|None}
    {"estado": "al_dia", "version": "1.0.0"}
    {"estado": "error", "mensaje": "..."}
    """

    resultado = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._red = QNetworkAccessManager(self)
        self.ocupado = False

    def buscar(self) -> None:
        if self.ocupado:
            return
        if "/" not in REPOSITORIO or REPOSITORIO.startswith("SU_USUARIO"):
            self.resultado.emit({"estado": "error", "mensaje":
                                 "Falta configurar el repositorio de GitHub en boletin/version.py."})
            return
        self.ocupado = True
        pedido = QNetworkRequest(QUrl(f"{API_GITHUB}/repos/{REPOSITORIO}/releases/latest"))
        pedido.setRawHeader(b"Accept", b"application/vnd.github+json")
        pedido.setRawHeader(b"User-Agent", f"BoletinInstitucional/{VERSION}".encode())
        pedido.setTransferTimeout(15000)
        respuesta = self._red.get(pedido)
        respuesta.finished.connect(lambda: self._recibido(respuesta))

    def _recibido(self, respuesta: QNetworkReply) -> None:
        self.ocupado = False
        codigo = respuesta.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        error = respuesta.error()
        cuerpo = bytes(respuesta.readAll())
        respuesta.deleteLater()

        if codigo == 404:
            self.resultado.emit({"estado": "error", "mensaje":
                                 "Todavía no hay versiones publicadas, o el repositorio es privado."})
            return
        if codigo == 403:
            self.resultado.emit({"estado": "error", "mensaje":
                                 "GitHub limitó las consultas por un momento. Intente de nuevo en una hora."})
            return
        if error != QNetworkReply.NetworkError.NoError:
            self.resultado.emit({"estado": "error", "mensaje":
                                 "No se pudo consultar GitHub. Revise la conexión a internet."})
            return
        try:
            datos = json.loads(cuerpo.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.resultado.emit({"estado": "error", "mensaje": "GitHub respondió algo inesperado."})
            return
        self.resultado.emit(self.interpretar(datos))

    @staticmethod
    def interpretar(datos: dict) -> dict:
        etiqueta = datos.get("tag_name") or ""
        publicada = numero_version(etiqueta)
        if publicada <= numero_version(VERSION):
            return {"estado": "al_dia", "version": VERSION}
        clave, _ = clave_de_este_equipo()
        descarga = next((a.get("browser_download_url") for a in datos.get("assets") or []
                         if clave in (a.get("name") or "").lower()), None)
        return {
            "estado": "nueva",
            "version": ".".join(str(n) for n in publicada),
            "notas": (datos.get("body") or "").strip(),
            "pagina": datos.get("html_url") or f"https://github.com/{REPOSITORIO}/releases/latest",
            "descarga": descarga,
        }
