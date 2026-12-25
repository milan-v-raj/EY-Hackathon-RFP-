# src/db.py — Unified Dual-Backend DAL (SQLite WAL locally / PostgreSQL + pgvector in Prod)
import hashlib
import json
import logging
import uuid
from datetime import datetime
from typing import Any, Optional

from setup_sql import _adapt_sql, ensure_db_initialized, get_connection, is_postgres
from src.config import PRICING_DB_PATH

logger = logging.getLogger(__name__)
_INITIALIZED = False


def init_db() -> None:
    global _INITIALIZED
    if not _INITIALIZED:
        ensure_db_initialized(PRICING_DB_PATH)
        _INITIALIZED = True


def _q(conn, sql: str, params=()):
    cur = conn.cursor()
    cur.execute(_adapt_sql(sql), params)
    return cur


def _row_to_dict(row) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def get_db_backend_name() -> str:
    return "PostgreSQL + pgvector" if is_postgres() else "SQLite WAL"


# ── Parametric Product Catalog (PIM) ─────────────────────────────────────────

def list_all_skus() -> list[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        rows = _q(
            conn,
            "SELECT * FROM material_pricing ORDER BY product_family, voltage_kv, cores, cross_section_sqmm",
        ).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def get_sku_by_id(sku_id: str) -> Optional[dict[str, Any]]:
    if not sku_id:
        return None
    init_db()
    conn = get_connection()
    try:
        row = _q(
            conn,
            "SELECT * FROM material_pricing WHERE UPPER(sku_id) = UPPER(?)",
            (sku_id.strip(),),
        ).fetchone()
        return _row_to_dict(row) if row else None
    finally:
        conn.close()


def list_services() -> list[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        rows = _q(conn, "SELECT * FROM service_pricing").fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


# ── Persistent Live Tender Inbox ─────────────────────────────────────────────

def compute_tender_lifecycle(deadline_str: str) -> str:
    """Determine if a tender is ACTIVE or EXPIRED_ARCHIVED based on its due date."""
    s = (deadline_str or "").strip()
    if not s or len(s) < 8:
        return "ACTIVE"
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            due = datetime.strptime(s[:10], fmt).date()
            if due < datetime.utcnow().date():
                return "EXPIRED_ARCHIVED"
            return "ACTIVE"
        except ValueError:
            continue
    return "ACTIVE"


def upsert_tender_feed(tender: dict[str, Any]) -> tuple[str, bool]:
    """
    Insert or update a discovered tender in the persistent Tender Inbox.
    Returns (tender_id, corrigendum_detected).
    """
    init_db()
    url = str(tender.get("url") or "")
    title = str(tender.get("title") or "Untitled Tender").strip()
    ref_no = str(tender.get("ref_no") or "").strip()
    raw_key = f"{tender.get('portal', 'web')}::{ref_no or url or title}"
    tender_id = tender.get("tender_id") or hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]
    content_hash = hashlib.sha256(f"{title}|{tender.get('deadline', '')}|{url}".encode("utf-8")).hexdigest()[:16]

    conn = get_connection()
    corrigendum_detected = False
    try:
        existing = _q(
            conn,
            "SELECT content_hash, deadline, local_file_path, corrigendum_note FROM tender_feed WHERE tender_id = ?",
            (tender_id,),
        ).fetchone()

        corrigendum_note = str(tender.get("corrigendum_note") or "")
        local_path = tender.get("local_file_path")
        if existing:
            ex = _row_to_dict(existing)
            if not local_path and ex.get("local_file_path"):
                local_path = ex["local_file_path"]
            if ex.get("deadline") and tender.get("deadline") and ex["deadline"] != tender.get("deadline"):
                corrigendum_note = f"Deadline extended/changed from {ex['deadline']} to {tender.get('deadline')}"
                corrigendum_detected = True
            elif corrigendum_note and corrigendum_note != ex.get("corrigendum_note"):
                corrigendum_detected = True
        elif corrigendum_note:
            corrigendum_detected = True

        deadline_val = str(tender.get("deadline") or "")
        lifecycle = str(tender.get("lifecycle_status") or compute_tender_lifecycle(deadline_val))

        _q(
            conn,
            """
            INSERT INTO tender_feed (
                tender_id, ref_no, title, authority, portal, url,
                local_file_path, deadline, relevance_score, pqr_summary,
                corrigendum_note, source_type, lifecycle_status, content_hash, discovered_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(tender_id) DO UPDATE SET
                title = excluded.title,
                authority = COALESCE(NULLIF(excluded.authority, ''), tender_feed.authority),
                local_file_path = COALESCE(NULLIF(excluded.local_file_path, ''), tender_feed.local_file_path),
                deadline = COALESCE(NULLIF(excluded.deadline, ''), tender_feed.deadline),
                relevance_score = CASE
                    WHEN excluded.relevance_score > tender_feed.relevance_score THEN excluded.relevance_score
                    ELSE tender_feed.relevance_score END,
                pqr_summary = COALESCE(NULLIF(excluded.pqr_summary, ''), tender_feed.pqr_summary),
                corrigendum_note = COALESCE(NULLIF(excluded.corrigendum_note, ''), tender_feed.corrigendum_note),
                lifecycle_status = excluded.lifecycle_status,
                content_hash = excluded.content_hash
            """,
            (
                tender_id,
                ref_no,
                title,
                str(tender.get("authority") or ""),
                str(tender.get("portal") or "web"),
                url,
                str(local_path or ""),
                deadline_val,
                int(tender.get("score") or tender.get("relevance_score") or 0),
                str(tender.get("pqr_summary") or ""),
                corrigendum_note,
                str(tender.get("source_type") or "PORTAL"),
                lifecycle,
                content_hash,
                datetime.utcnow().isoformat(),
            ),
        )
        conn.commit()
        return tender_id, corrigendum_detected
    finally:
        conn.close()


def reverify_tender_lifecycles() -> int:
    """Re-evaluate all tenders in tender_feed and archive any whose due date has expired."""
    init_db()
    conn = get_connection()
    archived_count = 0
    try:
        rows = _q(conn, "SELECT tender_id, deadline, lifecycle_status FROM tender_feed").fetchall()
        for r in rows:
            d = _row_to_dict(r)
            computed = compute_tender_lifecycle(str(d.get("deadline") or ""))
            if computed == "EXPIRED_ARCHIVED" and d.get("lifecycle_status") != "EXPIRED_ARCHIVED":
                _q(
                    conn,
                    "UPDATE tender_feed SET lifecycle_status = 'EXPIRED_ARCHIVED' WHERE tender_id = ?",
                    (d["tender_id"],),
                )
                archived_count += 1
        if archived_count:
            conn.commit()
        return archived_count
    finally:
        conn.close()


def list_tender_feed(
    limit: int = 30, portal: Optional[str] = None, active_only: bool = True
) -> list[dict[str, Any]]:
    init_db()
    reverify_tender_lifecycles()
    conn = get_connection()
    try:
        clauses = []
        params: list[Any] = []
        if active_only:
            clauses.append("COALESCE(lifecycle_status, 'ACTIVE') = 'ACTIVE'")
        if portal:
            clauses.append("portal = ?")
            params.append(portal)
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(limit)
        rows = _q(
            conn,
            f"SELECT * FROM tender_feed {where_sql} ORDER BY relevance_score DESC, discovered_at DESC LIMIT ?",
            tuple(params),
        ).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def record_rejected_tender(
    portal: str, title: str, url: str, reason: str, score: int = 0
) -> None:
    """Audit log of excluded portal listings so coordinators can verify zero false negatives."""
    if not title or len(title.strip()) < 6:
        return
    init_db()
    raw_key = f"{portal}::{url or title[:80]}"
    reject_id = "REJ_" + hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:12]
    conn = get_connection()
    try:
        _q(
            conn,
            """
            INSERT INTO rejected_tenders (
                reject_id, portal, title, url, rejection_reason, relevance_score, rejected_at
            ) VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(reject_id) DO UPDATE SET
                rejection_reason = excluded.rejection_reason,
                rejected_at = excluded.rejected_at
            """,
            (
                reject_id,
                portal,
                title.strip()[:180],
                url.strip()[:250],
                reason[:180],
                int(score),
                datetime.utcnow().isoformat(),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def list_rejected_tenders(limit: int = 30) -> list[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        rows = _q(
            conn,
            "SELECT * FROM rejected_tenders ORDER BY rejected_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def get_tender_by_id(tender_id: str) -> Optional[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        row = _q(conn, "SELECT * FROM tender_feed WHERE tender_id = ?", (tender_id,)).fetchone()
        return _row_to_dict(row) if row else None
    finally:
        conn.close()


# ── Durable Bid Job Persistence ──────────────────────────────────────────────

def save_job_record(job_dict: dict[str, Any]) -> None:
    init_db()
    conn = get_connection()
    try:
        _q(
            conn,
            """
            INSERT INTO bid_jobs (
                job_id, status, mode, current_node, progress_pct,
                rfp_data_json, selected_sku_json, final_quote_json,
                pqr_report_json, commercial_params_json,
                draft_response, technical_feedback, sku_overrides_json,
                needs_human_review, created_by, error, created_at, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id) DO UPDATE SET
                status = excluded.status,
                current_node = excluded.current_node,
                progress_pct = excluded.progress_pct,
                rfp_data_json = excluded.rfp_data_json,
                selected_sku_json = excluded.selected_sku_json,
                final_quote_json = excluded.final_quote_json,
                pqr_report_json = excluded.pqr_report_json,
                commercial_params_json = excluded.commercial_params_json,
                draft_response = excluded.draft_response,
                technical_feedback = excluded.technical_feedback,
                sku_overrides_json = excluded.sku_overrides_json,
                needs_human_review = excluded.needs_human_review,
                error = excluded.error,
                completed_at = excluded.completed_at
            """,
            (
                job_dict["job_id"],
                job_dict["status"],
                job_dict.get("mode", "simulation"),
                job_dict.get("current_node"),
                int(job_dict.get("progress_pct", 0)),
                json.dumps(job_dict.get("rfp_data") or {}),
                json.dumps(job_dict.get("selected_sku") or []),
                json.dumps(job_dict.get("final_quote") or {}),
                json.dumps(job_dict.get("pqr_report") or {}),
                json.dumps(job_dict.get("commercial_params") or {}),
                job_dict.get("draft_response") or "",
                job_dict.get("technical_feedback") or "",
                json.dumps(job_dict.get("sku_overrides") or {}),
                1 if job_dict.get("needs_human_review") else 0,
                job_dict.get("created_by") or "system",
                job_dict.get("error"),
                job_dict["created_at"],
                job_dict.get("completed_at"),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def load_job_record(job_id: str) -> Optional[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        row = _q(conn, "SELECT * FROM bid_jobs WHERE job_id = ?", (job_id,)).fetchone()
        if not row:
            return None
        d = _row_to_dict(row)
        return {
            "job_id": d["job_id"],
            "status": d["status"],
            "mode": d["mode"],
            "current_node": d["current_node"],
            "progress_pct": d["progress_pct"],
            "rfp_data": json.loads(d.get("rfp_data_json") or "{}"),
            "selected_sku": json.loads(d.get("selected_sku_json") or "[]"),
            "final_quote": json.loads(d.get("final_quote_json") or "{}"),
            "pqr_report": json.loads(d.get("pqr_report_json") or "{}"),
            "commercial_params": json.loads(d.get("commercial_params_json") or "{}"),
            "draft_response": d.get("draft_response") or "",
            "technical_feedback": d.get("technical_feedback") or "",
            "sku_overrides": json.loads(d.get("sku_overrides_json") or "{}"),
            "needs_human_review": bool(d.get("needs_human_review")),
            "created_by": d.get("created_by") or "system",
            "error": d.get("error"),
            "created_at": d["created_at"],
            "completed_at": d.get("completed_at"),
        }
    finally:
        conn.close()


def list_recent_jobs(limit: int = 15) -> list[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        rows = _q(
            conn,
            """SELECT job_id, status, mode, current_node, progress_pct,
                      rfp_data_json, final_quote_json, pqr_report_json,
                      created_by, created_at, completed_at
               FROM bid_jobs ORDER BY created_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        results = []
        for r in rows:
            d = _row_to_dict(r)
            rfp = json.loads(d.get("rfp_data_json") or "{}")
            quote = json.loads(d.get("final_quote_json") or "{}")
            pqr = json.loads(d.get("pqr_report_json") or "{}")
            results.append({
                "job_id": d["job_id"],
                "status": d["status"],
                "mode": d["mode"],
                "title": rfp.get("title", "Untitled Tender"),
                "authority": rfp.get("authority", ""),
                "progress_pct": d["progress_pct"],
                "pqr_decision": pqr.get("decision"),
                "final_total_price": quote.get("grand_total_incl_gst") or quote.get("final_total_price"),
                "created_by": d.get("created_by", "system"),
                "created_at": d["created_at"],
                "completed_at": d.get("completed_at"),
            })
        return results
    finally:
        conn.close()


# ── Company Profile & Certificate Vault (Option 3) ───────────────────────────

def get_company_profile() -> dict[str, Any]:
    init_db()
    conn = get_connection()
    try:
        row = _q(conn, "SELECT * FROM company_profile WHERE id = 1").fetchone()
        if not row:
            return {}
        d = _row_to_dict(row)
        d["rdso_approved"] = bool(d.get("rdso_approved"))
        d["iso_certified"] = bool(d.get("iso_certified"))
        return d
    finally:
        conn.close()


def update_company_profile(updates: dict[str, Any]) -> dict[str, Any]:
    init_db()
    cur_prof = get_company_profile()
    merged = {**cur_prof, **updates}
    conn = get_connection()
    try:
        _q(
            conn,
            """
            UPDATE company_profile SET
                company_name = ?, max_voltage_kv = ?, annual_turnover_cr = ?,
                years_experience = ?, past_supply_km = ?, rdso_approved = ?,
                iso_certified = ?, plant_location = ?, default_margin_pct = ?, updated_at = ?
            WHERE id = 1
            """,
            (
                str(merged.get("company_name") or "Apex Industrial Cables Ltd."),
                float(merged.get("max_voltage_kv") or 132.0),
                float(merged.get("annual_turnover_cr") or 850.0),
                int(merged.get("years_experience") or 18),
                float(merged.get("past_supply_km") or 4200.0),
                1 if merged.get("rdso_approved") else 0,
                1 if merged.get("iso_certified") else 0,
                str(merged.get("plant_location") or "India"),
                float(merged.get("default_margin_pct") or 22.0),
                datetime.utcnow().isoformat(),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_company_profile()


def list_certificates() -> list[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        rows = _q(conn, "SELECT * FROM certificate_vault ORDER BY max_voltage_kv DESC, standard_code").fetchall()
        today = datetime.utcnow().date()
        enriched = []
        for r in rows:
            d = _row_to_dict(r)
            try:
                exp = datetime.strptime(d["valid_until"][:10], "%Y-%m-%d").date()
                days_left = (exp - today).days
                if days_left < 0:
                    d["computed_status"] = "EXPIRED"
                elif days_left <= 90:
                    d["computed_status"] = "EXPIRING_SOON"
                else:
                    d["computed_status"] = "ACTIVE"
                d["days_remaining"] = days_left
            except Exception:
                d["computed_status"] = d.get("status", "ACTIVE")
                d["days_remaining"] = None
            enriched.append(d)
        return enriched
    finally:
        conn.close()


def upsert_certificate(cert: dict[str, Any]) -> dict[str, Any]:
    init_db()
    cert_id = cert.get("cert_id") or f"CERT_{uuid.uuid4().hex[:10].upper()}"
    conn = get_connection()
    try:
        _q(
            conn,
            """
            INSERT INTO certificate_vault (
                cert_id, cert_type, standard_code, title, issuing_body, certificate_no,
                valid_from, valid_until, max_voltage_kv, file_path, status, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(cert_id) DO UPDATE SET
                cert_type = excluded.cert_type,
                standard_code = excluded.standard_code,
                title = excluded.title,
                issuing_body = excluded.issuing_body,
                certificate_no = excluded.certificate_no,
                valid_from = excluded.valid_from,
                valid_until = excluded.valid_until,
                max_voltage_kv = excluded.max_voltage_kv,
                file_path = COALESCE(NULLIF(excluded.file_path, ''), certificate_vault.file_path),
                status = excluded.status
            """,
            (
                cert_id,
                str(cert.get("cert_type") or "BIS_LICENSE"),
                str(cert.get("standard_code") or "IS 7098-1"),
                str(cert.get("title") or "Compliance Certificate"),
                str(cert.get("issuing_body") or "BIS / CPRI"),
                str(cert.get("certificate_no") or "N/A"),
                str(cert.get("valid_from") or datetime.utcnow().strftime("%Y-%m-%d")),
                str(cert.get("valid_until") or "2028-12-31"),
                float(cert.get("max_voltage_kv") or 1.1),
                str(cert.get("file_path") or ""),
                str(cert.get("status") or "ACTIVE"),
                datetime.utcnow().isoformat(),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return next((c for c in list_certificates() if c["cert_id"] == cert_id), {})


def delete_certificate(cert_id: str) -> bool:
    init_db()
    conn = get_connection()
    try:
        cur = _q(conn, "DELETE FROM certificate_vault WHERE cert_id = ?", (cert_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# ── Users & Immutable Audit Logs (Option 8) ──────────────────────────────────

def get_user_by_email(email: str) -> Optional[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        row = _q(conn, "SELECT * FROM users WHERE LOWER(email) = LOWER(?)", (email.strip(),)).fetchone()
        return _row_to_dict(row) if row else None
    finally:
        conn.close()


def list_users() -> list[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        rows = _q(
            conn,
            "SELECT user_id, email, full_name, role, is_active, created_at FROM users ORDER BY role, email",
        ).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def record_audit_log(
    user_email: str,
    user_role: str,
    action: str,
    resource_type: str,
    resource_id: str = "",
    details: Optional[dict[str, Any]] = None,
) -> str:
    init_db()
    log_id = f"AUD_{uuid.uuid4().hex[:12]}"
    conn = get_connection()
    try:
        _q(
            conn,
            """
            INSERT INTO audit_logs (
                log_id, timestamp, user_email, user_role, action,
                resource_type, resource_id, details_json
            ) VALUES (?,?,?,?,?,?,?,?)
            """,
            (
                log_id,
                datetime.utcnow().isoformat(),
                user_email,
                user_role,
                action,
                resource_type,
                str(resource_id or ""),
                json.dumps(details or {}),
            ),
        )
        conn.commit()
        return log_id
    finally:
        conn.close()


def list_audit_logs(limit: int = 50, action: Optional[str] = None) -> list[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        if action:
            rows = _q(
                conn,
                "SELECT * FROM audit_logs WHERE action = ? ORDER BY timestamp DESC LIMIT ?",
                (action, limit),
            ).fetchall()
        else:
            rows = _q(
                conn,
                "SELECT * FROM audit_logs ORDER BY timestamp DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            d = _row_to_dict(r)
            d["details"] = json.loads(d.pop("details_json", "{}") or "{}")
            out.append(d)
        return out
    finally:
        conn.close()


# ── Standing Scheduler Run Telemetry (Option 2) ──────────────────────────────

def record_scheduler_run(
    trigger_type: str,
    portals: list[str],
    tenders_found: int,
    corrigenda_detected: int,
    status: str,
    error: str = "",
    started_at: Optional[str] = None,
) -> str:
    init_db()
    run_id = f"RUN_{uuid.uuid4().hex[:10]}"
    now = datetime.utcnow().isoformat()
    conn = get_connection()
    try:
        _q(
            conn,
            """
            INSERT INTO scheduler_runs (
                run_id, trigger_type, portals_json, tenders_found,
                corrigenda_detected, status, error, started_at, finished_at
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                run_id,
                trigger_type,
                json.dumps(portals),
                int(tenders_found),
                int(corrigenda_detected),
                status,
                error[:400],
                started_at or now,
                now,
            ),
        )
        conn.commit()
        return run_id
    finally:
        conn.close()


def list_scheduler_runs(limit: int = 15) -> list[dict[str, Any]]:
    init_db()
    conn = get_connection()
    try:
        rows = _q(
            conn,
            "SELECT * FROM scheduler_runs ORDER BY started_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            d = _row_to_dict(r)
            d["portals"] = json.loads(d.pop("portals_json", "[]") or "[]")
            out.append(d)
        return out
    finally:
        conn.close()
