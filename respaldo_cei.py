# ==============================================================================
# respaldo_cei.py — BÓVEDA INSTITUCIONAL DE RESPALDO Y CONTINUIDAD OPERATIVA
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# Estándar de Preservación Documental, Estadística y Auditoría SHA-256
# ==============================================================================
import hashlib
import io
import json
import os
import sys
import zipfile
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

try:
    import psycopg
except Exception:
    psycopg = None


CATALOGO_DOMINIOS_RESPALDO = {
    "folios_calificaciones": {
        "etiqueta": "📚 Folios, Lecciones y Boletín de Calificaciones (4 Habilidades)",
        "tabla": "lessons_folios",
        "archivo": "01_Folios_Lecciones_Boletin",
        "categoria": "Académico CEI",
    },
    "libros_rvoe_actas": {
        "etiqueta": "📘 Libros Oficiales de Registro y Actas Timbradas RVOE (SEC/SEP)",
        "tabla": "cei_rvoe_actas",
        "archivo": "02_Libros_Registro_Actas_RVOE",
        "categoria": "Control Escolar RVOE",
    },
    "expedientes_rvoe": {
        "etiqueta": "🗂️ Expedientes Digitales RVOE y Validación CURP RENAPO",
        "tabla": "cei_rvoe_expedientes",
        "archivo": "03_Expedientes_CURP_RVOE",
        "categoria": "Control Escolar RVOE",
    },
    "acuerdos_rvoe": {
        "etiqueta": "🏛️ Acuerdos RVOE y Planes de Estudio Autorizados",
        "tabla": "cei_rvoe_acuerdos",
        "archivo": "04_Acuerdos_Planes_RVOE",
        "categoria": "Control Escolar RVOE",
    },
    "pase_lista_asistencia": {
        "etiqueta": "📋 Pase de Lista Académico y Registro de Puntualidad",
        "tabla": "cei_asistencia_pase_lista",
        "archivo": "05_Pase_Lista_Asistencia",
        "categoria": "Control Escolar RVOE",
    },
    "padron_usuarios": {
        "etiqueta": "👥 Padrón General de Estudiantes, Docentes y Staff",
        "tabla": "users_padron",
        "archivo": "06_Padron_General_Usuarios",
        "categoria": "Administración",
    },
    "inscripciones_web": {
        "etiqueta": "📝 Solicitudes Oficiales de Inscripción Web / QR",
        "tabla": "inscripciones_web_cei",
        "archivo": "07_Inscripciones_Web_QR",
        "categoria": "Administración",
    },
    "plantilla_docente": {
        "etiqueta": "🧑‍🏫 Plantilla Docente y Perfiles Profesionales",
        "tabla": "teacher_profiles",
        "archivo": "08_Plantilla_Docente",
        "categoria": "Capital Humano",
    },
    "socios_afiliados": {
        "etiqueta": "🤝 Red de Socios Afiliados y Cartera de Comisiones",
        "tabla": "affiliates_padron",
        "archivo": "09_Socios_Afiliados",
        "categoria": "Finanzas y Afiliados",
    },
    "matriz_permisos": {
        "etiqueta": "🔐 Matriz de Seguridad y Permisos RBAC",
        "tabla": "permissions_matrix",
        "archivo": "10_Matriz_Permisos_RBAC",
        "categoria": "Gobernanza y Seguridad",
    },
}

PERIODOS_RESPALDO_DIAS = {
    "Manual (Solo bajo demanda)": 0,
    "Diario (Cada 24 horas)": 1,
    "Semanal (Cada 7 días)": 7,
    "Quincenal (Cada 15 días)": 15,
    "Mensual (Cada 30 días)": 30,
    "Trimestral (Cada 90 días)": 90,
}


def _open_backup_pg():
    """Reutiliza la conexión PostgreSQL activa de CEI."""
    for mod_name, fn_name in (
        ("ceigrammarly", "_open_legal_pg_conn"),
        ("__main__", "_open_legal_pg_conn"),
        ("legal_terms_manager", "_open_pg_conn"),
    ):
        try:
            mod_obj = sys.modules.get(mod_name)
            if mod_obj is None and mod_name == "legal_terms_manager":
                import legal_terms_manager as mod_obj
            fn_conn = getattr(mod_obj, fn_name, None) if mod_obj else None
            if callable(fn_conn):
                c_ok = fn_conn()
                if c_ok is not None:
                    return c_ok
        except Exception:
            pass

    if psycopg is None:
        return None

    candidatos = []

    def _scan(obj):
        if isinstance(obj, str):
            s = obj.strip()
            if s.startswith("postgres://") or s.startswith("postgresql://"):
                candidatos.append(s)
        elif hasattr(obj, "items"):
            for _, v in obj.items():
                _scan(v)

    try:
        _scan(st.secrets)
    except Exception:
        pass

    for db_url in dict.fromkeys(candidatos):
        try:
            c_str = db_url if "sslmode=" in db_url else (f"{db_url}&sslmode=require" if "?" in db_url else f"{db_url}?sslmode=require")
            return psycopg.connect(c_str, connect_timeout=8)
        except Exception:
            try:
                return psycopg.connect(db_url, connect_timeout=8)
            except Exception:
                continue
    return None


def _ensure_backup_config_table():
    """Crea la tabla de configuración de respaldos programados y bitácora de auditoría."""
    conn = _open_backup_pg()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_backup_config (
                        id INTEGER PRIMARY KEY DEFAULT 1,
                        periodo_etiqueta TEXT DEFAULT 'Semanal (Cada 7 días)',
                        dias_intervalo INTEGER DEFAULT 7,
                        auto_descarga_activa BOOLEAN DEFAULT TRUE,
                        dominios_json TEXT DEFAULT '[]',
                        last_backup_at TIMESTAMP WITH TIME ZONE,
                        last_backup_by TEXT DEFAULT '',
                        last_backup_sha256 TEXT DEFAULT '',
                        updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                    );
                """)
                cur.execute("""
                    INSERT INTO cei_backup_config (id, periodo_etiqueta, dias_intervalo, auto_descarga_activa, dominios_json)
                    VALUES (1, 'Semanal (Cada 7 días)', 7, TRUE, %s)
                    ON CONFLICT (id) DO NOTHING;
                """, (json.dumps(list(CATALOGO_DOMINIOS_RESPALDO.keys())),))
        return True
    except Exception:
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def cargar_config_respaldo_pg() -> dict:
    """Lee la programación de respaldo automático y los dominios seleccionados."""
    _ensure_backup_config_table()
    cfg = {
        "periodo_etiqueta": "Semanal (Cada 7 días)",
        "dias_intervalo": 7,
        "auto_descarga_activa": True,
        "dominios": list(CATALOGO_DOMINIOS_RESPALDO.keys()),
        "last_backup_at": None,
        "last_backup_by": "",
        "last_backup_sha256": "",
        "vencido": False,
        "proximo_respaldo_str": "Inmediato",
    }
    conn = _open_backup_pg()
    if not conn:
        return cfg
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT periodo_etiqueta, dias_intervalo, auto_descarga_activa,
                       dominios_json, last_backup_at, last_backup_by, last_backup_sha256
                FROM cei_backup_config
                WHERE id = 1;
            """)
            row = cur.fetchone()
            if row:
                p_etq, d_int, auto_on, dom_j, last_at, last_by, last_sha = row
                cfg["periodo_etiqueta"] = str(p_etq or "Semanal (Cada 7 días)")
                cfg["dias_intervalo"] = int(d_int or 0)
                cfg["auto_descarga_activa"] = bool(auto_on)
                try:
                    parsed_d = json.loads(dom_j or "[]")
                    if isinstance(parsed_d, list) and parsed_d:
                        cfg["dominios"] = [k for k in parsed_d if k in CATALOGO_DOMINIOS_RESPALDO]
                except Exception:
                    pass
                cfg["last_backup_at"] = last_at
                cfg["last_backup_by"] = str(last_by or "")
                cfg["last_backup_sha256"] = str(last_sha or "")

                ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
                if cfg["auto_descarga_activa"] and cfg["dias_intervalo"] > 0:
                    if last_at is None:
                        cfg["vencido"] = True
                        cfg["proximo_respaldo_str"] = "Pendiente hoy (Primer respaldo programado)"
                    else:
                        last_local = last_at.astimezone(ZoneInfo("America/Hermosillo")) if last_at.tzinfo else last_at.replace(tzinfo=ZoneInfo("America/Hermosillo"))
                        prox_dt = last_local + timedelta(days=cfg["dias_intervalo"])
                        cfg["proximo_respaldo_str"] = prox_dt.strftime("%Y-%m-%d %H:%M hrs")
                        cfg["vencido"] = (ahora_son >= prox_dt)
        return cfg
    except Exception:
        return cfg
    finally:
        try:
            conn.close()
        except Exception:
            pass
