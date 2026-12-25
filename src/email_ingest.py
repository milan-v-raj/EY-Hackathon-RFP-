# src/email_ingest.py — Official GeM / CPPP / NIC / IREPS Vendor Email-Alert Parser & IMAP Poller
import email
import imaplib
import logging
import re
from datetime import datetime
from email.header import decode_header
from typing import Any

from src.config import IMAP_FOLDER, IMAP_HOST, IMAP_PASS, IMAP_PORT, IMAP_USER
from src.db import upsert_tender_feed
from src.portals.base import CABLE_KEYWORDS

logger = logging.getLogger(__name__)


def _normalize_date(raw_date: str) -> str:
    s = (raw_date or "").strip()
    if not s:
        return ""
    for fmt in (
        "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d %b %Y",
        "%d %B %Y", "%b %d, %Y", "%d.%m.%Y",
    ):
        try:
            return datetime.strptime(s[:20].strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s[:24]


def parse_vendor_alert_email(
    subject: str,
    body: str,
    sender: str = "",
) -> dict[str, Any]:
    """
    Parse an official government portal tender alert email (GeM, CPPP/NIC eProcure,
    IREPS, NTPC, BHEL, RITES) into a structured tender_feed record with automatic
    Corrigendum / Deadline Extension detection.
    """
    combined = f"{subject}\n{body}"
    lower = combined.lower()

    # 1. Detect portal source
    portal = "email_alert"
    sender_and_text = f"{sender} {lower}"
    if "gem.gov.in" in sender_and_text or re.search(r"\bgem/\d{4}/[bra]/\d+", combined, re.I):
        portal = "gem"
    elif "ireps.gov.in" in sender_and_text or "indian railways" in lower:
        portal = "ireps"
    elif "ntpc" in sender_and_text:
        portal = "ntpc"
    elif "bhel" in sender_and_text:
        portal = "bhel"
    elif "rites" in sender_and_text:
        portal = "rites"
    elif any(k in sender_and_text for k in ("eprocure", "etenders", "cppp", "nicgep", "nic.in")):
        portal = "cppp"

    # 2. Extract Tender / Bid Reference Number
    ref_no = ""
    gem_m = re.search(r"(GEM/\d{4}/[BRA]/\d+)", combined, re.I)
    if gem_m:
        ref_no = gem_m.group(1).upper()
    else:
        ref_m = re.search(
            r"(?:tender\s*(?:id|no|number|ref(?:erence)?\s*(?:no|number)?)|nit\s*no|bid\s*no)\s*[:\-]\s*([A-Z0-9/_\-\.]{4,45})",
            combined,
            re.I,
        )
        if ref_m:
            ref_no = ref_m.group(1).strip()

    # 3. Extract Issuing Authority / Ministry / Organization
    auth_m = re.search(
        r"(?:organisation\s*chain|organization|authority|ministry|department|buyer|issuing\s*agency)\s*[:\-]\s*([^\n\r]{3,120})",
        combined,
        re.I,
    )
    authority = auth_m.group(1).strip() if auth_m else f"{portal.upper()} Official Alert"

    # 4. Extract Bid Submission End Date / Closing Date
    date_m = re.search(
        r"(?:bid\s*end\s*date|closing\s*date|due\s*date|submission\s*end\s*date|extended\s*(?:to|date)|deadline)\s*[:\-]?\s*([0-9]{1,2}[\-/\.][A-Za-z0-9]{2,9}[\-/\.][0-9]{2,4}|[0-9]{4}\-[0-9]{2}\-[0-9]{2}|[0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{4})",
        combined,
        re.I,
    )
    deadline = _normalize_date(date_m.group(1)) if date_m else "See Alert Email"

    # 5. Extract Tender Title / Work Description
    title_m = re.search(
        r"(?:work\s*description|tender\s*title|item\s*category|subject|description)\s*[:\-]\s*([^\n\r]{10,180})",
        body,
        re.I,
    )
    title = (title_m.group(1).strip() if title_m else subject.strip()) or f"{portal.upper()} Cable Tender Alert"
    title = re.sub(r"^(re:|fwd:|alert:|\[gem\]|\[cppp\])\s*", "", title, flags=re.I).strip()
    if ref_no and ref_no.lower() not in title.lower():
        title = f"{ref_no} — {title}"

    # 6. Extract Direct Portal URL (skip unsubscribe/tracking links)
    url = ""
    for u in re.findall(r"https?://[^\s<>\"']+", combined):
        u_clean = u.rstrip(".,;)")
        if not any(bad in u_clean.lower() for bad in ("unsubscribe", "optout", "privacy", "mailto:")):
            url = u_clean
            break
    if not url and portal == "gem" and ref_no:
        url = f"https://bidplus.gem.gov.in/showbiddetail?bid_no={ref_no}"

    # 7. Detect Corrigendum / Amendment / Extension
    corrigendum_note = ""
    if any(k in lower for k in ("corrigendum", "amendment", "addendum", "date extended", "revised due date", "extension of")):
        corrigendum_note = f"Corrigendum / Amendment alert received via email ({deadline})"

    # 8. Extract EMD / Estimated Value / PQR snippet
    pqr_parts = []
    emd_m = re.search(r"(?:emd|earnest\s*money)[^\n\r]{0,50}", combined, re.I)
    if emd_m:
        pqr_parts.append(emd_m.group(0).strip())
    val_m = re.search(r"(?:estimated\s*value|tender\s*value)[^\n\r]{0,50}", combined, re.I)
    if val_m:
        pqr_parts.append(val_m.group(0).strip())
    pqr_summary = " | ".join(pqr_parts) or "Ingested from official vendor portal email alert."

    # 9. Compute Cable Relevance Score
    score = sum(1 for kw in CABLE_KEYWORDS if kw in lower) + 4
    if corrigendum_note:
        score += 2

    record = {
        "ref_no": ref_no,
        "title": title[:180],
        "authority": authority[:120],
        "portal": portal,
        "url": url or f"Email Alert ({sender or portal})",
        "deadline": deadline,
        "score": min(15, score),
        "pqr_summary": pqr_summary[:240],
        "corrigendum_note": corrigendum_note,
        "source_type": "EMAIL_ALERT",
    }
    tender_id, corr_detected = upsert_tender_feed(record)
    record["tender_id"] = tender_id
    record["corrigendum_detected"] = corr_detected
    return record


def _decode_mime_header(val: str) -> str:
    if not val:
        return ""
    parts = decode_header(val)
    decoded = []
    for chunk, enc in parts:
        if isinstance(chunk, bytes):
            decoded.append(chunk.decode(enc or "utf-8", errors="ignore"))
        else:
            decoded.append(str(chunk))
    return "".join(decoded)


def poll_imap_inbox(max_messages: int = 20) -> dict[str, Any]:
    """
    Poll configured vendor alert mailbox via IMAP4_SSL (GeM / CPPP / NIC / IREPS emails).
    Safe no-op returning status='not_configured' when IMAP env vars are unset.
    """
    if not (IMAP_HOST and IMAP_USER and IMAP_PASS):
        return {
            "status": "not_configured",
            "ingested_count": 0,
            "corrigenda_detected": 0,
            "message": "Set IMAP_HOST, IMAP_USER, and IMAP_PASS in .env to enable automated mailbox polling.",
        }

    ingested = 0
    corrigenda = 0
    try:
        mail = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
        mail.login(IMAP_USER, IMAP_PASS)
        mail.select(IMAP_FOLDER)
        status, data = mail.search(None, "UNSEEN")
        if status != "OK" or not data or not data[0]:
            mail.logout()
            return {"status": "ok", "ingested_count": 0, "corrigenda_detected": 0}

        msg_ids = data[0].split()[-max_messages:]
        for mid in msg_ids:
            typ, msg_data = mail.fetch(mid, "(RFC822)")
            if typ != "OK" or not msg_data:
                continue
            raw_email = msg_data[0][1]
            if not isinstance(raw_email, (bytes, bytearray)):
                continue
            msg = email.message_from_bytes(raw_email)
            subject = _decode_mime_header(msg.get("Subject", ""))
            sender = _decode_mime_header(msg.get("From", ""))

            body_parts = []
            if msg.is_multipart():
                for part in msg.walk():
                    if part.get_content_type() == "text/plain":
                        payload = part.get_payload(decode=True)
                        if payload:
                            body_parts.append(payload.decode(errors="ignore"))
            else:
                payload = msg.get_payload(decode=True)
                if payload:
                    body_parts.append(payload.decode(errors="ignore"))
            body = "\n".join(body_parts)

            # Filter only tender/procurement emails
            check_text = f"{subject} {sender} {body[:500]}".lower()
            if not any(k in check_text for k in ("tender", "nit", "gem/", "eprocure", "corrigendum", "bid", "cable")):
                continue

            rec = parse_vendor_alert_email(subject=subject, body=body, sender=sender)
            ingested += 1
            if rec.get("corrigendum_detected"):
                corrigenda += 1

        mail.logout()
        return {"status": "ok", "ingested_count": ingested, "corrigenda_detected": corrigenda}
    except Exception as e:
        logger.warning("IMAP alert polling failed: %s", e)
        return {"status": "error", "error": str(e), "ingested_count": ingested, "corrigenda_detected": corrigenda}
