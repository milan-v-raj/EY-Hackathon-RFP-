# setup_sql.py — Dual SQLite WAL / PostgreSQL Schema Initializer & Seed Loader
import logging
import sqlite3
from datetime import datetime
from pathlib import Path

from src.config import DATABASE_URL, PDFS_PATH, PRICING_DB_PATH, ROOT
from src.security import hash_password

logger = logging.getLogger(__name__)


def is_postgres() -> bool:
    return bool(DATABASE_URL and DATABASE_URL.lower().startswith(("postgres://", "postgresql://")))


def get_connection(db_path: str = PRICING_DB_PATH):
    if is_postgres():
        import psycopg2
        from psycopg2.extras import RealDictCursor

        conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
        return conn

    conn = sqlite3.connect(db_path, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _adapt_sql(sql: str) -> str:
    return sql.replace("?", "%s") if is_postgres() else sql


def _exec(cursor, sql: str, params=()):
    return cursor.execute(_adapt_sql(sql), params)


def _execmany(cursor, sql: str, rows):
    return cursor.executemany(_adapt_sql(sql), rows)


def _migrate_sqlite_columns(cursor) -> None:
    """Safely add new enterprise columns to existing tables without wiping rows."""
    cols = {r[1] for r in cursor.execute("PRAGMA table_info(bid_jobs)").fetchall()}
    migrations = [
        ("pqr_report_json", "TEXT DEFAULT '{}'"),
        ("commercial_params_json", "TEXT DEFAULT '{}'"),
        ("created_by", "TEXT DEFAULT 'system'"),
    ]
    for col, col_def in migrations:
        if col not in cols:
            cursor.execute(f"ALTER TABLE bid_jobs ADD COLUMN {col} {col_def}")

    tf_cols = {r[1] for r in cursor.execute("PRAGMA table_info(tender_feed)").fetchall()}
    if tf_cols and "lifecycle_status" not in tf_cols:
        cursor.execute("ALTER TABLE tender_feed ADD COLUMN lifecycle_status TEXT DEFAULT 'ACTIVE'")


def create_db(db_path: str = PRICING_DB_PATH, reset_catalog: bool = True) -> dict:
    conn = get_connection(db_path)
    cursor = conn.cursor()

    if is_postgres():
        pg_ddl = (ROOT / "src" / "pg_schema.sql").read_text(encoding="utf-8")
        cursor.execute(pg_ddl)
    else:
        if reset_catalog:
            cursor.execute("DROP TABLE IF EXISTS material_pricing")
            cursor.execute("DROP TABLE IF EXISTS service_pricing")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS material_pricing (
                sku_id              TEXT PRIMARY KEY,
                description         TEXT NOT NULL,
                unit_price          REAL NOT NULL,
                currency            TEXT DEFAULT 'INR',
                product_family      TEXT DEFAULT 'LT_POWER',
                voltage_kv          REAL DEFAULT 1.1,
                conductor_material  TEXT DEFAULT 'CU',
                formation_type      TEXT DEFAULT 'CORE',
                cores               INTEGER DEFAULT 1,
                cross_section_sqmm  REAL DEFAULT 4.0,
                insulation          TEXT DEFAULT 'PVC',
                armour_type         TEXT DEFAULT 'UNARMOURED',
                sheath_type         TEXT DEFAULT 'PVC',
                screening           TEXT DEFAULT 'NONE',
                standard_code       TEXT DEFAULT 'IS 694',
                metal_wt_kg_per_km  REAL DEFAULT 35.0,
                std_drum_m          INTEGER DEFAULT 500,
                hsn_code            TEXT DEFAULT '854449'
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS service_pricing (
                service_id       TEXT PRIMARY KEY,
                description      TEXT NOT NULL,
                cost             REAL NOT NULL,
                category         TEXT DEFAULT 'ACCEPTANCE_TEST',
                trigger_phrases  TEXT DEFAULT '',
                billing_basis    TEXT DEFAULT 'FLAT'
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS tender_feed (
                tender_id           TEXT PRIMARY KEY,
                ref_no              TEXT,
                title               TEXT NOT NULL,
                authority           TEXT,
                portal              TEXT,
                url                 TEXT,
                local_file_path     TEXT,
                deadline            TEXT,
                relevance_score     INTEGER DEFAULT 0,
                pqr_summary         TEXT DEFAULT '',
                corrigendum_note    TEXT DEFAULT '',
                source_type         TEXT DEFAULT 'PORTAL',
                lifecycle_status    TEXT DEFAULT 'ACTIVE',
                content_hash        TEXT DEFAULT '',
                discovered_at       TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS rejected_tenders (
                reject_id           TEXT PRIMARY KEY,
                portal              TEXT NOT NULL,
                title               TEXT NOT NULL,
                url                 TEXT DEFAULT '',
                rejection_reason    TEXT NOT NULL,
                relevance_score     INTEGER DEFAULT 0,
                rejected_at         TEXT NOT NULL
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS bid_jobs (
                job_id                  TEXT PRIMARY KEY,
                status                  TEXT NOT NULL,
                mode                    TEXT DEFAULT 'simulation',
                current_node            TEXT,
                progress_pct            INTEGER DEFAULT 0,
                rfp_data_json           TEXT DEFAULT '{}',
                selected_sku_json       TEXT DEFAULT '[]',
                final_quote_json        TEXT DEFAULT '{}',
                pqr_report_json         TEXT DEFAULT '{}',
                commercial_params_json  TEXT DEFAULT '{}',
                draft_response          TEXT DEFAULT '',
                technical_feedback      TEXT DEFAULT '',
                sku_overrides_json      TEXT DEFAULT '{}',
                needs_human_review      INTEGER DEFAULT 0,
                created_by              TEXT DEFAULT 'system',
                error                   TEXT,
                created_at              TEXT NOT NULL,
                completed_at            TEXT
            )
        """)
        _migrate_sqlite_columns(cursor)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS company_profile (
                id                  INTEGER PRIMARY KEY,
                company_name        TEXT NOT NULL,
                max_voltage_kv      REAL DEFAULT 132.0,
                annual_turnover_cr  REAL DEFAULT 850.0,
                years_experience    INTEGER DEFAULT 18,
                past_supply_km      REAL DEFAULT 4200.0,
                rdso_approved       INTEGER DEFAULT 1,
                iso_certified       INTEGER DEFAULT 1,
                plant_location      TEXT DEFAULT 'Bhiwadi & Vadodara Works, India',
                default_margin_pct  REAL DEFAULT 22.0,
                updated_at          TEXT
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS certificate_vault (
                cert_id             TEXT PRIMARY KEY,
                cert_type           TEXT NOT NULL,
                standard_code       TEXT NOT NULL,
                title               TEXT NOT NULL,
                issuing_body        TEXT NOT NULL,
                certificate_no      TEXT NOT NULL,
                valid_from          TEXT,
                valid_until         TEXT NOT NULL,
                max_voltage_kv      REAL DEFAULT 1.1,
                file_path           TEXT DEFAULT '',
                status              TEXT DEFAULT 'ACTIVE',
                created_at          TEXT
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id             TEXT PRIMARY KEY,
                email               TEXT UNIQUE NOT NULL,
                full_name           TEXT NOT NULL,
                role                TEXT NOT NULL,
                password_hash       TEXT NOT NULL,
                is_active           INTEGER DEFAULT 1,
                created_at          TEXT NOT NULL
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                log_id              TEXT PRIMARY KEY,
                timestamp           TEXT NOT NULL,
                user_email          TEXT NOT NULL,
                user_role           TEXT NOT NULL,
                action              TEXT NOT NULL,
                resource_type       TEXT NOT NULL,
                resource_id         TEXT DEFAULT '',
                details_json        TEXT DEFAULT '{}'
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS scheduler_runs (
                run_id              TEXT PRIMARY KEY,
                trigger_type        TEXT NOT NULL,
                portals_json        TEXT DEFAULT '[]',
                tenders_found       INTEGER DEFAULT 0,
                corrigenda_detected INTEGER DEFAULT 0,
                status              TEXT NOT NULL,
                error               TEXT DEFAULT '',
                started_at          TEXT NOT NULL,
                finished_at         TEXT
            )
        """)

    # ── Seed Parametric Cable PIM (88 Industrial SKUs) ───────────────────────
    materials = [
        ("WSFFDN...A1X507", "Standard Home Shield 0.5 sq.mm Single Core FR PVC Flexible Copper Wire (IS 694)", 12.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 0.5, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 4.4, 90, "854449"),
        ("WSFFDN...A1X757", "Standard Home Shield 0.75 sq.mm Single Core FR PVC Flexible Copper Wire (IS 694)", 16.50, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 0.75, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 6.7, 90, "854449"),
        ("WSFFDN...A11X07", "Standard Home Shield 1.0 sq.mm Single Core FR PVC Flexible Copper Wire (IS 694)", 22.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 1.0, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 8.9, 90, "854449"),
        ("WSFFDN...A11X57", "Standard Home Shield 1.5 sq.mm Single Core FR PVC Flexible Copper Wire (IS 694)", 32.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 1.5, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 13.3, 90, "854449"),
        ("WSFFDN...A12X57", "Standard Home Shield 2.5 sq.mm Single Core FR PVC Flexible Copper Wire (IS 694)", 48.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 2.5, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 22.2, 90, "854449"),
        ("WSFFDN...A14X07", "Standard Home Shield 4.0 sq.mm Single Core FR PVC Flexible Copper Wire (IS 694)", 72.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 4.0, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 35.6, 90, "854449"),
        ("WSFFDN...A16X07", "Standard Home Shield 6.0 sq.mm Single Core FR PVC Flexible Copper Wire (IS 694)", 105.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 6.0, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 53.4, 90, "854449"),
        ("WSFFDN...B1010",  "Standard 10 sq.mm Single Core FR PVC Copper Industrial Wire (IS 694)", 180.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 10.0, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 88.9, 100, "854449"),
        ("WSFFDN...B1016",  "Standard 16 sq.mm Single Core FR PVC Copper Industrial Wire (IS 694)", 275.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 16.0, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 142.2, 100, "854449"),
        ("WSFFDN...B1035",  "Standard 35 sq.mm Single Core FR PVC Copper Industrial Cable (IS 694)", 620.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 35.0, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 311.0, 500, "854449"),
        ("WSFFDN...B1050",  "Standard 50 sq.mm Single Core FR PVC Copper Industrial Cable (IS 694)", 890.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 50.0, "FR_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 444.5, 500, "854449"),
        ("FRLS_1C_4.0_CU",  "1.1kV 1 Core 4.0 sq.mm FRLS-H Low Smoke Copper Flexible Wire (IS 694)", 79.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 4.0, "FRLS_PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 35.6, 90, "854449"),
        ("LSZH_1C_4.0_CU",  "1.1kV 1 Core 4.0 sq.mm LSZH Halogen-Free Flame Retardant Copper Wire (IS 17048)", 92.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 4.0, "LSZH", "UNARMOURED", "NONE", "NONE", "IS 17048", 35.6, 90, "854449"),
        ("WSMFDSKB_2X5",   "Standard 2 Core 2.5 sq.mm Copper Round Flexible PVC Sheathed Cable (IS 694)", 110.00, "INR", "FLEXIBLE_MULTICORE", 1.1, "CU", "CORE", 2, 2.5, "PVC", "UNARMOURED", "PVC", "NONE", "IS 694", 44.5, 100, "854449"),
        ("WSMFDSKB_3X1.5", "Standard 3 Core 1.5 sq.mm Copper Round Flexible PVC Sheathed Cable (IS 694)", 105.00, "INR", "FLEXIBLE_MULTICORE", 1.1, "CU", "CORE", 3, 1.5, "PVC", "UNARMOURED", "PVC", "NONE", "IS 694", 40.0, 100, "854449"),
        ("WSMFDSKB_4X0",   "Standard 4 Core 4.0 sq.mm Copper Round Flexible PVC Sheathed Cable (IS 694)", 310.00, "INR", "FLEXIBLE_MULTICORE", 1.1, "CU", "CORE", 4, 4.0, "PVC", "UNARMOURED", "PVC", "NONE", "IS 694", 142.4, 100, "854449"),
        ("WSMFDSKB_4X10",  "Standard 4 Core 10 sq.mm Copper Round Flexible PVC Sheathed Cable (IS 694)", 850.00, "INR", "FLEXIBLE_MULTICORE", 1.1, "CU", "CORE", 4, 10.0, "PVC", "UNARMOURED", "PVC", "NONE", "IS 694", 355.6, 500, "854449"),
        ("WSMFDSKB_4X16",  "Standard 4 Core 16 sq.mm Copper Round Flexible PVC Insulated & Sheathed Industrial Cable (IS 694)", 1320.00, "INR", "FLEXIBLE_MULTICORE", 1.1, "CU", "CORE", 4, 16.0, "PVC", "UNARMOURED", "PVC", "NONE", "IS 694", 568.9, 500, "854449"),
        ("WSMFDSKB_4X25",  "Standard 4 Core 25 sq.mm Copper Round Flexible PVC Sheathed Industrial Cable (IS 694)", 2040.00, "INR", "FLEXIBLE_MULTICORE", 1.1, "CU", "CORE", 4, 25.0, "PVC", "UNARMOURED", "PVC", "NONE", "IS 694", 889.0, 500, "854449"),
        ("OC 010004xx", "Riyadh 1x1.5 sq.mm Solid Copper PVC Wire (450/750V IEC 60227)", 28.00, "INR", "HOUSE_WIRE", 0.75, "CU", "CORE", 1, 1.5, "PVC", "UNARMOURED", "NONE", "NONE", "IEC 60227", 13.3, 100, "854449"),
        ("OC 010006xx", "Riyadh 1x4.0 sq.mm Solid Copper PVC Wire (450/750V IEC 60227)", 68.00, "INR", "HOUSE_WIRE", 0.75, "CU", "CORE", 1, 4.0, "PVC", "UNARMOURED", "NONE", "NONE", "IEC 60227", 35.6, 100, "854449"),
        ("OC 010105xx", "Riyadh 1x2.5 sq.mm Stranded Copper PVC Wire (450/750V IEC 60227)", 45.00, "INR", "HOUSE_WIRE", 0.75, "CU", "CORE", 1, 2.5, "PVC", "UNARMOURED", "NONE", "NONE", "IEC 60227", 22.2, 100, "854449"),
        ("OC 010106xx", "Riyadh 1x4.0 sq.mm Stranded Copper PVC Wire (450/750V IEC 60227)", 70.00, "INR", "HOUSE_WIRE", 0.75, "CU", "CORE", 1, 4.0, "PVC", "UNARMOURED", "NONE", "NONE", "IEC 60227", 35.6, 100, "854449"),
        ("OC 010109xx", "Riyadh 1x16 sq.mm Stranded Copper PVC Wire (450/750V IEC 60227)", 260.00, "INR", "HOUSE_WIRE", 0.75, "CU", "CORE", 1, 16.0, "PVC", "UNARMOURED", "NONE", "NONE", "IEC 60227", 142.2, 100, "854449"),
        ("OC 010506xx", "Riyadh 1x4.0 sq.mm Flexible Conductor PVC Wire (450/750V IEC 60227)", 74.00, "INR", "HOUSE_WIRE", 0.75, "CU", "CORE", 1, 4.0, "PVC", "UNARMOURED", "NONE", "NONE", "IEC 60227", 35.6, 100, "854449"),
        ("OB 01002508", "Riyadh 2 Core 2.5 sq.mm Copper PVC Sheathed Cable (300/500V)", 115.00, "INR", "FLEXIBLE_MULTICORE", 0.5, "CU", "CORE", 2, 2.5, "PVC", "UNARMOURED", "PVC", "NONE", "IEC 60227", 44.5, 100, "854449"),
        ("OB 01003608", "Riyadh 3 Core 4.0 sq.mm Copper PVC Sheathed Cable (300/500V)", 240.00, "INR", "FLEXIBLE_MULTICORE", 0.5, "CU", "CORE", 3, 4.0, "PVC", "UNARMOURED", "PVC", "NONE", "IEC 60227", 106.7, 100, "854449"),
        ("OB 01004808", "Riyadh 4 Core 10 sq.mm Copper PVC Sheathed Cable (300/500V)", 900.00, "INR", "FLEXIBLE_MULTICORE", 0.5, "CU", "CORE", 4, 10.0, "PVC", "UNARMOURED", "PVC", "NONE", "IEC 60227", 355.6, 500, "854449"),
        ("OB 01005708", "Riyadh 5 Core 6.0 sq.mm Copper PVC Sheathed Cable (300/500V)", 650.00, "INR", "FLEXIBLE_MULTICORE", 0.5, "CU", "CORE", 5, 6.0, "PVC", "UNARMOURED", "PVC", "NONE", "IEC 60227", 266.7, 500, "854449"),
        ("THHN_14_AWG",  "Riyadh THHN/THWN 14 AWG (2.08 sq.mm) Copper Building Wire (600V UL 83)", 25.00, "INR", "HOUSE_WIRE", 0.6, "CU", "CORE", 1, 2.08, "PVC", "UNARMOURED", "NYLON", "NONE", "UL 83", 18.5, 150, "854449"),
        ("THHN_12_AWG",  "Riyadh THHN/THWN 12 AWG (3.31 sq.mm) Copper Building Wire (600V UL 83)", 38.00, "INR", "HOUSE_WIRE", 0.6, "CU", "CORE", 1, 3.31, "PVC", "UNARMOURED", "NYLON", "NONE", "UL 83", 29.4, 150, "854449"),
        ("THHN_1/0_AWG", "Riyadh THHN/THWN 1/0 AWG (53.5 sq.mm) Copper Feed Cable (600V UL 83)", 450.00, "INR", "LT_POWER", 0.6, "CU", "CORE", 1, 53.5, "PVC", "UNARMOURED", "NYLON", "NONE", "UL 83", 475.6, 300, "854449"),
        ("GENERIC_4SQMM", "Generic 1.1kV 1 Core 4.0 sq.mm Copper PVC Cable (IS 694)", 65.00, "INR", "HOUSE_WIRE", 1.1, "CU", "CORE", 1, 4.0, "PVC", "UNARMOURED", "NONE", "NONE", "IS 694", 35.6, 100, "854449"),
        ("LT_ARM_4C_16",     "1.1kV, 4 Core, 16 sq.mm, Aluminium, XLPE, Galvanized Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 220.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 4, 16.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 174.0, 1000, "854449"),
        ("LT_ARM_4C_16_CU",  "1.1kV, 4 Core, 16 sq.mm, Copper, XLPE, Steel Wire Armoured Cable (2XWY, IS 7098-1)", 1480.00, "INR", "LT_POWER", 1.1, "CU", "CORE", 4, 16.0, "XLPE", "GSW", "FRLS", "NONE", "IS 7098-1", 569.0, 1000, "854449"),
        ("LT_ARM_4C_25",     "1.1kV, 4 Core, 25 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 315.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 4, 25.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 272.0, 1000, "854449"),
        ("LT_ARM_4C_35",     "1.1kV, 4 Core, 35 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 420.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 4, 35.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 380.0, 1000, "854449"),
        ("LT_ARM_3C_50",     "1.1kV, 3 Core, 50 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 380.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 3, 50.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 408.0, 1000, "854449"),
        ("LT_ARM_3.5C_70",   "1.1kV, 3.5 Core, 70 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 560.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 4, 70.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 665.0, 1000, "854449"),
        ("LT_ARM_3C_95",     "1.1kV, 3 Core, 95 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 680.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 3, 95.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 775.0, 1000, "854449"),
        ("LT_ARM_3.5C_120",  "1.1kV, 3.5 Core, 120 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 940.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 4, 120.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 1140.0, 500, "854449"),
        ("LT_ARM_3C_185",    "1.1kV, 3 Core, 185 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 1200.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 3, 185.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 1510.0, 500, "854449"),
        ("LT_ARM_3.5C_240",  "1.1kV, 3.5 Core, 240 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 1780.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 4, 240.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 2280.0, 500, "854449"),
        ("LT_ARM_3.5C_300",  "1.1kV, 3.5 Core, 300 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 2210.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 4, 300.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 2850.0, 500, "854449"),
        ("LT_ARM_3.5C_400",  "1.1kV, 3.5 Core, 400 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-1)", 2890.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 4, 400.0, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 3800.0, 500, "854449"),
        ("LT_ARM_1C_630_AL", "1.1kV, 1 Core, 630 sq.mm, Aluminium, XLPE, Non-Magnetic Aluminium Wire Armoured (A2XWaY, IS 7098-1)", 1320.00, "INR", "LT_POWER", 1.1, "AL", "CORE", 1, 630.0, "XLPE", "AWA", "FRLS", "NONE", "IS 7098-1", 1710.0, 500, "854449"),
        ("HV_11KV_1C_70",    "11kV (E), 1 Core, 70 sq.mm, Aluminium, XLPE, Aluminium Wire Armoured Cable (A2XWaY, IS 7098-2)", 850.00, "INR", "HT_POWER", 11.0, "AL", "CORE", 1, 70.0, "XLPE", "AWA", "FRLS", "CU_TAPE", "IS 7098-2", 190.0, 500, "854460"),
        ("HV_11KV_1C_120",   "11kV (E), 1 Core, 120 sq.mm, Aluminium, XLPE, Aluminium Wire Armoured Cable (A2XWaY, IS 7098-2)", 1350.00, "INR", "HT_POWER", 11.0, "AL", "CORE", 1, 120.0, "XLPE", "AWA", "FRLS", "CU_TAPE", "IS 7098-2", 326.0, 500, "854460"),
        ("HV_11KV_1C_240",   "11kV (E), 1 Core, 240 sq.mm, Aluminium, XLPE, Aluminium Wire Armoured Cable (A2XWaY, IS 7098-2)", 2400.00, "INR", "HT_POWER", 11.0, "AL", "CORE", 1, 240.0, "XLPE", "AWA", "FRLS", "CU_TAPE", "IS 7098-2", 652.0, 500, "854460"),
        ("HV_11KV_1C_400",   "11kV (E), 1 Core, 400 sq.mm, Aluminium, XLPE, Aluminium Wire Armoured Cable (A2XWaY, IS 7098-2)", 3450.00, "INR", "HT_POWER", 11.0, "AL", "CORE", 1, 400.0, "XLPE", "AWA", "FRLS", "CU_TAPE", "IS 7098-2", 1088.0, 500, "854460"),
        ("HV_11KV_3C_95",    "11kV (E), 3 Core, 95 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-2)", 2800.00, "INR", "HT_POWER", 11.0, "AL", "CORE", 3, 95.0, "XLPE", "GSF", "FRLS", "CU_TAPE", "IS 7098-2", 775.0, 500, "854460"),
        ("HV_11KV_3C_185",   "11kV (E), 3 Core, 185 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-2)", 4500.00, "INR", "HT_POWER", 11.0, "AL", "CORE", 3, 185.0, "XLPE", "GSF", "FRLS", "CU_TAPE", "IS 7098-2", 1510.0, 500, "854460"),
        ("HV_11KV_3C_240",   "11kV (E), 3 Core, 240 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-2)", 5650.00, "INR", "HT_POWER", 11.0, "AL", "CORE", 3, 240.0, "XLPE", "GSF", "FRLS", "CU_TAPE", "IS 7098-2", 1958.0, 500, "854460"),
        ("HV_11KV_3C_300",   "11kV (E), 3 Core, 300 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-2)", 6800.00, "INR", "HT_POWER", 11.0, "AL", "CORE", 3, 300.0, "XLPE", "GSF", "FRLS", "CU_TAPE", "IS 7098-2", 2448.0, 500, "854460"),
        ("HV_11KV_3C_400",   "11kV (E), 3 Core, 400 sq.mm, Aluminium, XLPE, Steel Strip Armoured Cable (A2XFY, IS 7098-2)", 8900.00, "INR", "HT_POWER", 11.0, "AL", "CORE", 3, 400.0, "XLPE", "GSF", "FRLS", "CU_TAPE", "IS 7098-2", 3264.0, 500, "854460"),
        ("HV_11KV_3C_185_CU","11kV (E), 3 Core, 185 sq.mm, Copper, XLPE, Steel Strip Armoured Cable (2XFY, IS 7098-2)", 11800.00, "INR", "HT_POWER", 11.0, "CU", "CORE", 3, 185.0, "XLPE", "GSF", "FRLS", "CU_TAPE", "IS 7098-2", 4933.0, 500, "854460"),
        ("HV_33KV_1C_240",   "33kV (E), 1 Core, 240 sq.mm, Aluminium, XLPE, Non-Magnetic Aluminium Wire Armoured (A2XWaY, IS 7098-2)", 4500.00, "INR", "HT_POWER", 33.0, "AL", "CORE", 1, 240.0, "XLPE", "AWA", "FRLS", "CU_TAPE", "IS 7098-2", 652.0, 500, "854460"),
        ("HV_33KV_1C_400",   "33kV (E), 1 Core, 400 sq.mm, Aluminium, XLPE, Non-Magnetic Aluminium Wire Armoured (A2XWaY, IS 7098-2)", 7200.00, "INR", "HT_POWER", 33.0, "AL", "CORE", 1, 400.0, "XLPE", "AWA", "FRLS", "CU_TAPE", "IS 7098-2", 1088.0, 500, "854460"),
        ("HV_33KV_1C_630",   "33kV (E), 1 Core, 630 sq.mm, Aluminium, XLPE, Non-Magnetic Aluminium Wire Armoured (A2XWaY, IS 7098-2)", 10200.00, "INR", "HT_POWER", 33.0, "AL", "CORE", 1, 630.0, "XLPE", "AWA", "FRLS", "CU_TAPE", "IS 7098-2", 1714.0, 500, "854460"),
        ("HV_33KV_1C_630_CU","33kV (E), 1 Core, 630 sq.mm, Copper, XLPE, Non-Magnetic Aluminium Wire Armoured (2XWaY, IS 7098-2)", 21500.00, "INR", "HT_POWER", 33.0, "CU", "CORE", 1, 630.0, "XLPE", "AWA", "FRLS", "CU_WIRE", "IS 7098-2", 5600.0, 500, "854460"),
        ("HV_33KV_3C_120",   "33kV (E), 3 Core, 120 sq.mm, Aluminium, XLPE, Steel Wire Armoured Cable (A2XWY, IS 7098-2)", 9500.00, "INR", "HT_POWER", 33.0, "AL", "CORE", 3, 120.0, "XLPE", "GSW", "FRLS", "CU_TAPE", "IS 7098-2", 979.0, 500, "854460"),
        ("HV_33KV_3C_240",   "33kV (E), 3 Core, 240 sq.mm, Aluminium, XLPE, Steel Wire Armoured Cable (A2XWY, IS 7098-2)", 15500.00, "INR", "HT_POWER", 33.0, "AL", "CORE", 3, 240.0, "XLPE", "GSW", "FRLS", "CU_TAPE", "IS 7098-2", 1958.0, 500, "854460"),
        ("HV_33KV_3C_300",   "33kV (E), 3 Core, 300 sq.mm, Aluminium, XLPE, Steel Wire Armoured Cable (A2XWY, IS 7098-2)", 18600.00, "INR", "HT_POWER", 33.0, "AL", "CORE", 3, 300.0, "XLPE", "GSW", "FRLS", "CU_TAPE", "IS 7098-2", 2448.0, 500, "854460"),
        ("HV_33KV_3C_400",   "33kV (E), 3 Core, 400 sq.mm, Aluminium, XLPE, Steel Wire Armoured, OFC Embedded (A2XWY, IS 7098-2)", 22000.00, "INR", "HT_POWER", 33.0, "AL", "CORE", 3, 400.0, "XLPE", "GSW", "FRLS", "CU_TAPE", "IS 7098-2", 3264.0, 500, "854460"),
        ("EHV_66KV_1C_400",     "66kV, 1 Core, 400 sq.mm, Aluminium, XLPE, Corrugated Al Sheath / AWA EHV Cable (IS 7098-3)", 18000.00, "INR", "EHV_POWER", 66.0, "AL", "CORE", 1, 400.0, "XLPE", "AWA", "HDPE", "CU_WIRE", "IS 7098-3", 1088.0, 500, "854460"),
        ("EHV_66KV_1C_630_AL",  "66kV, 1 Core, 630 sq.mm, Aluminium, XLPE, Corrugated Al Sheath / AWA EHV Cable (IEC 60840)", 23800.00, "INR", "EHV_POWER", 66.0, "AL", "CORE", 1, 630.0, "XLPE", "AWA", "HDPE", "CU_WIRE", "IEC 60840", 1714.0, 500, "854460"),
        ("EHV_66KV_1C_1000_AL", "66kV, 1 Core, 1000 sq.mm, Aluminium, XLPE, Corrugated Al Sheath, HDPE Outer Sheath EHV Cable (IEC 60840)", 31500.00, "INR", "EHV_POWER", 66.0, "AL", "CORE", 1, 1000.0, "XLPE", "AWA", "HDPE", "CU_WIRE", "IEC 60840", 2720.0, 500, "854460"),
        ("EHV_66KV_1C_1000_CU", "66kV, 1 Core, 1000 sq.mm, Copper, XLPE, Corrugated Seamless Al Sheath, HDPE Outer Sheath EHV Cable (IEC 60840)", 54200.00, "INR", "EHV_POWER", 66.0, "CU", "CORE", 1, 1000.0, "XLPE", "AWA", "HDPE", "CU_WIRE", "IEC 60840", 8890.0, 500, "854460"),
        ("EHV_132KV_1C_630",    "132kV, 1 Core, 630 sq.mm, Copper, XLPE, Corrugated Al Sheath EHV Cable (IEC 60840)", 42000.00, "INR", "EHV_POWER", 132.0, "CU", "CORE", 1, 630.0, "XLPE", "AWA", "HDPE", "CU_WIRE", "IEC 60840", 5600.0, 500, "854460"),
        ("EHV_132KV_1C_1000_CU","132kV, 1 Core, 1000 sq.mm, Copper, XLPE, Corrugated Al Sheath, HDPE Sheath EHV Cable (IEC 60840)", 64800.00, "INR", "EHV_POWER", 132.0, "CU", "CORE", 1, 1000.0, "XLPE", "AWA", "HDPE", "CU_WIRE", "IEC 60840", 8890.0, 500, "854460"),
        ("CTRL_7C_1.5_CU",   "1.1kV, 7 Core, 1.5 sq.mm Copper Control Cable, XLPE Insulated, Steel Wire Armoured (2XWY, IS 7098-1)", 265.00, "INR", "CONTROL", 1.1, "CU", "CORE", 7, 1.5, "XLPE", "GSW", "FRLS", "NONE", "IS 7098-1", 93.3, 1000, "854449"),
        ("CTRL_12C_1.5_CU",  "1.1kV, 12 Core, 1.5 sq.mm Copper Control Cable, XLPE Insulated, Steel Wire Armoured (2XWY, IS 7098-1)", 430.00, "INR", "CONTROL", 1.1, "CU", "CORE", 12, 1.5, "XLPE", "GSW", "FRLS", "NONE", "IS 7098-1", 160.0, 1000, "854449"),
        ("CTRL_19C_1.5_CU",  "1.1kV, 19 Core, 1.5 sq.mm Copper Control Cable, XLPE Insulated, Steel Wire Armoured (2XWY, IS 7098-1)", 665.00, "INR", "CONTROL", 1.1, "CU", "CORE", 19, 1.5, "XLPE", "GSW", "FRLS", "NONE", "IS 7098-1", 253.3, 1000, "854449"),
        ("CTRL_12C_2.5_CU",  "1.1kV, 12 Core, 2.5 sq.mm Copper Control Cable, XLPE Insulated, Steel Strip Armoured (2XFY, IS 7098-1)", 690.00, "INR", "CONTROL", 1.1, "CU", "CORE", 12, 2.5, "XLPE", "GSF", "FRLS", "NONE", "IS 7098-1", 266.7, 1000, "854449"),
        ("CTRL_25C_1.5_PVC", "1.1kV, 25 Core, 1.5 sq.mm Copper Control Cable, PVC Insulated, Armoured, Black PVC Sheath (IS 1554-1)", 890.00, "INR", "CONTROL", 1.1, "CU", "CORE", 25, 1.5, "PVC", "GSW", "PVC", "NONE", "IS 1554-1", 333.4, 500, "854449"),
        ("CTRL_25C_1.5_XLPE","1.1kV, 25 Core, 1.5 sq.mm Copper Control Cable, XLPE Insulated, Armoured, HDPE/FRLS Sheath (IS 7098-1)", 980.00, "INR", "CONTROL", 1.1, "CU", "CORE", 25, 1.5, "XLPE", "GSW", "HDPE", "NONE", "IS 7098-1", 333.4, 500, "854449"),
        ("RDSO_SIG_12C_1.5", "1.1kV, 12 Core, 1.5 sq.mm Railway Signalling Underground Copper Cable (RDSO/SPN/TC/20)", 510.00, "INR", "CONTROL", 1.1, "CU", "CORE", 12, 1.5, "PVC", "GSF", "PVC", "NONE", "RDSO/SPN/TC/20", 160.0, 1000, "854449"),
        ("INST_4P_1.0_IND",  "300/500V, 4 Pair, 1.0 sq.mm Tinned Copper Instrumentation Cable, PE Insulated, Ind & Overall Screened, Armoured (BS EN 50288-7)", 340.00, "INR", "INSTRUMENTATION", 0.5, "TINNED_CU", "PAIR", 4, 1.0, "PE", "GSW", "FRLS", "IND_OVERALL_AL_MYLAR", "BS EN 50288-7", 71.1, 1000, "854449"),
        ("INST_8P_1.0_IND",  "300/500V, 8 Pair, 1.0 sq.mm Tinned Copper Instrumentation Cable, PE Insulated, Ind & Overall Screened, Armoured (BS EN 50288-7)", 620.00, "INR", "INSTRUMENTATION", 0.5, "TINNED_CU", "PAIR", 8, 1.0, "PE", "GSW", "FRLS", "IND_OVERALL_AL_MYLAR", "BS EN 50288-7", 142.2, 1000, "854449"),
        ("INST_12P_0.5_ARM", "300/500V, 12 Pair, 0.5 sq.mm ATC Instrumentation Cable, PVC Insulated, Overall Screened, Armoured (BS 5308)", 520.00, "INR", "INSTRUMENTATION", 0.5, "TINNED_CU", "PAIR", 12, 0.5, "PVC", "GSW", "FRLS", "OVERALL_AL_MYLAR", "BS 5308", 106.7, 500, "854449"),
        ("INST_12P_1.0_PE",  "300/500V, 12 Pair, 1.0 sq.mm ATC Instrumentation Cable, PE Insulated, Ind & Overall Screened, Armoured (BS EN 50288-7)", 910.00, "INR", "INSTRUMENTATION", 0.5, "TINNED_CU", "PAIR", 12, 1.0, "PE", "GSW", "FRLS", "IND_OVERALL_AL_MYLAR", "BS EN 50288-7", 213.4, 500, "854449"),
        ("INST_18P_0.5_ARM", "300/500V, 18 Pair, 0.5 sq.mm ATC Instrumentation Cable, PVC Insulated, Overall Screened, Armoured (BS 5308)", 780.00, "INR", "INSTRUMENTATION", 0.5, "TINNED_CU", "PAIR", 18, 0.5, "PVC", "GSW", "FRLS", "OVERALL_AL_MYLAR", "BS 5308", 160.0, 500, "854449"),
        ("INST_18P_0.5_PE",  "300/500V, 18 Pair, 0.5 sq.mm ATC Instrumentation Cable, PE Insulated, Ind & Overall Screened, Armoured (BS EN 50288-7)", 890.00, "INR", "INSTRUMENTATION", 0.5, "TINNED_CU", "PAIR", 18, 0.5, "PE", "GSW", "FRLS", "IND_OVERALL_AL_MYLAR", "BS EN 50288-7", 160.0, 500, "854449"),
        ("LAN_CAT6_ARM_STD",  "Cat6 STP Armoured LAN Cable, 4 Pair, 24 AWG (0.205 sq.mm) Solid Copper, Steel Wire Armoured (SWA), Outdoor", 85.00, "INR", "DATA_LAN", 0.3, "CU", "PAIR", 4, 0.205, "PE", "GSW", "HDPE", "STP", "TIA/EIA-568-C.2", 14.6, 305, "854449"),
        ("LAN_CAT6_23AWG_ECCS","Cat6A FTP Armoured LAN Cable, 4 Pair, 23 AWG (0.258 sq.mm) Solid Copper, Corrugated ECCS Tape Armoured, HDPE Outdoor", 108.00, "INR", "DATA_LAN", 0.3, "CU", "PAIR", 4, 0.258, "PE", "ECCS", "HDPE", "STP", "TIA/EIA-568-C.2", 18.4, 305, "854449"),
        ("EQ_PTFE_19_STR",    "PTFE Insulated Equipment Hook-up Wire, Silver Plated Copper, 19 Strand (1.0 sq.mm), 600V MIL-W-16878 / JSS 51034", 45.00, "INR", "SPECIALTY", 0.6, "SPC", "CORE", 1, 1.0, "PTFE", "UNARMOURED", "NONE", "NONE", "JSS 51034", 8.9, 100, "854449"),
        ("SOLAR_DC_1C_4.0",   "1.5kV DC Solar PV Cable, 1 Core, 4.0 sq.mm Tinned Copper, Electron-Beam Cross-Linked XLPO, UV Resistant (EN 50618)", 62.00, "INR", "SOLAR_DC", 1.5, "TINNED_CU", "CORE", 1, 4.0, "XLPO", "UNARMOURED", "XLPO", "NONE", "EN 50618", 35.6, 500, "854449"),
        ("SOLAR_DC_1C_6.0",   "1.5kV DC Solar PV Cable, 1 Core, 6.0 sq.mm Tinned Copper, Electron-Beam Cross-Linked XLPO, UV Resistant (EN 50618)", 89.00, "INR", "SOLAR_DC", 1.5, "TINNED_CU", "CORE", 1, 6.0, "XLPO", "UNARMOURED", "XLPO", "NONE", "EN 50618", 53.4, 500, "854449"),
    ]

    services = [
        ("TEST_HV_SPARK",     "High Voltage Spark / AC Withstand Routine Test (3.5kV)", 2500.00, "ROUTINE_TEST", "spark test,high voltage spark,hv test,high voltage test,voltage withstand", "FLAT"),
        ("TEST_RESISTANCE",   "Conductor DC Resistance Measurement Test (IS 8130)", 1500.00, "ROUTINE_TEST", "conductor resistance,dc resistance,resistance test", "FLAT"),
        ("TEST_FLAMMABILITY", "Flammability, Oxygen Index & Smoke Density Test (IS 10810 / IEC 60332)", 4500.00, "ACCEPTANCE_TEST", "flammability,is:10810,is 10810,iec 60332,smoke density,oxygen index,flame retardant test", "FLAT"),
        ("TEST_INSULATION",   "Insulation Resistance (IR) & Volume Resistivity Test", 1200.00, "ROUTINE_TEST", "insulation resistance,ir test,volume resistivity", "FLAT"),
        ("TEST_AGING",        "Thermal Aging & Hot-Set Elongation Test (7 Days Air Oven)", 8000.00, "ACCEPTANCE_TEST", "thermal aging,aging test,ageing test,hot set,air oven", "FLAT"),
        ("TEST_PARTIAL_DISC", "HV Partial Discharge & Tan-Delta Screening Test (HT/EHV)", 18000.00, "ACCEPTANCE_TEST", "partial discharge,tan delta,bending test,impulse withstand", "FLAT"),
        ("TEST_TYPE_CPRI",    "CPRI / ERDA Accredited Type Test Certificate Dossier Submission", 25000.00, "TYPE_TEST", "cpri,erda,type test,nabl accredited", "FLAT"),
        ("PKG_DRUM_WOOD",     "IS 10418 Seasoned Wooden Cable Drum Packaging", 3500.00, "PACKAGING", "wooden drum,cable drum,is 10418", "PER_DRUM"),
        ("PKG_DRUM_STEEL",    "Heavy-Duty Non-Returnable Flanged Steel Drum Packaging (HT/EHV)", 8500.00, "PACKAGING", "steel drum,non-returnable steel", "PER_DRUM"),
        ("LOGISTICS_LOCAL",   "Local Freight & Unloading (< 100 km)", 3500.00, "LOGISTICS", "local delivery,door delivery", "FLAT"),
        ("LOGISTICS_NATIONAL","FOR Destination National Freight & Transit Insurance", 15000.00, "LOGISTICS", "for destination,f.o.r,transit insurance,freight", "PER_TON"),
        ("CERT_TPI",          "Third-Party Pre-Dispatch Inspection (RITES / SGS / Bureau Veritas)", 12000.00, "CERTIFICATION", "third party inspection,tpi,rites inspection,pre-dispatch inspection,witness test", "FLAT"),
        ("CERT_BIS",          "BIS Conformity & Manufacturer QAP Dossier", 1500.00, "CERTIFICATION", "bis,isi mark,conformity certificate,qap", "FLAT"),
    ]

    _execmany(
        cursor,
        """INSERT INTO material_pricing (
            sku_id, description, unit_price, currency, product_family,
            voltage_kv, conductor_material, formation_type, cores, cross_section_sqmm,
            insulation, armour_type, sheath_type, screening, standard_code,
            metal_wt_kg_per_km, std_drum_m, hsn_code
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(sku_id) DO UPDATE SET
            description=excluded.description, unit_price=excluded.unit_price,
            voltage_kv=excluded.voltage_kv, conductor_material=excluded.conductor_material,
            cores=excluded.cores, cross_section_sqmm=excluded.cross_section_sqmm,
            insulation=excluded.insulation, armour_type=excluded.armour_type,
            standard_code=excluded.standard_code, metal_wt_kg_per_km=excluded.metal_wt_kg_per_km""",
        materials,
    )
    _execmany(
        cursor,
        """INSERT INTO service_pricing (
            service_id, description, cost, category, trigger_phrases, billing_basis
        ) VALUES (?,?,?,?,?,?)
        ON CONFLICT(service_id) DO UPDATE SET
            description=excluded.description, cost=excluded.cost,
            trigger_phrases=excluded.trigger_phrases, billing_basis=excluded.billing_basis""",
        services,
    )

    now_iso = datetime.utcnow().isoformat()

    # ── Seed Company Profile (Option 3) ──────────────────────────────────────
    _exec(
        cursor,
        """INSERT INTO company_profile (
            id, company_name, max_voltage_kv, annual_turnover_cr, years_experience,
            past_supply_km, rdso_approved, iso_certified, plant_location, default_margin_pct, updated_at
        ) VALUES (1, ?, 132.0, 850.0, 18, 4200.0, 1, 1, ?, 22.0, ?)
        ON CONFLICT(id) DO NOTHING""",
        ("Apex Industrial Cables & Conductors Ltd.", "Bhiwadi & Vadodara Works, India", now_iso),
    )

    # ── Seed Certificate Vault (Option 3) ────────────────────────────────────
    default_certs = [
        ("CERT_BIS_IS694",   "BIS_LICENSE",    "IS 694",         "BIS License for PVC Insulated Building & Flexible Cables (up to 1.1kV)", "Bureau of Indian Standards (BIS)", "CM/L-8400192814", "2024-04-01", "2028-03-31", 1.1, "", "ACTIVE", now_iso),
        ("CERT_BIS_IS1554",  "BIS_LICENSE",    "IS 1554-1",      "BIS License for PVC Insulated Heavy Duty Control & Power Cables (1.1kV)", "Bureau of Indian Standards (BIS)", "CM/L-8400219044", "2024-06-01", "2028-05-31", 1.1, "", "ACTIVE", now_iso),
        ("CERT_BIS_IS7098_1","BIS_LICENSE",    "IS 7098-1",      "BIS License for Cross-Linked Polyethylene (XLPE) LT Armoured Cables (1.1kV)", "Bureau of Indian Standards (BIS)", "CM/L-8400334912", "2024-01-01", "2027-12-31", 1.1, "", "ACTIVE", now_iso),
        ("CERT_CPRI_33KV",   "CPRI_TYPE_TEST", "IS 7098-2",      "CPRI Accredited Type Test Report — 33kV 3C x 400 sq.mm A2XWY XLPE Cable", "Central Power Research Institute (CPRI), Bengaluru", "CPRI/HV/2024/TT-4821", "2024-08-15", "2029-08-14", 33.0, "", "ACTIVE", now_iso),
        ("CERT_CPRI_66KV",   "CPRI_TYPE_TEST", "IEC 60840",      "CPRI / ERDA EHV Type Test Dossier — 66kV & 132kV 1C x 1000 sq.mm XLPE Cable", "CPRI & ERDA Joint EHV Lab", "ERDA/EHV/2025/0912", "2025-02-01", "2030-01-31", 132.0, "", "ACTIVE", now_iso),
        ("CERT_ISO_9001",    "ISO_QUALITY",    "ISO 9001:2015",  "ISO 9001:2015 & ISO 14001:2015 Integrated Quality Management Certificate", "TUV Rheinland India", "TUV-IND-QMS-99281", "2024-03-01", "2027-02-28", 132.0, "", "EXPIRING_SOON", now_iso),
        ("CERT_RDSO_SIG",    "RDSO_APPROVAL",  "RDSO/SPN/TC/20", "RDSO Approved Vendor List — Underground Railway Signalling & Quad Cables", "RDSO, Ministry of Railways, Lucknow", "RDSO/SIG/2024/V-318", "2024-07-01", "2027-06-30", 1.1, "", "ACTIVE", now_iso),
    ]
    _execmany(
        cursor,
        """INSERT INTO certificate_vault (
            cert_id, cert_type, standard_code, title, issuing_body, certificate_no,
            valid_from, valid_until, max_voltage_kv, file_path, status, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(cert_id) DO NOTHING""",
        default_certs,
    )

    # ── Seed Default RBAC Users (Option 8) ───────────────────────────────────
    default_users = [
        ("usr_admin", "admin@bidops.local",      "Priya Nair (Bid Director / Admin)",       "admin",      hash_password("admin123"), 1, now_iso),
        ("usr_sales", "sales@bidops.local",      "Rohan Mehta (Sales Coordinator)",         "sales",      hash_password("sales123"), 1, now_iso),
        ("usr_eng",   "engineer@bidops.local",   "Arjun Verma (Chief Cable Engineer)",      "engineer",   hash_password("eng123"),   1, now_iso),
        ("usr_comm",  "commercial@bidops.local", "Kavita Sharma (Commercial Pricing Head)", "commercial", hash_password("comm123"),  1, now_iso),
    ]
    _execmany(
        cursor,
        """INSERT INTO users (user_id, email, full_name, role, password_hash, is_active, created_at)
           VALUES (?,?,?,?,?,?,?)
           ON CONFLICT(email) DO NOTHING""",
        default_users,
    )

    # ── Seed Initial Local Sample NITs into Tender Inbox ─────────────────────
    _exec(cursor, "SELECT COUNT(*) AS cnt FROM tender_feed")
    row = cursor.fetchone()
    existing_feed = row["cnt"] if isinstance(row, dict) or hasattr(row, "keys") else row[0]
    if existing_feed == 0:
        seeds = [
            (
                "SEED_BSES_33KV",
                "BSES/NIT/33KV/2026-01",
                "BSES Rajdhani: Supply of 33kV 3C x 400 sq.mm XLPE Armoured Power Cables",
                "BSES Rajdhani Power Limited (BRPL)",
                "local_nit",
                "Local Sample: BSES_33KV_Power_Cable_NIT.pdf",
                str(Path(PDFS_PATH) / "BSES_33KV_Power_Cable_NIT.pdf"),
                "2026-12-30",
                9,
                "OEM with BIS IS 7098-2 license & CPRI Type Test within 5 years; Turnover >= 100 Cr",
                "",
                "LOCAL_SAMPLE",
            ),
            (
                "SEED_RITES_66KV",
                "RITES/RAIL/EHV-66KV/2026",
                "RITES Limited: Supply of 66kV 1C x 1000 sq.mm XLPE EHV Cable for Traction Substation",
                "RITES Limited (For Indian Railways)",
                "rites",
                "https://www.rites.com/Upload/Tender/TDDUDDA_pdf-2026-May-18-09-49-21.pdf",
                str(Path(PDFS_PATH) / "RITES_66KV_XLPE_Cable_NIT.pdf"),
                "2026-12-28",
                10,
                "EHV XLPE manufacturer with CCV line, ISO 9001 & IEC 60840 CPRI type test",
                "",
                "PORTAL_CACHED",
            ),
        ]
        for s in seeds:
            if Path(s[6]).exists():
                _exec(
                    cursor,
                    """INSERT INTO tender_feed (
                        tender_id, ref_no, title, authority, portal, url,
                        local_file_path, deadline, relevance_score, pqr_summary,
                        corrigendum_note, source_type
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(tender_id) DO NOTHING""",
                    s,
                )

    conn.commit()
    _exec(cursor, "SELECT COUNT(*) AS cnt FROM material_pricing")
    mat_row = cursor.fetchone()
    _exec(cursor, "SELECT COUNT(*) AS cnt FROM service_pricing")
    svc_row = cursor.fetchone()
    conn.close()
    mat_count = mat_row["cnt"] if isinstance(mat_row, dict) or hasattr(mat_row, "keys") else mat_row[0]
    svc_count = svc_row["cnt"] if isinstance(svc_row, dict) or hasattr(svc_row, "keys") else svc_row[0]
    return {"materials": mat_count, "services": svc_count}


def ensure_db_initialized(db_path: str = PRICING_DB_PATH) -> None:
    if is_postgres():
        create_db(db_path=db_path, reset_catalog=False)
        return

    conn = get_connection(db_path)
    try:
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        required = {
            "material_pricing", "service_pricing", "tender_feed", "rejected_tenders", "bid_jobs",
            "company_profile", "certificate_vault", "users", "audit_logs", "scheduler_runs",
        }
        needs_init = not required.issubset(tables)
        if not needs_init:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(bid_jobs)").fetchall()}
            tf_cols = {r[1] for r in conn.execute("PRAGMA table_info(tender_feed)").fetchall()}
            if "pqr_report_json" not in cols or "commercial_params_json" not in cols or "lifecycle_status" not in tf_cols:
                needs_init = True
    finally:
        conn.close()

    if needs_init:
        create_db(db_path=db_path, reset_catalog=False)


if __name__ == "__main__":
    stats = create_db()
    backend_name = "PostgreSQL + pgvector" if is_postgres() else "SQLite WAL"
    print(
        f"[{backend_name}] Enterprise DB initialized: "
        f"{stats['materials']} Parametric Cable SKUs, {stats['services']} Services, "
        f"Company Vault, RBAC Users & Audit Logs ready."
    )
