"""Reads the baseline resume from Google Drive (Resume › baseline) so scoring always uses the
current version. Contact details are removed before the text is sent to Claude."""
from __future__ import annotations

import html
import io
import re
import zipfile

from . import http, sheet

DRIVE = "https://www.googleapis.com/drive/v3/files"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
GDOC = "application/vnd.google-apps.document"

_CONTACT = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.]+"            # email
    r"|\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}"  # phone
    r"|linkedin\.com/in/"
    r"|\b\d{5}(?:-\d{4})?\b",              # ZIP code (street/city line)
    re.I)


def docx_text(data: bytes) -> str:
    xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8")
    lines = []
    for para in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        para = re.sub(r"<w:tab/>", "<w:t>\t</w:t>", para)
        para = re.sub(r"<w:br/>", "<w:t>\n</w:t>", para)
        text = "".join(re.findall(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>", para, re.S))
        lines.append(html.unescape(text))
    return "\n".join(lines)


def strip_contact(text: str) -> str:
    return "\n".join(l for l in text.splitlines() if not _CONTACT.search(l)).strip()


def fetch(info: dict, folder_id: str) -> tuple[str, str]:
    """Return (resume_text, file_name) for the newest Word or Google Doc file in the folder."""
    headers = {"Authorization": f"Bearer {sheet.service_account_token(info)}"}
    listing = http.get_json(DRIVE, headers=headers, params={
        "q": f"'{folder_id}' in parents and trashed = false",
        "fields": "files(id,name,mimeType,modifiedTime)",
        "orderBy": "modifiedTime desc", "pageSize": 50,
        "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
    })
    files = listing.get("files") or []
    pick = next((f for f in files if f.get("mimeType") == DOCX), None) or \
        next((f for f in files if f.get("mimeType") == GDOC), None)
    if not pick:
        raise ValueError("no Word or Google Docs resume in the baseline folder")
    if pick["mimeType"] == DOCX:
        text = docx_text(http.get_bytes(f"{DRIVE}/{pick['id']}", headers=headers,
                                         params={"alt": "media", "supportsAllDrives": "true"}))
    else:
        text = http.get_bytes(f"{DRIVE}/{pick['id']}/export", headers=headers,
                              params={"mimeType": "text/plain"}).decode("utf-8", "replace")
    text = strip_contact(text)
    if len(text) < 400:
        raise ValueError(f"{pick['name']} looks empty")
    return text, pick["name"]
