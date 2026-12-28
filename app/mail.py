"""The placement mailbox. imap: the real inbox (read only: messages are opened with PEEK, never marked or
moved). folder: .eml files in a folder, for tests. Each message is turned into plain text, attachments
included (PDF, Word .docx and .txt)."""

import email
import imaplib
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, timedelta
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parseaddr
from pathlib import Path

from app.config import settings


@dataclass
class Mail:
    ref: str  # Message-ID, so each mail starts at most one job
    sender: str
    subject: str
    text: str  # body and attachment text
    attachments: list[str]


class MailUnavailable(Exception):
    pass


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader

    try:
        return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
    except Exception:  # a broken attachment must not stop the others
        return ""


def _docx(data: bytes) -> str:
    try:
        xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8", "ignore")
    except (zipfile.BadZipFile, KeyError):
        return ""
    return re.sub(r"<[^>]+>", " ", xml.replace("</w:p>", "\n")).replace("  ", " ")


def _text(msg: Message) -> tuple[str, list[str]]:
    parts, names = [], []
    for part in msg.walk():
        if part.is_multipart():
            continue
        name, data = part.get_filename(), part.get_payload(decode=True) or b""
        kind = part.get_content_type()
        if name:
            names.append(name)
            low = name.lower()
            text = _pdf(data) if low.endswith(".pdf") else _docx(data) if low.endswith(".docx") else ""
            text = text or (data.decode("utf-8", "ignore") if low.endswith(".txt") else "")
            parts.append(text)
        elif kind == "text/plain":
            parts.append(data.decode(part.get_content_charset() or "utf-8", "ignore"))
        elif kind == "text/html" and not any(parts):
            parts.append(re.sub(r"<[^>]+>", " ", data.decode(part.get_content_charset() or "utf-8", "ignore")))
    return "\n".join(p.strip() for p in parts if p.strip()), names


def parse(raw: bytes, fallback_ref: str) -> Mail:
    msg = email.message_from_bytes(raw)
    text, names = _text(msg)
    return Mail(
        ref=(msg.get("Message-ID") or fallback_ref).strip()[:300],
        sender=parseaddr(msg.get("From", ""))[1].lower(),
        subject=str(make_header(decode_header(msg.get("Subject", "")))),
        text=text,
        attachments=names,
    )


def mode() -> str:
    """Test mode with no inbox set reads the sample folder, so the whole flow can be tried."""
    s = settings()
    return "folder" if s.mail_mode == "off" and s.demo_mode else s.mail_mode


def fetch(days: int = 3) -> list[Mail]:
    """Mails of the last few days. Raises MailUnavailable if the inbox cannot be read."""
    s = settings()
    if mode() == "folder":
        folder = Path(s.mail_folder)
        return [parse(f.read_bytes(), f.name) for f in sorted(folder.glob("*.eml"))] if folder.is_dir() else []
    if mode() != "imap":
        return []
    try:
        with imaplib.IMAP4_SSL(s.imap_host, s.imap_port) as box:
            box.login(s.imap_user, s.imap_password)
            box.select(s.imap_folder, readonly=True)
            since = (date.today() - timedelta(days=days)).strftime("%d-%b-%Y")
            _, ids = box.search(None, "SINCE", since)
            out = []
            for i in ids[0].split()[-200:]:
                _, data = box.fetch(i, "(BODY.PEEK[])")
                out.append(parse(data[0][1], f"imap-{i.decode()}"))
            return out
    except (imaplib.IMAP4.error, OSError) as e:
        raise MailUnavailable(str(e)) from e
