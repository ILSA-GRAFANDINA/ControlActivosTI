"""Conversión multiplataforma de documentos Word (.docx) a PDF."""

import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings

logger = logging.getLogger("controlactivos")

WORD_COM_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$docxPath = $env:CONV_DOCX_PATH
$pdfPath = $env:CONV_PDF_PATH
$word = $null
$doc = $null
try {
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $doc = $word.Documents.Open($docxPath, $false, $true)
    $doc.SaveAs2($pdfPath, 17)
} finally {
    if ($doc -ne $null) {
        try { $doc.Close(0) } catch {}
    }
    if ($word -ne $null) {
        try { $word.Quit(0) } catch {}
    }
}
"""


class PdfConversionError(Exception):
    """Error controlado durante la conversión de .docx a .pdf."""


def _find_libreoffice_bin() -> str | None:
    configured = getattr(settings, "LIBREOFFICE_BIN", "").strip()
    if configured and Path(configured).is_file():
        return configured

    for cmd in ("soffice", "libreoffice"):
        found = shutil.which(cmd)
        if found:
            return found

    if sys.platform == "win32":
        for candidate in (
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        ):
            if Path(candidate).is_file():
                return candidate
    return None


def _has_windows_word() -> bool:
    if sys.platform != "win32":
        return False
    for candidate in (
        r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
        r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
        r"C:\Program Files\Microsoft Office\Office16\WINWORD.EXE",
    ):
        if Path(candidate).is_file():
            return True
    return bool(shutil.which("winword"))


def detectar_backend_pdf() -> dict:
    """Devuelve el estado del conversor PDF disponible en el servidor actual."""
    pref = getattr(settings, "DOCX_TO_PDF_BACKEND", "auto").strip().lower()
    lo_bin = _find_libreoffice_bin()
    word_ok = _has_windows_word()

    if pref == "libreoffice":
        if lo_bin:
            return {"disponible": True, "backend": "libreoffice", "detalle": lo_bin}
        return {
            "disponible": False,
            "backend": "libreoffice",
            "detalle": "No se encontró LibreOffice (instala libreoffice-writer-nogui).",
        }

    if pref == "word":
        if word_ok:
            return {
                "disponible": True,
                "backend": "word",
                "detalle": "Microsoft Word COM (Windows)",
            }
        return {
            "disponible": False,
            "backend": "word",
            "detalle": "Microsoft Word no está disponible en este equipo.",
        }

    if lo_bin:
        return {"disponible": True, "backend": "libreoffice", "detalle": lo_bin}
    if word_ok:
        return {
            "disponible": True,
            "backend": "word",
            "detalle": "Microsoft Word COM (Windows)",
        }
    return {
        "disponible": False,
        "backend": "none",
        "detalle": "Instala LibreOffice (libreoffice-writer-nogui en Ubuntu) para convertir a PDF.",
    }


def _convert_with_libreoffice(bin_path: str, docx_path: Path, out_dir: Path) -> Path:
    profile_dir = out_dir / "lo_profile"
    profile_dir.mkdir(exist_ok=True)
    profile_uri = profile_dir.resolve().as_uri()
    cmd = [
        bin_path,
        "--headless",
        "--nologo",
        "--nofirststartwizard",
        f"-env:UserInstallation={profile_uri}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(out_dir),
        str(docx_path),
    ]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PdfConversionError(
            "La conversión a PDF con LibreOffice excedió el tiempo límite (60s)."
        ) from exc
    except OSError as exc:
        raise PdfConversionError(f"No se pudo ejecutar LibreOffice: {exc}") from exc

    pdf_path = out_dir / f"{docx_path.stem}.pdf"
    if completed.returncode != 0 or not pdf_path.is_file():
        stderr = (completed.stderr or completed.stdout or "").strip()
        logger.warning("LibreOffice falló al convertir DOCX a PDF: rc=%s %s", completed.returncode, stderr)
        raise PdfConversionError(
            "LibreOffice no pudo convertir la plantilla Word a PDF. Verifica que el .docx no esté dañado."
        )
    return pdf_path


def _convert_with_word_windows(docx_path: Path, pdf_path: Path) -> Path:
    ps_path = docx_path.parent / "convert_word_pdf.ps1"
    ps_path.write_text(WORD_COM_PS_SCRIPT, encoding="utf-8")
    env = os.environ.copy()
    env["CONV_DOCX_PATH"] = str(docx_path.resolve())
    env["CONV_PDF_PATH"] = str(pdf_path.resolve())
    cmd = [
        "powershell",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ps_path.resolve()),
    ]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PdfConversionError(
            "La conversión a PDF con Microsoft Word excedió el tiempo límite (60s)."
        ) from exc
    except OSError as exc:
        raise PdfConversionError(f"No se pudo invocar PowerShell/Word para PDF: {exc}") from exc

    if completed.returncode != 0 or not pdf_path.is_file():
        stderr = (completed.stderr or completed.stdout or "").strip()
        logger.warning("Word COM falló al convertir DOCX a PDF: rc=%s %s", completed.returncode, stderr)
        raise PdfConversionError(
            "No se pudo convertir el convenio Word a PDF usando Microsoft Word local."
        )
    return pdf_path


def convertir_docx_a_pdf(docx_bytes: bytes) -> bytes:
    """Convierte bytes de un archivo .docx a bytes de un archivo .pdf."""
    if not docx_bytes:
        raise PdfConversionError("El documento Word generado está vacío.")

    info = detectar_backend_pdf()
    if not info["disponible"]:
        raise PdfConversionError(info["detalle"])

    with tempfile.TemporaryDirectory(prefix="convenio_pdf_") as tmp_str:
        tmp_dir = Path(tmp_str)
        docx_path = tmp_dir / "convenio.docx"
        pdf_path = tmp_dir / "convenio.pdf"
        docx_path.write_bytes(docx_bytes)

        if info["backend"] == "libreoffice":
            result_path = _convert_with_libreoffice(info["detalle"], docx_path, tmp_dir)
        else:
            result_path = _convert_with_word_windows(docx_path, pdf_path)

        pdf_bytes = result_path.read_bytes()
        if not pdf_bytes.startswith(b"%PDF"):
            raise PdfConversionError("El archivo generado no es un PDF válido.")
        return pdf_bytes
