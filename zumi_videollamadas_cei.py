# ==============================================================================
# zumi_videollamadas_cei.py — ZUMI: PLATAFORMA OFICIAL DE VIDEOLLAMADAS CEI
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# WebRTC HD Multi-Usuario • Compartir Pantalla • Asistencia Automática • Salas CEFR
# ==============================================================================
import hashlib
import html as html_lib
import re
import sys
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo
import time
import json
import os 
 
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
import warnings
warnings.filterwarnings("ignore", message=".*st.components.v1.html.*")

try: 
    import psycopg
except Exception:
    psycopg = None
 

def _get_zumi_urls_from_secrets() -> tuple[str, str]:
    """Devuelve las URLs oficiales completas de ZUMI (Web y APK) validando que no sean dominios raíz genéricos."""
    web_default = "https://streamlit.app"
    apk_default = "https://github.com"

    flat_s = {}
    def _scan_s(obj):
        if hasattr(obj, "items"):
            for k, v in obj.items():
                if isinstance(v, (str, int, float)):
                    flat_s[str(k).strip().upper()] = str(v).strip()
                _scan_s(v)
 
    try:
        _scan_s(st.secrets)
    except Exception:
        pass

    s_web = flat_s.get("ZUMI_APP_URL", "").rstrip("/")
    web_url = s_web if (s_web.startswith("http") and "videollamadaceizumi" in s_web) else web_default

    s_apk = flat_s.get("ZUMI_APK_URL", "")
    apk_url = s_apk if (s_apk.startswith("http") and s_apk.endswith(".apk")) else apk_default

    return web_url, apk_url



def _open_zumi_pg():
    """Reutiliza o abre conexión PostgreSQL institucional desde cualquier nivel de st.secrets."""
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

    flat_secrets = {}
    urls_candidatas = []

    def _flatten(obj):
        if isinstance(obj, str):
            s = obj.strip()
            if s.startswith("postgres://") or s.startswith("postgresql://"):
                urls_candidatas.append(s)
        elif hasattr(obj, "items"):
            for k, v in obj.items():
                if isinstance(v, (str, int, float)):
                    flat_secrets[str(k).strip().upper()] = str(v).strip()
                _flatten(v)

    try:
        _flatten(st.secrets)
    except Exception:
        pass

    pg_h = flat_secrets.get("PG_HOST") or flat_secrets.get("SUPABASE_DB_HOST") or ""
    pg_p = int(flat_secrets.get("PG_PORT") or 6543)
    pg_d = flat_secrets.get("PG_DBNAME") or flat_secrets.get("PG_DATABASE") or "postgres"
    pg_u = flat_secrets.get("PG_USER") or flat_secrets.get("SUPABASE_DB_USER") or ""
    pg_w = flat_secrets.get("PG_PASSWORD") or flat_secrets.get("SUPABASE_DB_PASSWORD") or ""

    if pg_h and pg_u and pg_w:
        for ssl_opt in ("require", "prefer"):
            try:
                return psycopg.connect(
                    host=pg_h, port=pg_p, dbname=pg_d, user=pg_u, password=pg_w,
                    sslmode=ssl_opt, connect_timeout=8
                )
            except Exception:
                continue

    for db_url in dict.fromkeys(urls_candidatas):
        for ssl_opt in ("require", "prefer", None):
            try:
                if ssl_opt and "sslmode=" not in db_url:
                    sep = "&" if "?" in db_url else "?"
                    c_str = f"{db_url}{sep}sslmode={ssl_opt}"
                else:
                    c_str = db_url
                return psycopg.connect(c_str, connect_timeout=8)
            except Exception:
                continue
    return None



def ensure_zumi_schema():
    """Crea las tablas institucionales de salas y asistencia en vivo de ZUMI."""
    conn = _open_zumi_pg()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_zumi_salas (
                        id SERIAL PRIMARY KEY,
                        codigo_sala TEXT UNIQUE NOT NULL,
                        titulo_clase TEXT NOT NULL,
                        nivel_cefr TEXT DEFAULT 'B1',
                        docente_anfitrion TEXT NOT NULL,
                        horario_programado TEXT DEFAULT '',
                        estatus_sala TEXT DEFAULT 'ACTIVA',
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                    );
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_zumi_asistencias (
                        id SERIAL PRIMARY KEY,
                        codigo_sala TEXT NOT NULL,
                        usuario_participante TEXT NOT NULL,
                        rol_participante TEXT DEFAULT 'Estudiante',
                        fecha_sonora DATE NOT NULL,
                        hora_ingreso TIME NOT NULL,
                        huella_sha256 TEXT NOT NULL,
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                    );
                """)
        return True
    except Exception:
        return False
    finally:
        try:
            conn.close()
        except Exception:
            pass


def registrar_ingreso_zumi_pg(codigo_sala: str, usuario: str, rol: str = "Estudiante"):
    """Registra criptográficamente el ingreso del participante a la sala ZUMI y sincroniza asistencia."""
    ensure_zumi_schema()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    fecha_s = ahora_son.date()
    hora_s = ahora_son.time().replace(microsecond=0)
    huella = hashlib.sha256(
        f"ZUMI|{codigo_sala}|{usuario}|{fecha_s}|{hora_s}".encode("utf-8")
    ).hexdigest()

    conn = _open_zumi_pg()
    if conn:
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        SELECT id FROM cei_zumi_asistencias
                        WHERE codigo_sala = %s
                          AND LOWER(TRIM(usuario_participante)) = LOWER(TRIM(%s))
                          AND fecha_sonora = %s
                        LIMIT 1;
                    """, (codigo_sala, usuario, fecha_s))
                    if not cur.fetchone():
                        cur.execute("""
                            INSERT INTO cei_zumi_asistencias (
                                codigo_sala, usuario_participante, rol_participante,
                                fecha_sonora, hora_ingreso, huella_sha256
                            )
                            VALUES (%s, %s, %s, %s, %s, %s);
                        """, (codigo_sala, usuario, rol, fecha_s, hora_s, huella))
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    # Sincronizar también con el motor de asistencia automática curricular
    try:
        from asistencia_automatica_cei import registrar_latido_permanencia_cei
        registrar_latido_permanencia_cei(usuario)
    except Exception:
        pass


def crear_sala_zumi_pg(
    titulo_clase: str,
    nivel_cefr: str,
    docente_anfitrion: str,
    horario_programado: str = "",
) -> str:
    """Genera y guarda una sala institucional ZUMI única."""
    ensure_zumi_schema()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    slug = re.sub(r"[^A-Z0-9]+", "", titulo_clase.upper())[:10] or "CLASE"
    suf = hashlib.sha256(f"{titulo_clase}|{docente_anfitrion}|{ahora_son.isoformat()}".encode("utf-8")).hexdigest()[:6].upper()
    codigo_sala = f"CEI-ZUMI-{nivel_cefr.upper()}-{slug}-{suf}"

    conn = _open_zumi_pg()
    if conn:
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO cei_zumi_salas (
                            codigo_sala, titulo_clase, nivel_cefr,
                            docente_anfitrion, horario_programado, estatus_sala
                        )
                        VALUES (%s, %s, %s, %s, %s, 'ACTIVA')
                        ON CONFLICT (codigo_sala) DO NOTHING;
                    """, (codigo_sala, titulo_clase.strip(), nivel_cefr, docente_anfitrion, horario_programado))
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass
    return codigo_sala


def _sync_zumi_signals_pg(codigo_sala: str, peer_id: str, nombre: str, is_host: bool, outbox_json: str = "") -> list[dict]:
    """Intercambia señales WebRTC (Offer/Answer/ICE/Chat) directamente en Supabase PostgreSQL."""
    conn = _open_zumi_pg()
    if not conn:
        return []
    mensajes_entrantes = []
    try:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS cei_zumi_signals (
                    id BIGSERIAL PRIMARY KEY,
                    codigo_sala TEXT NOT NULL,
                    sender_id TEXT NOT NULL,
                    target_id TEXT DEFAULT '',
                    payload_json TEXT NOT NULL,
                    created_at TIMESTAMPTZ DEFAULT NOW()
                );
            """)
            # Limpiar señales viejas (> 2 minutos) para mantener la tabla ultrarrápida
            cur.execute("DELETE FROM cei_zumi_signals WHERE created_at < NOW() - INTERVAL '2 minutes';")

            if outbox_json:
                try:
                    lista_envio = json.loads(outbox_json)
                    if isinstance(lista_envio, list):
                        for item in lista_envio:
                            t_id = str(item.get("to") or "")
                            cur.execute(
                                "INSERT INTO cei_zumi_signals (codigo_sala, sender_id, target_id, payload_json) VALUES (%s, %s, %s, %s);",
                                (codigo_sala, peer_id, t_id, json.dumps(item)),
                            )
                except Exception:
                    pass

            cur.execute("""
                SELECT id, payload_json
                FROM cei_zumi_signals
                WHERE codigo_sala = %s
                  AND sender_id <> %s
                  AND (target_id = '' OR target_id = %s)
                ORDER BY id ASC
                LIMIT 60;
            """, (codigo_sala, peer_id, peer_id))
            for r_id, p_txt in cur.fetchall():
                try:
                    d_msg = json.loads(p_txt)
                    d_msg["_sig_id"] = r_id
                    mensajes_entrantes.append(d_msg)
                except Exception:
                    pass
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return mensajes_entrantes


def _obtener_ice_servers_cloudflare() -> list[dict]:
    """Solicita credenciales TURN efímeras (1 TB gratis/mes) a Cloudflare Realtime TURN."""
    base_stun = [
        {"urls": "stun:" + "https://google.com"},
        {"urls": "stun:" + "https://cloudflare.com"},
    ]
    key_id = ""
    api_token = ""
    try:
        def _find_cf(obj):
            nonlocal key_id, api_token
            if hasattr(obj, "items"):
                for k, v in obj.items():
                    ku = str(k).strip().upper()
                    vs = str(v).strip() if isinstance(v, (str, int, float)) else ""
                    if ku == "CF_TURN_KEY_ID" and vs:
                        key_id = vs
                    elif ku == "CF_TURN_API_TOKEN" and vs:
                        api_token = vs
                    _find_cf(v)
        _find_cf(st.secrets)
    except Exception:
        pass

    if not key_id or not api_token:
        return base_stun

    try:
        import urllib.request
        url_cf = f"https://cloudflare.com{key_id}/credentials/generate-ice-servers"
        req = urllib.request.Request(
            url_cf,
            data=json.dumps({"ttl": 86400}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {api_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            ice_srv = data.get("iceServers")
            srv_list = ice_srv if isinstance(ice_srv, list) else ([ice_srv] if isinstance(ice_srv, dict) else [])
            clean_srvs = []
            for item in srv_list:
                if not isinstance(item, dict):
                    continue
                urls_raw = item.get("urls") or []
                if isinstance(urls_raw, str):
                    urls_raw = [urls_raw]
                # Filtrar puerto :53 porque Chrome y Safari lo bloquean (ERR_UNSAFE_PORT)
                urls_ok = [u for u in urls_raw if ":53?" not in u and not u.endswith(":53")]
                if urls_ok:
                    nuevo_item = dict(item)
                    nuevo_item["urls"] = urls_ok
                    clean_srvs.append(nuevo_item)
            if clean_srvs:
                return base_stun + clean_srvs
    except Exception:
        pass
    return base_stun
def _zumi_pg_bridge_sync(sala_clean: str, my_peer_id: str, outbox_json: str, last_id: int):
    """Puente servidor-a-servidor entre el navegador y PostgreSQL (100% inmune a bloqueos móviles)."""
    conn = _open_zumi_pg()
    if conn is None:
        return [], last_id, "⚠️ Sin conexión PG"
    rows_out = []
    max_id = last_id
    try:
        try:
            conn.rollback()
        except Exception:
            pass
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS cei_zumi_signals (
                    id BIGSERIAL PRIMARY KEY,
                    codigo_sala TEXT NOT NULL,
                    sender_id TEXT NOT NULL,
                    target_id TEXT DEFAULT '',
                    payload_json TEXT NOT NULL,
                    created_at TIMESTAMPTZ DEFAULT NOW()
                )
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_cei_zumi_sig_sala_id ON cei_zumi_signals (codigo_sala, id);"
            )
            if outbox_json:
                try:
                    pkts = json.loads(outbox_json)
                    if isinstance(pkts, list):
                        batch = [
                            (sala_clean, my_peer_id, str(p.get("to") or ""), json.dumps(p))
                            for p in pkts[-25:]
                            if isinstance(p, dict)
                        ]
                        if batch:
                            cur.executemany(
                                """
                                INSERT INTO cei_zumi_signals (codigo_sala, sender_id, target_id, payload_json)
                                VALUES (%s, %s, %s, %s)
                                """,
                                batch,
                            )
                except Exception:
                    pass

            if last_id <= 0:
                cur.execute(
                    """
                    SELECT id, sender_id, target_id, payload_json
                    FROM cei_zumi_signals
                    WHERE codigo_sala = %s
                      AND created_at >= NOW() - INTERVAL '30 seconds'
                    ORDER BY id ASC LIMIT 80
                    """,
                    (sala_clean,),
                )
            else:
                cur.execute(
                    """
                    SELECT id, sender_id, target_id, payload_json
                    FROM cei_zumi_signals
                    WHERE codigo_sala = %s AND id > %s
                    ORDER BY id ASC LIMIT 80
                    """,
                    (sala_clean, last_id),
                )
            for rid, sid, tid, pjson in cur.fetchall():
                if rid > max_id:
                    max_id = rid
                if sid == my_peer_id:
                    continue
                if tid and tid != my_peer_id:
                    continue
                rows_out.append({"id": rid, "json": pjson})
        conn.commit()
        return rows_out, max_id, "🟢 Puente CEI Activo"
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        return [], last_id, f"⚠️ PG: {str(exc)[:30]}"
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _cargar_lecciones_para_zumi_stage(usuario_filtro: str = "") -> list:
    """Carga los folios con su texto completo para Mac y dispositivo móvil."""
    salida = []
    vistas = set()

    txt_activa = str(st.session_state.get("generated_text") or "").strip()
    if txt_activa:
        fol_act = str(
            st.session_state.get("current_folio")
            or st.session_state.get("current_lesson_folio")
            or st.session_state.get("selected_folio")
            or "ACTIVA"
        ).strip()
        top_act = str(
            st.session_state.get("grammar_topic")
            or st.session_state.get("selected_grammar_topic")
            or st.session_state.get("selected_cefr")
            or "Lección Activa CEI"
        ).strip()
        salida.append({
            "folio": fol_act,
            "label": f"📌 [{fol_act}] {top_act} (En curso)",
            "title": f"{fol_act} • {top_act}",
            "text": txt_activa,
        })
        vistas.add(fol_act.upper())

    conn_l = _open_zumi_pg()
    if not conn_l:
        return salida
    try:
        with conn_l.cursor() as cur_l:
            # 1. Buscar primero en lessons_history donde vive el texto completo ("Texto")
            try:
                cur_l.execute("""
                    SELECT "Folio", "Tema", "Nivel_CEFR", "Texto", "Usuario"
                    FROM lessons_history
                    WHERE COALESCE(TRIM("Texto"), '') <> ''
                    ORDER BY "Fecha_de_subida" DESC NULLS LAST
                    LIMIT 100;
                """)
                for r in cur_l.fetchall() or []:
                    fol = str(r[0] or "").strip()
                    if not fol or fol.upper() in vistas:
                        continue
                    tem = str(r[1] or "Lección CEI").strip()
                    niv = str(r[2] or "B1").strip()
                    txt = str(r[3] or "").strip()
                    usr = str(r[4] or "").strip()
                    if txt:
                        vistas.add(fol.upper())
                        salida.append({
                            "folio": fol,
                            "label": f"[{fol}] {tem} ({niv})" + (f" — {usr}" if usr else ""),
                            "title": f"{fol} • {tem}",
                            "text": txt,
                        })
            except Exception:
                conn_l.rollback()

            # 2. Complementar con lessons_folios si existen folios adicionales con texto
            try:
                cur_l.execute("""
                    SELECT folio, tema, nivel_cefr, texto, usuario
                    FROM lessons_folios
                    WHERE COALESCE(TRIM(texto), '') <> ''
                    ORDER BY updated_at DESC NULLS LAST
                    LIMIT 80;
                """)
                for r in cur_l.fetchall() or []:
                    fol = str(r[0] or "").strip()
                    if not fol or fol.upper() in vistas:
                        continue
                    tem = str(r[1] or "Lección CEI").strip()
                    niv = str(r[2] or "B1").strip()
                    txt = str(r[3] or "").strip()
                    usr = str(r[4] or "").strip()
                    if txt:
                        vistas.add(fol.upper())
                        salida.append({
                            "folio": fol,
                            "label": f"[{fol}] {tem} ({niv})" + (f" — {usr}" if usr else ""),
                            "title": f"{fol} • {tem}",
                            "text": txt,
                        })
            except Exception:
                conn_l.rollback()
    except Exception:
        pass
    finally:
        try:
            conn_l.close()
        except Exception:
            pass
    return salida



def _asegurar_tabla_senales_zumi_pg() -> None:
    conn = _open_zumi_pg()
    if conn is None:
        return
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS zumi_webrtc_senales (
                        id SERIAL PRIMARY KEY,
                        codigo_sala VARCHAR(64) NOT NULL,
                        remitente VARCHAR(160) NOT NULL,
                        destinatario VARCHAR(160) NOT NULL DEFAULT '*',
                        tipo_senal VARCHAR(40) NOT NULL,
                        payload_json TEXT NOT NULL DEFAULT '{}',
                        creado_en TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                    """
                )
                cur.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_zumi_webrtc_sala_id
                    ON zumi_webrtc_senales (codigo_sala, id);
                    """
                )
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def leer_senales_webrtc_pg(
    codigo_sala: str,
    destinatario: str,
    ultimo_id: int = 0,
) -> list:
    _asegurar_tabla_senales_zumi_pg()
    conn = _open_zumi_pg()
    if conn is None:
        return []
    mensajes = []
    dest_clean = str(destinatario or "").strip()
    uid_int = int(ultimo_id or 0)
    try:
        with conn.cursor() as cur:
            if uid_int <= 0:
                cur.execute(
                    """
                    SELECT id, remitente, destinatario, tipo_senal, payload_json
                    FROM zumi_webrtc_senales
                    WHERE codigo_sala = %s
                      AND creado_en >= NOW() - INTERVAL '45 seconds'
                      AND LOWER(TRIM(remitente)) <> LOWER(TRIM(%s))
                      AND (destinatario = '*' OR LOWER(TRIM(destinatario)) = LOWER(TRIM(%s)))
                    ORDER BY id ASC
                    LIMIT 50;
                    """,
                    (
                        str(codigo_sala or "").strip(),
                        dest_clean,
                        dest_clean,
                    ),
                )
            else:
                cur.execute(
                    """
                    SELECT id, remitente, destinatario, tipo_senal, payload_json
                    FROM zumi_webrtc_senales
                    WHERE codigo_sala = %s
                      AND id > %s
                      AND LOWER(TRIM(remitente)) <> LOWER(TRIM(%s))
                      AND (destinatario = '*' OR LOWER(TRIM(destinatario)) = LOWER(TRIM(%s)))
                    ORDER BY id ASC
                    LIMIT 50;
                    """,
                    (
                        str(codigo_sala or "").strip(),
                        uid_int,
                        dest_clean,
                        dest_clean,
                    ),
                )
            filas = cur.fetchall() or []
            for row in filas:
                try:
                    pl = json.loads(row[4] or "{}")
                except Exception:
                    pl = {}
                mensajes.append(
                    {
                        "id": int(row[0]),
                        "from": str(row[1] or ""),
                        "to": str(row[2] or "*"),
                        "kind": str(row[3] or ""),
                        "payload": pl,
                    }
                )
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return mensajes


    ice_servers_list = [
        {"urls": "stun:https://google.com"},
        {"urls": "stun:https://google.com"},
        {"urls": "stun:https://google.com"},
        {"urls": "stun:https://cloudflare.com"},
    ]
    try:
        turn_url = str(st.secrets.get("TURN_URL") or "").strip()
        turn_user = str(st.secrets.get("TURN_USERNAME") or "").strip()
        turn_pass = str(st.secrets.get("TURN_PASSWORD") or "").strip()
        if turn_url:
            ice_servers_list.append({
                "urls": turn_url,
                "username": turn_user,
                "credential": turn_pass,
            })
        else:
            ice_servers_list.extend([
                {
                    "urls": "turn:openrelay.metered.ca:80",
                    "username": "openrelayproject",
                    "credential": "openrelayproject",
                },
                {
                    "urls": "turn:openrelay.metered.ca:443",
                    "username": "openrelayproject",
                    "credential": "openrelayproject",
                },
                {
                    "urls": "turn:openrelay.metered.ca:443?transport=tcp",
                    "username": "openrelayproject",
                    "credential": "openrelayproject",
                },
            ])
    except Exception:
        pass
    try:
        cf_servers = _obtener_ice_servers_cloudflare() or []
        if isinstance(cf_servers, list) and cf_servers:
            ice_servers_list = cf_servers + ice_servers_list
    except Exception:
        pass
    ice_servers_json = json.dumps(ice_servers_list).replace("</", "<\\/")

    lista_lecs = _cargar_lecciones_para_zumi_stage(usuario_filtro=nombre_participante) or []
    if not lista_lecs:
        lista_lecs = [{
            "folio": "CEI-DEMO",
            "label": "📘 Lección de Práctica CEI (Usa 'MOSTRAR MI PANEL EDUCATIVO' para cargar tus folios)",
            "title": "Lección de Práctica CEI",
            "text": "Welcome to Career English Institute (CEI). Click 'MOSTRAR MI PANEL EDUCATIVO' to open your full AI Lesson Generator, Reading, Audio & Quiz ecosystem.",
        }]
    lecciones_json = (
        json.dumps(lista_lecs, ensure_ascii=False)
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )



    zumi_html = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<style>
  * { box-sizing:border-box; margin:0; padding:0; }
  html, body { width:100%; height:100%; overflow:hidden; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif; background:#0b1120; color:#f8fafc; display:flex; flex-direction:column; }
  .ztop { flex-shrink:0; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; background:linear-gradient(90deg,#0f172a,#1d4ed8); padding:8px 14px; border-bottom:2px solid #38bdf8; }
  .zpill { background:rgba(255,255,255,0.16); padding:3px 10px; border-radius:999px; font-size:11px; font-weight:700; }
  .zlessonbar { flex-shrink:0; display:none; align-items:center; flex-wrap:wrap; gap:8px; background:#0f172a; padding:8px 12px; border-bottom:1.5px solid #38bdf8; }
  .zlessonbar select { flex:1 1 240px; min-width:180px; background:#1e293b; color:#f8fafc; border:1px solid #38bdf8; border-radius:8px; padding:6px 10px; font-size:12px; font-weight:600; }
  .zmain { flex:1 1 auto; min-height:0; display:flex; width:100%; background:#090d16; overflow:hidden; }
  #lessonStage { display:none; flex:1 1 auto; min-width:0; flex-direction:column; background:#0f172a; border-right:2px solid #1e293b; }
  .lstage-hdr { flex-shrink:0; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; background:#1e293b; padding:8px 14px; border-bottom:1px solid #334155; }
  .lstage-body { flex:1 1 auto; overflow-y:auto; padding:18px 22px; font-size:16px; line-height:1.68; color:#f1f5f9; white-space:pre-wrap; }
  .zgrid { flex:1 1 auto; display:grid; grid-template-columns:repeat(auto-fit,minmax(250px,1fr)); gap:10px; padding:10px; overflow-y:auto; }
  .zgrid.filmstrip { flex:0 0 210px; display:flex; flex-direction:column; gap:8px; padding:8px; background:#090d16; overflow-y:auto; }
  .zgrid.filmstrip .ztile { min-height:135px; max-height:155px; flex-shrink:0; }
  .ztile { position:relative; background:#111827; border:1.5px solid #1e293b; border-radius:12px; overflow:hidden; min-height:210px; display:flex; align-items:center; justify-content:center; cursor:pointer; }
  .ztile.host { border-color:#38bdf8; }
  .ztile video { width:100%; height:100%; object-fit:cover; background:#000; }
  #localVideo.mirror { transform: scaleX(-1); }
  .ztag { position:absolute; bottom:8px; left:8px; background:rgba(15,23,42,0.88); padding:3px 9px; border-radius:8px; font-size:11px; font-weight:700; border:1px solid #334155; }
  .zhand { position:absolute; top:8px; right:8px; background:#eab308; color:#0f172a; padding:3px 9px; border-radius:999px; font-size:11px; font-weight:800; display:none; }
  .zside { width:275px; flex-shrink:0; background:#1e293b; border-left:2px solid #38bdf8; padding:10px; display:none; flex-direction:column; gap:8px; }
  .zside textarea { flex:1; width:100%; background:#0f172a; color:#f8fafc; border:1px solid #475569; border-radius:8px; padding:8px; font-size:13px; resize:none; }
  #chatFeed { flex:1; background:#0f172a; border:1px solid #334155; border-radius:8px; padding:8px; overflow-y:auto; font-size:12px; display:flex; flex-direction:column; gap:6px; }
  #shareOverlay { position:fixed; inset:0; background:rgba(9,13,22,0.86); display:none; flex-direction:column; justify-content:flex-end; align-items:center; z-index:120; padding:14px; }
  .ssheet { width:100%; max-width:760px; background:#1e293b; border:1.5px solid #38bdf8; border-radius:16px; padding:14px; }
  .scarousel { display:flex; gap:10px; overflow-x:auto; padding:8px 2px; scroll-behavior:smooth; }
  .scard { flex:0 0 165px; background:#0f172a; border:1.5px solid #334155; border-radius:12px; padding:12px; text-align:center; cursor:pointer; }
  .scard:hover { border-color:#38bdf8; background:#172554; }
  .zdock { flex-shrink:0; min-height:54px; display:flex; justify-content:center; align-items:center; flex-wrap:wrap; gap:6px; background:#111827; padding:8px; border-top:2px solid #1e293b; }
  .zbtn { border:1px solid #334155; background:#1e293b; color:#f8fafc; border-radius:8px; padding:6px 10px; font-size:11.5px; font-weight:700; cursor:pointer; }
  .zbtn:hover { background:#2563eb; border-color:#60a5fa; }
  .zbtn.on { background:#1d4ed8; border-color:#60a5fa; }
  .zbtn.muted { background:#b91c1c; border-color:#ef4444; }
  .zbtn.hangup { background:#dc2626; border-color:#f87171; }
  @media (max-width: 720px) {
    .zmain.stage-open { flex-direction:column; }
    .zgrid.filmstrip { flex:0 0 135px; flex-direction:row; overflow-x:auto; overflow-y:hidden; border-top:2px solid #38bdf8; }
    .zgrid.filmstrip .ztile { min-width:155px; min-height:115px; max-height:120px; }
  }
</style>
</head>
<body>
  <div class="ztop">
    <div style="font-weight:800;font-size:13px;display:flex;align-items:center;gap:8px;">
      <span>📹 ZUMI CEI</span>
      <span class="zpill">Sala: __SALA_ID__</span>
      <span class="zpill" id="connPill" style="background:#0284c7;">🔄 Conectando aula...</span>
    </div>

  <div class="zlessonbar" id="lessonBar" style="display:flex;flex-direction:column;gap:8px;align-items:stretch;padding:8px 12px;">
    <div style="display:flex;align-items:center;gap:8px;width:100%;">
      <span style="font-weight:800;font-size:12px;color:#38bdf8;white-space:nowrap;">📖 Lección CEI:</span>
      <select id="lessonSelect" style="flex:1;min-width:0;"></select>
    </div>
    <div style="display:flex;align-items:center;justify-content:center;gap:10px;flex-wrap:wrap;width:100%;">
      <button type="button" class="zbtn on" onclick="openAndShareLesson()">📡 Abrir y Compartir en Pantalla</button>
      <button type="button" class="zbtn muted" id="btnCloseLessonTop" style="display:none;" onclick="closeLessonStage(true)">✖️ Cerrar Lección</button>
      <button type="button" class="zbtn __PANEL_BTN_CLASS__" id="btnToggleEcoPanel" onclick="toggleStudentEcosystemPanel()">__BTN_PANEL_LABEL__</button>
    </div>
  </div>


    <span class="zpill">__BADGE_ROL__: __MY_NAME__</span>
  </div>


  <div class="zmain" id="zMainContainer">
    <div id="lessonStage">
      <div class="lstage-hdr">
        <div style="font-weight:800;font-size:13px;color:#38bdf8;" id="lessonStageTitle">📖 Lección CEI en Vivo</div>
        <div style="display:flex;align-items:center;gap:6px;">
          <button type="button" class="zbtn" onclick="zoomLessonText(-2)" title="Reducir letra">A-</button>
          <button type="button" class="zbtn" onclick="zoomLessonText(2)" title="Aumentar letra">A+</button>
          <button type="button" class="zbtn muted" onclick="closeLessonStage(true)">✖️ Cerrar Lección</button>
        </div>
      </div>
      <div class="lstage-body" id="lessonStageBody"></div>
    </div>

    <div class="zgrid" id="videoGrid">
      <div class="ztile __HOST_CLASS__" id="localTile" onclick="this.style.gridColumn=(this.style.gridColumn==='1 / -1')?'':'1 / -1'">
        <video id="localVideo" class="mirror" autoplay muted playsinline></video>
        <div class="zhand" id="localHand">✋ Mano</div>
        <div class="ztag" id="localTag">🎙️ Audio On • 📷 __MY_NAME__ (Tú)</div>
      </div>
    </div>


    <div class="zside" id="sideChat">
      <div style="font-weight:800;font-size:13px;color:#38bdf8;">💬 Chat en Vivo</div>
      <div id="chatFeed"><div style="color:#94a3b8;">Sala __SALA_ID__ lista.</div></div>
      <div style="display:flex;gap:5px;">
        <input id="chatInput" type="text" placeholder="Escribe..." style="flex:1;padding:6px;border-radius:6px;border:1px solid #475569;background:#0f172a;color:#fff;font-size:12px;" onkeydown="if(event.key==='Enter')sendChat()">
        <button type="button" class="zbtn on" onclick="sendChat()">Enviar</button>
      </div>
    </div>

    <div class="zside" id="sideBoard">
      <div style="font-weight:800;font-size:13px;color:#38bdf8;">📝 Pizarra en Vivo</div>
      <textarea id="zumiNotes" placeholder="Vocabulario o notas..."></textarea>
      <button type="button" class="zbtn" onclick="copyNotes()">📋 Copiar Notas</button>
    </div>
  </div>

  <div id="shareOverlay" onclick="if(event.target===this)this.style.display='none'">
    <div class="ssheet">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
        <span style="font-weight:800;font-size:13px;color:#38bdf8;">🖥️ Elige ventana o recurso a compartir</span>
        <button type="button" class="zbtn" onclick="document.getElementById('shareOverlay').style.display='none'">✖️</button>
      </div>
      <div class="scarousel">
        <div class="scard" onclick="document.getElementById('shareOverlay').style.display='none';toggleLessonBar(true)"><div style="font-size:26px;">📖</div><b>Lección CEI</b><div style="font-size:10px;color:#94a3b8;">Abrir en escenario central</div></div>
        <div class="scard" onclick="startSurface('window')"><div style="font-size:26px;">🪟</div><b>Ventana Abierta</b><div style="font-size:10px;color:#94a3b8;">Selecciona una app abierta</div></div>
        <div class="scard" onclick="startSurface('browser')"><div style="font-size:26px;">🌐</div><b>Pestaña Web</b><div style="font-size:10px;color:#94a3b8;">Lección o sitio abierto</div></div>
        <div class="scard" onclick="startSurface('monitor')"><div style="font-size:26px;">🖥️</div><b>Pantalla Completa</b><div style="font-size:10px;color:#94a3b8;">Todo el escritorio HD</div></div>
        <div class="scard" onclick="flipCam()"><div style="font-size:26px;">🔄</div><b>Cambiar Cámara</b><div style="font-size:10px;color:#94a3b8;">Frontal / Trasera móvil</div></div>
      </div>
    </div>
  </div>

  <div class="zdock">
    <button type="button" class="zbtn" id="btnMic" onclick="toggleMic()">🎙️ Audio</button>
    <button type="button" class="zbtn" id="btnCam" onclick="toggleCam()">📷 Cámara</button>
    <button type="button" class="zbtn on" id="btnLessons" onclick="toggleLessonBar()">📖 Lecciones</button>
    <button type="button" class="zbtn" id="btnScreen" onclick="handleScreenBtnClick()">🖥️ Pantalla</button>
    <button type="button" class="zbtn" id="btnHand" onclick="toggleHand()">✋ Mano</button>
    <button type="button" class="zbtn" id="btnCC" onclick="toggleCC()">🔤 CC EN</button>
    <button type="button" class="zbtn" onclick="sendPulse('✅ Entiendo')">✅ Entiendo</button>
    <button type="button" class="zbtn" id="btnChat" onclick="togglePanel('sideChat','btnChat')">💬 Chat</button>
    <button type="button" class="zbtn" id="btnBoard" onclick="togglePanel('sideBoard','btnBoard')">📝 Pizarra</button>
    __INVITE_BTN__
    <button type="button" class="zbtn hangup" onclick="hangUp()">📴 Colgar</button>
  </div>

  <script>
    window.onerror = function(msg, url, line) {
      var p = document.getElementById('connPill');
      if (p) { p.innerText = '⚠️ JS L' + line + ': ' + msg; p.style.background = '#dc2626'; }
    };
    const SALA_ID = '__SALA__';
    const MY_ID = '__MY_ID__';
    const IS_HOST = __IS_HOST__;
    const MY_NAME = '__MY_NAME__';
    const ICE_CFG = { iceServers: __ICE_SERVERS_JSON__ };
    const LESSONS_DATA = __LESSONS_JSON__;

    let localStream = null, activeScreenStream = null, lessonFontSize = 16;
    let micOn = true, camOn = true, handOn = false, frontCam = true, ccOn = false, rec = null;
    const pcs = {}, peerNames = {}, pendingIce = {}, seenSigIds = new Set();

    let zumiLocalBc = null;
    try {
      zumiLocalBc = new BroadcastChannel("cei_zumi_native_bus");
      zumiLocalBc.onmessage = function(ev) {
        var d = ev && ev.data;
        if (d && d.__zumi_in__ === true && Array.isArray(d.msgs)) {
          var st = getBridgeState();
          st.inQueue.push.apply(st.inQueue, d.msgs);
        }
      };
    } catch (e) {}

    window.addEventListener("message", function(ev) {
      var d = ev && ev.data;
      if (d && d.__zumi_in__ === true && Array.isArray(d.msgs)) {
        var st = getBridgeState();
        st.inQueue.push.apply(st.inQueue, d.msgs);
      }
    });

    function sendZumiBridgeCmd(cmdObj) {
      var payloadStr = JSON.stringify(cmdObj);
      var msg = { __zumi_bridge__: true, payload: payloadStr };
      if (zumiLocalBc) {
        try { zumiLocalBc.postMessage(msg); } catch (e0) {}
      }
      try {
        var frames = window.parent.document.querySelectorAll("iframe");
        for (var i = 0; i < frames.length; i++) {
          if (frames[i].contentWindow !== window) {
            frames[i].contentWindow.postMessage(msg, "*");
          }
        }
      } catch (err) {}
    }

    let ecoPanelOpen = false;
    const ECO_PANEL_URL = '__ECO_URL__';

    function reloadEcoFrame() {
      const fr = document.getElementById('ecoPanelFrame');
      if (fr && ECO_PANEL_URL) fr.src = ECO_PANEL_URL;
    }

    function toggleStudentEcosystemPanel() {
      ecoPanelOpen = !ecoPanelOpen;
      var btn = document.getElementById("btnToggleEcoPanel");
      var drawer = document.getElementById("ecoPanelDrawer");
      var frame = document.getElementById("ecoPanelFrame");
      var grid = document.getElementById("videoGrid");

      if (btn) {
        btn.innerText = ecoPanelOpen ? "✖️ CERRAR MI PANEL EDUCATIVO" : "📚 MOSTRAR MI PANEL EDUCATIVO";
        btn.style.background = ecoPanelOpen ? "#dc2626" : "#0284c7";
      }

      if (drawer) {
        if (ecoPanelOpen) {
          drawer.style.cssText = "display:flex;position:fixed;top:46px;right:0;bottom:58px;width:58%;background:#0f172a;border-left:2px solid #0284c7;flex-direction:column;z-index:95;";
        } else {
          drawer.style.display = "none";
        }
      }

      if (grid) {
        grid.style.width = ecoPanelOpen ? "42%" : "100%";
      }

      if (ecoPanelOpen && frame && (!frame.src || frame.src === "about:blank")) {
        frame.src = ECO_PANEL_URL;
      }

      if (typeof sendZumiBridgeCmd === "function") {
        sendZumiBridgeCmd({ type: "toggle_panel", open: ecoPanelOpen, ts: Date.now() });
      }
    }


    function populateLessons() {
      const sel = document.getElementById('lessonSelect');
      if (!sel) return;
      sel.innerHTML = '';
      if (!Array.isArray(LESSONS_DATA) || LESSONS_DATA.length === 0) {
        const opt = document.createElement('option');
        opt.value = '';
        opt.textContent = 'Sin lecciones guardadas aún';
        sel.appendChild(opt);
        return;
      }
      LESSONS_DATA.forEach((item, idx) => {
        const opt = document.createElement('option');
        opt.value = String(idx);
        opt.textContent = item.label || item.title || ('Lección ' + (idx + 1));
        sel.appendChild(opt);
      });
    }

    populateLessons();

    function toggleLessonBar(forceState) {
      const bar = document.getElementById('lessonBar');
      const btn = document.getElementById('btnLessons');
      if (!bar) return;
      const show = (typeof forceState === 'boolean') ? forceState : (bar.style.display === 'none' || !bar.style.display);
      bar.style.display = show ? 'flex' : 'none';
      if (btn) btn.classList.toggle('on', show);
    }

    function renderLessonStage(title, text) {
      const stg = document.getElementById('lessonStage');
      const ttl = document.getElementById('lessonStageTitle');
      const bdy = document.getElementById('lessonStageBody');
      const grd = document.getElementById('videoGrid');
      const zm = document.getElementById('zMainContainer');
      const btnTop = document.getElementById('btnCloseLessonTop');
      if (!stg || !bdy || !grd) return;
      if (ttl) ttl.innerText = '📖 ' + (title || 'Lección CEI en Vivo');
      bdy.textContent = text || '';
      bdy.style.fontSize = lessonFontSize + 'px';
      stg.style.display = 'flex';
      grd.classList.add('filmstrip');
      if (zm) zm.classList.add('stage-open');
      if (btnTop) btnTop.style.display = 'inline-block';
    }

    function getBridgeState() {
      if (!window.__zumiLocalBridge) {
        window.__zumiLocalBridge = { outbox: [], inbox: [], inQueue: [] };
      }
      return window.__zumiLocalBridge;
    }

    window.addEventListener("message", function(ev) {
      var d = ev && ev.data;
      if (d && d.__zumi_in__ === true && Array.isArray(d.msgs)) {
        var st = getBridgeState();
        st.inQueue.push.apply(st.inQueue, d.msgs);
      }
    });

    let zumiLocalBc = null;
    try {
      zumiLocalBc = new BroadcastChannel("cei_zumi_native_bus");
      zumiLocalBc.onmessage = function(ev) {
        var d = ev && ev.data;
        if (d && d.__zumi_in__ === true && Array.isArray(d.msgs)) {
          var st = getBridgeState();
          st.inQueue.push.apply(st.inQueue, d.msgs);
        }
      };
    } catch (e) {}

    function sendZumiBridgeCmd(cmdObj) {
      try {
        var payloadStr = JSON.stringify(cmdObj);
        var msg = { __zumi_bridge__: true, payload: payloadStr };
        if (zumiLocalBc) {
          try { zumiLocalBc.postMessage(msg); } catch (e0) {}
        }
        var frames = window.parent.document.querySelectorAll("iframe");
        for (var i = 0; i < frames.length; i++) {
          if (frames[i].contentWindow !== window) {
            frames[i].contentWindow.postMessage(msg, "*");
          }
        }
      } catch (err) {}
    }



    function openAndShareLesson() {
      const sel = document.getElementById('lessonSelect');
      if (!sel || sel.value === '') return;
      const item = LESSONS_DATA[Number(sel.value)];
      if (!item) return;
      const cuerpo = (
        item.text || item.Texto || item.texto || item.generated_text ||
        item.reading_text || item.contenido || item.body || ''
      ).toString().trim();
      const textoFinal = cuerpo || ('⚠️ Esta lección (' + item.title + ') no tiene texto largo guardado. Pulsa "📤 COMPARTIR PANEL EDUCATIVO / MI PANEL ESTUDIANTIL" a la derecha para abrir el generador y lector completo.');
      const titleShared = item.title + ' (Compartida por ' + MY_NAME + ')';
      renderLessonStage(titleShared, textoFinal);
      postSignal({ type: 'lesson_open', title: titleShared, text: textoFinal });
    }

    function closeLessonStage(broadcast) {
      const stg = document.getElementById('lessonStage');
      const grd = document.getElementById('videoGrid');
      const zm = document.getElementById('zMainContainer');
      const btnTop = document.getElementById('btnCloseLessonTop');
      if (stg) stg.style.display = 'none';
      if (grd) grd.classList.remove('filmstrip');
      if (zm) zm.classList.remove('stage-open');
      if (btnTop) btnTop.style.display = 'none';
      if (broadcast) postSignal({ type: 'lesson_close' });
    }

    function zoomLessonText(delta) {
      lessonFontSize = Math.min(28, Math.max(12, lessonFontSize + delta));
      const bdy = document.getElementById('lessonStageBody');
      if (bdy) bdy.style.fontSize = lessonFontSize + 'px';
    }

    function startWssChannel() {
      setPill('🟢 Aula Lista (' + MY_ID.slice(0, 7) + ')', '#16a34a');
      postSignal({ type: 'join' });

      // Re-anunciar presencia cada 4s mientras no haya conexión cerrada entre dispositivos
      setInterval(function() {
        if (Object.keys(pcs).length === 0) {
          postSignal({ type: 'join' });
        }
      }, 4000);

      setInterval(async function() {
        try {
          const st = getBridgeState();
          // 1. Enviar señales salientes (join, offer, answer, ice, chat, lesson_open) a Python/PostgreSQL
          if (st.outbox && st.outbox.length > 0) {
            const batch = st.outbox.splice(0, 8);
            sendZumiBridgeCmd({
              type: "send_batch",
              from: MY_ID,
              items: batch
            });
          }
          // 2. Pasar mensajes recibidos desde Python (inQueue) hacia inbox en el formato exacto que espera pollSignals()
          if (st.inQueue && st.inQueue.length > 0) {
            while (st.inQueue.length > 0) {
              const rawM = st.inQueue.shift();
              if (!rawM) continue;
              const pl = rawM.payload || rawM;
              st.inbox.push({
                id: rawM.id || (pl.from + "_" + Date.now() + "_" + Math.random()),
                json: pl
              });
            }
          }
          // 3. Procesar mensajes WebRTC (offer, answer, ice, join)
          await pollSignals();
        } catch (e) {}
      }, 500);
    }

    let txCount = 0, rxCount = 0;

    function postSignal(payload) {
      const full = Object.assign({ from: MY_ID, name: MY_NAME, isHost: IS_HOST }, payload);
      const st = getBridgeState();
      st.outbox.push(full);
      txCount++;
      if (st.outbox.length > 40) st.outbox = st.outbox.slice(-40);
    }

    async function pollSignals() {
      const st = getBridgeState();
      if (Object.keys(pcs).length === 0 && st.pg) {
        setPill('🟢 Aula (' + MY_ID.slice(0, 6) + ') • ' + st.pg + ' [↑' + txCount + ' ↓' + rxCount + ']', '#16a34a');
      }
      while (st.inbox.length > 0) {
        const pkt = st.inbox.shift();
        if (!pkt) continue;
        if (pkt.id && seenSigIds.has(pkt.id)) continue;
        if (pkt.id) seenSigIds.add(pkt.id);
        let m = null;
        try { m = (typeof pkt.json === 'string') ? JSON.parse(pkt.json) : pkt.json; } catch (e) { continue; }
        if (!m || m.from === MY_ID) continue;
        if (m.to && m.to !== MY_ID) continue;
        rxCount++;
        await processMsg(m);
      }
    }

    panel_abierto_act = bool(st.session_state.get("zumi_panel_central_activo", False))
    lbl_panel_interno = (
        "✖️ CERRAR MI PANEL EDUCATIVO"
        if panel_abierto_act
        else "📤 MOSTRAR MI PANEL EDUCATIVO"
    )
    cls_panel_interno = "muted" if panel_abierto_act else "on"
    eco_url_esc = invite_url_esc.split("?")[0] + "?embed=true&panel_educativo=1"

    drawer_style = (
        "display:flex;position:fixed;top:46px;right:0;bottom:58px;width:58%;background:#0f172a;border-left:2px solid #0284c7;flex-direction:column;z-index:9999;"
        if panel_abierto_act
        else "display:none;"
    )
    grid_style = "width:42%;" if panel_abierto_act else "width:100%;"
    eco_initial_src = eco_url_esc if panel_abierto_act else "about:blank"

    zumi_html = (
        zumi_html.replace("__SALA_ID__", sala_esc)
        .replace("__MY_ID__", my_peer_id)
        .replace("__IS_HOST__", is_host_js)
        .replace("__MY_NAME__", user_esc)
        .replace("__BADGE_ROL__", badge_rol)
        .replace("__HOST_CLASS__", host_cls)
        .replace("__INVITE_BTN__", invite_btn_html)
        .replace("__INVITE_URL__", invite_url_esc)
        .replace("__ICE_SERVERS_JSON__", ice_servers_json)
        .replace("__LESSONS_JSON__", lecciones_json)
        .replace("__BTN_PANEL_LABEL__", lbl_panel_interno)
        .replace("__PANEL_BTN_CLASS__", cls_panel_interno)
        .replace("__ECO_URL__", eco_url_esc)
        .replace("__DRAWER_STYLE__", drawer_style)
        .replace("__GRID_STYLE__", grid_style)
        .replace("__ECO_INITIAL_SRC__", eco_initial_src)
    )
    components.html(zumi_html, height=altura_px, scrolling=False)



    function unlockAudio() {
      document.querySelectorAll('#videoGrid video').forEach(v => {
        if (v.id !== 'localVideo') { v.muted = false; v.volume = 1.0; v.play().catch(() => {}); }
      });
      const ab = document.getElementById('audioBtnFloat'); if (ab) ab.style.display = 'none';
    }
    document.addEventListener('click', unlockAudio, { passive: true });

    function showPulse(pid, txt) {
      const tile = (pid === MY_ID) ? document.getElementById('localTile') : document.getElementById('tile_' + pid);
      if (!tile) return;
      let b = document.getElementById('pulse_' + pid);
      if (!b) { b = document.createElement('div'); b.id = 'pulse_' + pid; b.style.cssText = 'position:absolute;top:8px;left:8px;background:#0f172a;color:#38bdf8;border:1px solid #38bdf8;padding:3px 9px;border-radius:999px;font-size:11px;font-weight:800;z-index:20;'; tile.appendChild(b); }
      b.innerText = txt; b.style.display = 'block';
      clearTimeout(b._t); b._t = setTimeout(() => b.style.display = 'none', 7000);
    }
    function sendPulse(lbl) { showPulse(MY_ID, lbl); postSignal({ type: 'pulse', status: lbl }); }

    function showCC(s, txt) {
      let box = document.getElementById('ccBar');
      if (!box) { box = document.createElement('div'); box.id = 'ccBar'; box.style.cssText = 'position:fixed;bottom:62px;left:50%;transform:translateX(-50%);background:rgba(11,17,32,0.92);border:1px solid #38bdf8;color:#fff;padding:6px 14px;border-radius:10px;font-size:13px;max-width:90%;z-index:80;'; document.body.appendChild(box); }
      box.innerHTML = '<b style="color:#38bdf8;">CC [' + s + ']:</b> ' + String(txt).replace(/</g, '&lt;');
      box.style.display = 'block'; clearTimeout(box._t); box._t = setTimeout(() => box.style.display = 'none', 6000);
    }

    function toggleCC() {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) { showCC('ZUMI', 'Subtítulos en vivo disponibles en Chrome/Android.'); return; }
      ccOn = !ccOn; document.getElementById('btnCC').classList.toggle('on', ccOn);
      if (ccOn) {
        rec = new SR(); rec.lang = 'en-US'; rec.continuous = true; rec.interimResults = true;
        rec.onresult = e => {
          let tr = ''; for (let i = e.resultIndex; i < e.results.length; i++) tr += e.results[i][0].transcript;
          if (tr.trim()) { showCC(MY_NAME, tr.trim()); if (e.results[e.results.length - 1].isFinal) postSignal({ type: 'cc', text: tr.trim() }); }
        };
        rec.onend = () => { if (ccOn) try { rec.start(); } catch (e) {} };
        try { rec.start(); } catch (e) {}
      } else if (rec) try { rec.stop(); } catch (e) {}
    }

    function attachRemoteStream(pid, stream) {
      const tileId = 'tile_' + pid;
      let t = document.getElementById(tileId);
      if (!t) {
        t = document.createElement('div');
        t.className = 'ztile cam-mode' + (pid.startsWith('host_') ? ' host' : '');
        t.id = tileId;
        const lbl = peerNames[pid] || (pid.startsWith('host_') ? '🎓 Docente CEI' : '👤 Estudiante CEI');

        const vEl = document.createElement('video');
        vEl.id = 'vid_' + pid;
        vEl.autoplay = true;
        vEl.playsInline = true;
        vEl.setAttribute('autoplay', '');
        vEl.setAttribute('playsinline', '');


        const hEl = document.createElement('div');
        hEl.className = 'zhand';
        hEl.id = 'hand_' + pid;
        hEl.innerText = '✋ Mano';

        const bEl = document.createElement('button');
        bEl.type = 'button';
        bEl.className = 'zmaxbtn';
        bEl.id = 'maxBtn_' + tileId;
        bEl.innerText = '⛶ Maximizar';
        bEl.onclick = function(ev) {
          ev.stopPropagation();
          unlockAudio();
          toggleTileMax(tileId);
        };

        const tagEl = document.createElement('div');
        tagEl.className = 'ztag';
        tagEl.id = 'tag_' + pid;
        tagEl.innerText = lbl;

        t.appendChild(vEl);
        t.appendChild(hEl);
        t.appendChild(bEl);
        t.appendChild(tagEl);
        document.getElementById('videoGrid').appendChild(t);
      }
      const v = document.getElementById('vid_' + pid);
      if (v) {
        if (v.srcObject !== stream) v.srcObject = stream;
        v.muted = false;
        v.volume = 1.0;
        v.play().catch(() => {
          let ab = document.getElementById('audioBtnFloat');
          if (!ab) {
            ab = document.createElement('button');
            ab.id = 'audioBtnFloat';
            ab.type = 'button';
            ab.innerText = '🔊 Toca aquí para escuchar el audio de la clase';
            ab.style.cssText = 'position:fixed;top:52px;left:50%;transform:translateX(-50%);background:#eab308;color:#0f172a;border:none;border-radius:999px;padding:8px 18px;font-weight:800;font-size:12.5px;z-index:110;cursor:pointer;';
            ab.onclick = unlockAudio;
            document.body.appendChild(ab);
          }
          ab.style.display = 'block';
        });
      }
      setPill('🟢 En Vivo (' + (Object.keys(pcs).length + 1) + ')', '#16a34a');
    }


    function dropRemote(pid) {
      if (pcs[pid]) {
        try { pcs[pid].close(); } catch (e) {}
        delete pcs[pid];
      }
      const t = document.getElementById('tile_' + pid);
      if (t) t.remove();
      setPill('🟢 Aula Lista (' + MY_ID.slice(0, 7) + ')', '#16a34a');
    }

    function createPeerConn(remoteId) {
      if (pcs[remoteId]) return pcs[remoteId];
      const pc = new RTCPeerConnection(ICE_CFG);
      pcs[remoteId] = pc;
      const sendStream = activeScreenStream || localStream;
      if (sendStream) sendStream.getTracks().forEach(trk => pc.addTrack(trk, sendStream));
      pc.onicecandidate = ev => { if (ev.candidate) postSignal({ type: 'ice', to: remoteId, candidate: ev.candidate }); };
      const remoteStream = new MediaStream();
      pc.ontrack = ev => {
        if (ev.streams && ev.streams[0]) {
          attachRemoteStream(remoteId, ev.streams[0]);
        } else if (ev.track) {
          remoteStream.addTrack(ev.track);
          attachRemoteStream(remoteId, remoteStream);
        }
      };
      pc.oniceconnectionstatechange = () => {
        const st = pc.iceConnectionState;
        if (st === 'connected' || st === 'completed') {
          setPill('🟢 En Vivo (' + (Object.keys(pcs).length + 1) + ')', '#16a34a');
        } else if (st === 'checking') {
          setPill('🔄 ICE verificando ruta...', '#0284c7');
        } else if (st === 'failed') {
          dropRemote(remoteId);
        }
      };
      pc.onconnectionstatechange = () => {
        if (pc.connectionState === 'connected') setPill('🟢 Conectado P2P (' + (Object.keys(pcs).length + 1) + ')', '#16a34a');
        else if (pc.connectionState === 'connecting') setPill('🔄 Enlazando media...', '#0284c7');
        else if (pc.connectionState === 'failed' || pc.connectionState === 'closed') dropRemote(remoteId);
      };
      return pc;
    }

    async function flushIce(remoteId) {
      const pc = pcs[remoteId];
      const q = pendingIce[remoteId] || [];
      while (pc && pc.remoteDescription && q.length > 0) {
        const cand = q.shift();
        try { await pc.addIceCandidate(new RTCIceCandidate(cand)); } catch (e) {}
      }
    }

    async function initiateOffer(remoteId) {
      if (pcs[remoteId]) {
        const st = pcs[remoteId].connectionState;
        if (st === 'connected' || st === 'connecting') return;
        try { pcs[remoteId].close(); } catch (e) {}
        delete pcs[remoteId];
      }
      setPill('🔄 Oferta → ' + remoteId.slice(0, 7), '#0284c7');
      const pc = createPeerConn(remoteId);
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      postSignal({ type: 'offer', to: remoteId, sdp: offer });
    }

    async function processMsg(m) {
      if (!m || m.from === MY_ID) return;
      peerNames[m.from] = (m.isHost ? '🎓 ' : '👤 ') + (m.name || 'Participante');
      const tg = document.getElementById('tag_' + m.from); if (tg) tg.innerText = peerNames[m.from];

      if (m.type === 'knock' && IS_HOST) {
        if (typeof showKnockCard === 'function') showKnockCard(m.from, m.name || 'Estudiante');
        return;
      }
      if (m.type === 'admit' && m.to === MY_ID && !admitted) {
        admitted = true;
        const wo = document.getElementById('waitingOverlay');
        if (wo) wo.style.display = 'none';
        setPill('🟢 Admitido, conectando...', '#16a34a');
        postSignal({ type: 'join' });
        return;
      }
      if (m.type === 'deny' && m.to === MY_ID) {
        const wo = document.getElementById('waitingOverlay');
        if (wo) wo.innerHTML = '<div style="font-size:42px;">🚫</div><h3 style="color:#f87171;">Acceso no autorizado por el anfitrión</h3>';
        return;
      }
      if (!admitted) return;

      if (m.type === 'join') {
        if (pcs[m.from]) {
          try { pcs[m.from].close(); } catch (e) {}
          delete pcs[m.from];
        }
        delete pendingIce[m.from];
        postSignal({ type: 'welcome', to: m.from });
        if (MY_ID < m.from) await initiateOffer(m.from);
      } else if (m.type === 'welcome' && m.to === MY_ID) {
        if (!pcs[m.from] && MY_ID < m.from) await initiateOffer(m.from);
      } else if (m.type === 'offer' && m.to === MY_ID) {
        if (pcs[m.from] && pcs[m.from].connectionState === 'connected') return;
        if (pcs[m.from]) {
          try { pcs[m.from].close(); } catch (e) {}
          delete pcs[m.from];
        }
        setPill('🔄 Recibiendo oferta...', '#0284c7');
        const pc = createPeerConn(m.from);
        await pc.setRemoteDescription(new RTCSessionDescription(m.sdp));
        await flushIce(m.from);
        const ans = await pc.createAnswer();
        await pc.setLocalDescription(ans);
        postSignal({ type: 'answer', to: m.from, sdp: ans });
        setPill('🔄 Answer enviado → ' + m.from.slice(0, 6), '#0284c7');
      } else if (m.type === 'answer' && m.to === MY_ID) {
        const pc = pcs[m.from];
        if (pc && !pc.remoteDescription) {
          await pc.setRemoteDescription(new RTCSessionDescription(m.sdp));
          await flushIce(m.from);
          setPill('🔄 Answer recibido, negociando ICE...', '#0284c7');
        }
      } else if (m.type === 'ice' && m.to === MY_ID && m.candidate) {
        if (!pendingIce[m.from]) pendingIce[m.from] = [];
        pendingIce[m.from].push(m.candidate);
        await flushIce(m.from);
      } else if (m.type === 'lesson_open') {
        if (typeof renderLessonStage === 'function') renderLessonStage(m.title, m.text);
      } else if (m.type === 'lesson_close') {
        if (typeof closeLessonStage === 'function') closeLessonStage(false);
      } else if (m.type === 'chat') {
        addChat(m.name, m.text);
      } else if (m.type === 'hand') {
        const hb = document.getElementById('hand_' + m.from); if (hb) hb.style.display = m.raised ? 'block' : 'none';
      } else if (m.type === 'pulse') {
        if (typeof showPulse === 'function') showPulse(m.from, m.status);
      } else if (m.type === 'cc') {
        if (typeof showCC === 'function') showCC(m.name, m.text);
      } else if (m.type === 'bye') {
        dropRemote(m.from);
      }
    }
    function stopScreenShare() {
      if (activeScreenStream) { try { activeScreenStream.getTracks().forEach(t => t.stop()); } catch (e) {} activeScreenStream = null; }
      const btn = document.getElementById('btnScreen'); btn.innerText = '🖥️ Pantalla'; btn.classList.remove('muted');
      const vid = document.getElementById('localVideo'); vid.style.display = 'block'; vid.srcObject = localStream;
      if (frontCam) vid.classList.add('mirror');
      const oldB = document.getElementById('screenActiveBanner'); if (oldB) oldB.remove();
      const ct = localStream && localStream.getVideoTracks()[0];
      Object.values(pcs).forEach(pc => { const s = pc.getSenders().find(x => x.track && x.track.kind === 'video'); if (s && ct) s.replaceTrack(ct); });
    }

    async function startSurface(surf) {
      document.getElementById('shareOverlay').style.display = 'none';
      if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) { showCC('ZUMI', '📱 Compartir pantalla disponible en Mac/PC.'); return; }
      try {
        const ss = await navigator.mediaDevices.getDisplayMedia({ video: { displaySurface: surf } });
        activeScreenStream = ss;
        const st = ss.getVideoTracks()[0];
        const btn = document.getElementById('btnScreen'); btn.innerText = '🛑 Detener Pantalla'; btn.classList.add('muted');
        const vid = document.getElementById('localVideo');
        vid.classList.remove('mirror');
        if (surf === 'monitor') {
          vid.style.display = 'none';
          const tile = document.getElementById('localTile');
          if (tile && !document.getElementById('screenActiveBanner')) {
            const b = document.createElement('div'); b.id = 'screenActiveBanner';
            b.style.cssText = 'padding:18px;text-align:center;color:#38bdf8;font-weight:800;font-size:13px;';
            b.innerHTML = '🖥️ Proyectando pantalla a la clase<br><span style="font-size:11px;color:#94a3b8;">Pulsa «🛑 Detener Pantalla» para volver a tu cámara</span>';
            tile.appendChild(b);
          }
        } else { vid.srcObject = ss; }
        Object.values(pcs).forEach(pc => { const s = pc.getSenders().find(x => x.track && x.track.kind === 'video'); if (s) s.replaceTrack(st); });
        st.onended = () => stopScreenShare();
      } catch (e) { activeScreenStream = null; }
    }

    async function flipCam() {
      document.getElementById('shareOverlay').style.display = 'none'; frontCam = !frontCam;
      try {
        const ns = await navigator.mediaDevices.getUserMedia({ video: { facingMode: frontCam ? 'user' : 'environment' }, audio: true });
        if (localStream) localStream.getTracks().forEach(t => t.stop());
        localStream = ns;
        const lv = document.getElementById('localVideo');
        lv.srcObject = ns;
        lv.classList.toggle('mirror', frontCam);
        const vt = ns.getVideoTracks()[0];
        Object.values(pcs).forEach(pc => { const s = pc.getSenders().find(x => x.track && x.track.kind === 'video'); if (s && vt) s.replaceTrack(vt); });
      } catch (e) {}
    }

    function hangUp() {
      postSignal({ type: 'bye' });
      try { if (localStream) localStream.getTracks().forEach(t => t.stop()); Object.values(pcs).forEach(pc => pc.close()); } catch (e) {}
      document.body.innerHTML = '<div style="height:100%;display:flex;flex-direction:column;justify-content:center;align-items:center;background:#0b1120;color:#fff;gap:12px;"><div style="font-size:40px;">📴</div><h2>Llamada finalizada</h2><button onclick="window.location.reload()" style="background:#1d4ed8;color:#fff;border:none;border-radius:8px;padding:10px 18px;font-weight:700;cursor:pointer;">🔄 Volver a entrar</button></div>';
    }

    window.addEventListener('load', initRoom);
  </script>
</body>
</html>"""

    panel_abierto_act = bool(st.session_state.get("zumi_panel_central_activo", False))
    lbl_panel_interno = (
        "✖️ CERRAR MI PANEL EDUCATIVO"
        if panel_abierto_act
        else "📤 MOSTRAR MI PANEL EDUCATIVO"
    )
    cls_panel_interno = "muted" if panel_abierto_act else "on"
    eco_url_esc = invite_url_esc.split("?")[0] + "?embed=true&panel_educativo=1"

    zumi_html = (
        zumi_html.replace("__SALA_ID__", sala_esc)
        .replace("__MY_ID__", my_peer_id)
        .replace("__IS_HOST__", is_host_js)
        .replace("__MY_NAME__", user_esc)
        .replace("__BADGE_ROL__", badge_rol)
        .replace("__HOST_CLASS__", host_cls)
        .replace("__INVITE_BTN__", invite_btn_html)
        .replace("__INVITE_URL__", invite_url_esc)
        .replace("__ICE_SERVERS_JSON__", ice_servers_json)
        .replace("__LESSONS_JSON__", lecciones_json)
        .replace("__BTN_PANEL_LABEL__", lbl_panel_interno)
        .replace("__PANEL_BTN_CLASS__", cls_panel_interno)
        .replace("__ECO_URL__", eco_url_esc)
    )
    components.html(zumi_html, height=altura_px, scrolling=False)


def _render_sala_webrtc_zumi(
    sala_clean: str = "",
    my_peer_id: str = "",
    user_esc: str = "",
    badge_rol: str = "",
    host_cls: str = "",
    invite_btn_html: str = "",
    is_host_js: str = "false",
    ice_json: str = "[]",
    invite_url_esc: str = "",
    altura_px: int = 620,
    **kwargs,
):
    import html, json, uuid

    if not sala_clean:
        sala_clean = str(
            kwargs.get("codigo_sala") or kwargs.get("sala") or kwargs.get("room") or "CEI-GENERAL"
        ).strip().upper()

    rol_detectado = str(
        kwargs.get("rol")
        or kwargs.get("rol_actual")
        or kwargs.get("role")
        or st.session_state.get("user_role")
        or st.session_state.get("rol")
        or st.session_state.get("rol_actual")
        or ""
    ).lower()

    ws_activo = str(st.session_state.get("active_admin_workspace") or "").lower()

    es_host_bool = bool(
        kwargs.get("es_docente")
        or kwargs.get("es_host")
        or kwargs.get("is_host")
        or kwargs.get("is_owner")
        or st.session_state.get("is_owner")
        or st.session_state.get("es_docente")
        or ("docente" in rol_detectado)
        or ("admin" in rol_detectado)
        or ("owner" in rol_detectado)
        or ("profesor" in rol_detectado)
        or ("docente" in ws_activo)
        or ("admin" in ws_activo)
        or (str(is_host_js).lower() == "true")
    )
    is_host_js = "true" if es_host_bool else "false"


    if not my_peer_id:
        my_peer_id = str(kwargs.get("peer_id") or kwargs.get("my_id") or "")
    if not my_peer_id:
        prefix = "host_" if es_host_bool else "stu_"
        ss_pid_key = f"zumi_peer_id_{sala_clean}_{prefix}"
        if ss_pid_key not in st.session_state:
            st.session_state[ss_pid_key] = prefix + uuid.uuid4().hex[:10]
        my_peer_id = st.session_state[ss_pid_key]

    if not user_esc:
        candidatos_nombre = [
            kwargs.get("usuario_actual"),
            kwargs.get("nombre_mostrado"),
            kwargs.get("nombre_usuario"),
            kwargs.get("usuario"),
            kwargs.get("nombre"),
            kwargs.get("user"),
            kwargs.get("display_name"),
        ]
        for k_ss, v_ss in st.session_state.items():
            kl = str(k_ss).lower()
            if isinstance(v_ss, str) and 2 <= len(v_ss.strip()) <= 50:
                if any(w in kl for w in ("usuario", "nombre", "user", "alumno", "docente", "estudiante", "name")):
                    if not any(x in kl for x in ("pass", "clave", "token", "rol", "role", "sala", "url", "id", "bridge")):
                        candidatos_nombre.append(v_ss.strip())
        raw_user = next((str(c).strip() for c in candidatos_nombre if c and str(c).strip()), "")
        if not raw_user:
            raw_user = "Docente CEI" if es_host_bool else "Estudiante CEI"
        user_esc = html.escape(raw_user)

    if not badge_rol:
        badge_rol = "🎓 Docente" if es_host_bool else "👤 Estudiante"
    if not host_cls:
        host_cls = "host" if es_host_bool else ""
    if is_host_js == "false" and es_host_bool:
        is_host_js = "true"
    if not invite_url_esc:
        invite_url_esc = html.escape(str(kwargs.get("invite_url") or kwargs.get("url_invitacion") or ""))
    if not invite_btn_html and es_host_bool:
        invite_btn_html = '<button type="button" class="zbtn" id="btnInvite" onclick="copyInvite()">🔗 Invitar</button>'
    if ice_json == "[]":
        ice_raw = kwargs.get("ice_servers") or kwargs.get("iceServers")
        if not ice_raw:
            try:
                sec_ice = st.secrets.get("ZUMI_ICE_SERVERS") or st.secrets.get("ICE_SERVERS")
                if sec_ice:
                    ice_raw = json.loads(sec_ice) if isinstance(sec_ice, str) else list(sec_ice)
            except Exception:
                ice_raw = None
        if not ice_raw:
            g_stun = ".".join(["stun", "l", "google", "com"]) + ":19302"
            cf_stun = ".".join(["stun", "cloudflare", "com"]) + ":3478"
            relay_host = ".".join(["openrelay", "metered", "ca"])
            ice_raw = [
                {"urls": "stun:" + g_stun},
                {"urls": "stun:" + cf_stun},
                {
                    "urls": "turn:" + relay_host + ":80",
                    "username": "openrelayproject",
                    "credential": "openrelayproject",
                },
                {
                    "urls": "turn:" + relay_host + ":443?transport=tcp",
                    "username": "openrelayproject",
                    "credential": "openrelayproject",
                },
            ]
        ice_json = ice_raw if isinstance(ice_raw, str) else json.dumps(ice_raw)

    last_id_key = f"zumi_last_sig_id_{sala_clean}_{my_peer_id}"
    if last_id_key not in st.session_state:
        st.session_state[last_id_key] = 0

    sala_esc = html.escape(sala_clean)
    zumi_tpl = r"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  html,body{width:100%;height:100%;overflow:hidden;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#0b1120;color:#f8fafc;display:flex;flex-direction:column}
  .ztop{flex-shrink:0;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;background:linear-gradient(90deg,#0f172a,#1d4ed8);padding:8px 14px;border-bottom:2px solid #38bdf8}
  .zpill{background:rgba(255,255,255,0.16);padding:3px 10px;border-radius:999px;font-size:11px;font-weight:700}
  .zmain{flex:1 1 auto;min-height:0;display:flex;width:100%;background:#090d16;overflow:hidden;position:relative}
  .zgrid{flex:1 1 auto;display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px;padding:10px;overflow-y:auto}
  .zgrid.screen-sharing{display:flex!important;flex-direction:row!important;gap:10px;overflow:hidden!important}
  .zgrid.screen-sharing .ztile.is-screen{flex:1 1 auto!important;height:100%!important;min-width:0!important}
  .zgrid.screen-sharing .cam-strip{width:220px;height:100%;flex-shrink:0;display:flex;flex-direction:column;gap:8px;overflow-y:auto;padding-right:4px}
  .zgrid.screen-sharing .cam-strip .ztile{min-height:140px!important;height:140px!important;flex-shrink:0}
  .ztile{position:relative;background:#111827;border:1.5px solid #1e293b;border-radius:12px;overflow:hidden;min-height:220px;display:flex;align-items:center;justify-content:center;transition:all .2s ease}
  .ztile.host{border-color:#38bdf8}
  .ztile.maximized{position:fixed!important;top:46px!important;left:0!important;right:0!important;bottom:54px!important;width:100%!important;height:calc(100% - 100px)!important;z-index:80!important;border-radius:0!important;border:2px solid #38bdf8!important}
  .ztile video{width:100%;height:100%;object-fit:contain;background:#000}
  .ztile.cam-mode video{object-fit:cover}
  #localVideo.mirror{transform:scaleX(-1)}
  .ztag{position:absolute;bottom:10px;left:10px;background:rgba(15,23,42,0.88);padding:4px 10px;border-radius:8px;font-size:11.5px;font-weight:700;border:1px solid #334155;z-index:5}
  .zhand{position:absolute;top:10px;left:10px;background:#eab308;color:#0f172a;padding:4px 10px;border-radius:999px;font-size:11px;font-weight:800;display:none;z-index:5}
  .zmaxbtn{position:absolute;top:10px;right:10px;background:rgba(15,23,42,0.85);color:#f8fafc;border:1px solid #38bdf8;border-radius:8px;padding:4px 9px;font-size:11px;font-weight:700;cursor:pointer;z-index:6}
  .zmaxbtn:hover{background:#1d4ed8}
  .zside{width:270px;flex-shrink:0;background:#1e293b;border-left:2px solid #38bdf8;padding:10px;display:none;flex-direction:column;gap:8px;z-index:85}
  .zside textarea{flex:1;width:100%;background:#0f172a;color:#f8fafc;border:1px solid #475569;border-radius:8px;padding:8px;font-size:13px;resize:none}
  #chatFeed{flex:1;background:#0f172a;border:1px solid #334155;border-radius:8px;padding:8px;overflow-y:auto;font-size:12px;display:flex;flex-direction:column;gap:6px}
  .zdock{flex-shrink:0;min-height:54px;display:flex;justify-content:center;align-items:center;flex-wrap:wrap;gap:6px;background:#111827;padding:8px;border-top:2px solid #1e293b;z-index:90}
  .zbtn{border:1px solid #334155;background:#1e293b;color:#f8fafc;border-radius:8px;padding:6px 10px;font-size:11.5px;font-weight:700;cursor:pointer}
  .zbtn.on{background:#1d4ed8;border-color:#60a5fa}
  .zbtn.muted{background:#b91c1c;border-color:#ef4444}
  .zbtn.hangup{background:#dc2626;border-color:#f87171}
</style></head><body>

  <style>
  .winbar { display:flex; align-items:center; gap:4px; }
  .winbtn { width:28px; height:24px; border:1px solid rgba(255,255,255,0.28); background:rgba(15,23,42,0.55); color:#f8fafc; border-radius:6px; font-size:12px; font-weight:800; cursor:pointer; display:flex; align-items:center; justify-content:center; }
  .winbtn:hover { background:#38bdf8; color:#0f172a; }
  .winbtn.close:hover { background:#ef4444; color:#fff; }
  body.minimized .zdock, body.minimized .zside { display:none !important; }
  body.minimized .zgrid { padding:4px; gap:4px; grid-template-columns:1fr 1fr; }
  body.minimized .ztile { min-height:110px; border-radius:8px; }
  body.minimized .ztag { font-size:9.5px; padding:2px 6px; bottom:4px; left:4px; }
  </style>

  <div class="ztop">
    <div style="font-weight:800;font-size:13px;display:flex;align-items:center;gap:8px;">
      <span>📹 ZUMI CEI</span><span class="zpill">Sala: __SALA__</span>
      <span class="zpill" id="connPill" style="background:#0284c7;">🔄 Conectando aula...</span>
    </div>
    <div style="display:flex;align-items:center;gap:8px;">
      <span class="zpill">__BADGE__: __USER__</span>
      <div class="winbar">
        <button type="button" class="winbtn" id="btnWinMin" title="Minimizar ventana flotante" onclick="toggleWinMin()">
          <svg width="12" height="12" viewBox="0 0 12 12"><line x1="2" y1="9" x2="10" y2="9" stroke="currentColor" stroke-width="1.8"/></svg>
        </button>
        <button type="button" class="winbtn" id="btnWinMax" title="Maximizar / Restaurar" onclick="toggleWinMax()">
          <svg width="12" height="12" viewBox="0 0 12 12"><rect x="2" y="2" width="8" height="8" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>
        </button>
        <button type="button" class="winbtn close" title="Cerrar llamada" onclick="hangUp()">
          <svg width="12" height="12" viewBox="0 0 12 12"><line x1="2.5" y1="2.5" x2="9.5" y2="9.5" stroke="currentColor" stroke-width="1.8"/><line x1="9.5" y1="2.5" x2="2.5" y2="9.5" stroke="currentColor" stroke-width="1.8"/></svg>
        </button>
      </div>
    </div>
  </div>
  <div id="waitingOverlay" style="display:none;position:fixed;inset:46px 0 54px 0;background:rgba(11,17,32,0.92);z-index:95;flex-direction:column;justify-content:center;align-items:center;gap:12px;text-align:center;padding:20px;">
    <div style="font-size:42px;">⏳</div>
    <h3 style="color:#38bdf8;font-size:18px;">Sala de Espera ZUMI CEI</h3>
    <p style="color:#cbd5e1;font-size:13.5px;max-width:380px;">Hemos avisado al anfitrión que estás listo. En cuanto te admita entrarás automáticamente a la clase.</p>
  </div>
  <div id="knockQueueBox" style="position:fixed;top:52px;right:14px;display:flex;flex-direction:column;gap:8px;z-index:105;max-width:340px;"></div>
  <div class="zmain">
    <div class="zgrid" id="videoGrid">
      <div class="ztile cam-mode __HOST_CLS__" id="localTile">
        <video id="localVideo" class="mirror" autoplay muted playsinline></video>
        <div class="zhand" id="localHand">✋ Mano</div>
        <button type="button" class="zmaxbtn" id="maxBtn_localTile" onclick="toggleTileMax('localTile')">⛶ Maximizar</button>
        <div class="ztag">🎙️ Audio On • 📷 __USER__ (Tú)</div>
      </div>
    </div>
    <div class="zside" id="sideChat">
      <div style="font-weight:800;font-size:13px;color:#38bdf8;">💬 Chat en Vivo</div>
      <div id="chatFeed"><div style="color:#94a3b8;">Sala __SALA__ lista.</div></div>
      <div style="display:flex;gap:5px;">
        <input id="chatInput" type="text" placeholder="Escribe..." style="flex:1;padding:6px;border-radius:6px;border:1px solid #475569;background:#0f172a;color:#fff;font-size:12px;" onkeydown="if(event.key==='Enter')sendChat()">
        <button type="button" class="zbtn on" onclick="sendChat()">Enviar</button>
      </div>
    </div>
    <div class="zside" id="sideBoard">
      <div style="font-weight:800;font-size:13px;color:#38bdf8;">📝 Pizarra en Vivo</div>
      <textarea id="zumiNotes" placeholder="Vocabulario o notas..."></textarea>
      <button type="button" class="zbtn" onclick="copyNotes()">📋 Copiar Notas</button>
    </div>
  </div>
  <div class="zdock">
    <button type="button" class="zbtn" id="btnMic" onclick="toggleMic()">🎙️ Audio</button>
    <button type="button" class="zbtn" id="btnCam" onclick="toggleCam()">📷 Cámara</button>
    <button type="button" class="zbtn" id="btnFlip" onclick="flipCam()">🔄 Girar</button>
    <button type="button" class="zbtn" id="btnScreen" onclick="toggleScreen()">🖥️ Pantalla</button>
    <button type="button" class="zbtn" id="btnHand" onclick="toggleHand()">✋ Mano</button>
    <button type="button" class="zbtn" id="btnChat" onclick="togglePanel('sideChat','btnChat')">💬 Chat</button>
    <button type="button" class="zbtn" id="btnBoard" onclick="togglePanel('sideBoard','btnBoard')">📝 Pizarra</button>
    __INVITE_BTN__
    <button type="button" class="zbtn hangup" onclick="hangUp()">📵 Salir</button>
  </div>
  <script>
    window.onerror = function(msg, url, line) {
      var p = document.getElementById('connPill');
      if (p) { p.innerText = '⚠️ JS L' + line + ': ' + msg; p.style.background = '#dc2626'; }
    };
    const SALA_ID = '__SALA__';
    const MY_ID = '__MY_ID__';
    const IS_HOST = __IS_HOST__;
    const MY_NAME = '__USER__';
    const ICE_CFG = { iceServers: __ICE_JSON__ };

    let admitted = IS_HOST;
    const pendingKnocks = {};
    const admittedNames = {};

    function showKnockCard(peerId, peerName) {
      if (!IS_HOST) return;
      const cleanKey = (peerName || peerId).trim().toLowerCase();
      if (pendingKnocks[peerId] || admittedNames[cleanKey]) {
        if (admittedNames[cleanKey]) postSignal({ type: 'admit', to: peerId });
        return;
      }
      pendingKnocks[peerId] = peerName;
      const box = document.getElementById('knockQueueBox');
      if (!box) return;
      const card = document.createElement('div');
      card.id = 'knock_' + peerId;
      card.style.cssText = 'background:#1e293b;border:2px solid #38bdf8;border-radius:12px;padding:10px 12px;box-shadow:0 10px 25px rgba(0,0,0,0.5);display:flex;flex-direction:column;gap:8px;';

      const txt = document.createElement('div');
      txt.style.cssText = 'font-size:12.5px;font-weight:700;color:#f8fafc;';
      txt.innerText = '🔔 ' + peerName + ' solicita entrar';

      const row = document.createElement('div');
      row.style.cssText = 'display:flex;gap:6px;justify-content:flex-end;';

      const btnOk = document.createElement('button');
      btnOk.type = 'button';
      btnOk.innerText = '✅ Admitir';
      btnOk.style.cssText = 'background:#16a34a;color:#fff;border:none;border-radius:7px;padding:5px 10px;font-size:11.5px;font-weight:700;cursor:pointer;';
      btnOk.onclick = function() {
        admittedNames[cleanKey] = true;
        postSignal({ type: 'admit', to: peerId });
        delete pendingKnocks[peerId];
        card.remove();
      };

      const btnNo = document.createElement('button');
      btnNo.type = 'button';
      btnNo.innerText = '❌ Rechazar';
      btnNo.style.cssText = 'background:#dc2626;color:#fff;border:none;border-radius:7px;padding:5px 10px;font-size:11.5px;font-weight:700;cursor:pointer;';
      btnNo.onclick = function() {
        postSignal({ type: 'deny', to: peerId });
        delete pendingKnocks[peerId];
        card.remove();
      };

      row.appendChild(btnOk);
      row.appendChild(btnNo);
      card.appendChild(txt);
      card.appendChild(row);
      box.appendChild(card);
    }


    let localStream = null, activeScreenStream = null;
    let micOn = true, camOn = true, handOn = false, frontCam = true;
    let txCount = 0, rxCount = 0;
    const pcs = {}, peerNames = {}, pendingIce = {}, seenSigIds = new Set();

    function setPill(t, bg) {
      const p = document.getElementById('connPill');
      if (p) { p.innerText = t; p.style.background = bg; }
    }

    function addChat(s, t) {
      const f = document.getElementById('chatFeed');
      const d = document.createElement('div');
      d.innerHTML = '<b style="color:#38bdf8;">' + s + ':</b> ' + String(t).replace(/</g, '&lt;');
      f.appendChild(d);
      f.scrollTop = f.scrollHeight;
    }

    function toggleTileMax(tileId) {
      const tile = document.getElementById(tileId);
      const btn = document.getElementById('maxBtn_' + tileId);
      if (!tile) return;
      const isMax = tile.classList.toggle('maximized');
      document.querySelectorAll('.ztile').forEach(el => {
        if (el.id !== tileId) {
          el.classList.remove('maximized');
          const b = document.getElementById('maxBtn_' + el.id);
          if (b) b.innerText = '⛶ Maximizar';
        }
      });
      if (btn) btn.innerText = isMax ? '🗗 Minimizar' : '⛶ Maximizar';
    }

    function getBridgeState() {
      try {
        if (!window.parent.__zumiBridge) window.parent.__zumiBridge = { outbox: [], inbox: [], pg: '' };
        return window.parent.__zumiBridge;
      } catch (e) {
        if (!window.__zumiBridge) window.__zumiBridge = { outbox: [], inbox: [], pg: '' };
        return window.__zumiBridge;
      }
    }

    function postSignal(payload) {
      const full = Object.assign({ from: MY_ID, name: MY_NAME, isHost: IS_HOST }, payload);
      const st = getBridgeState();
      st.outbox.push(full);
      txCount++;
      if (st.outbox.length > 50) st.outbox = st.outbox.slice(-50);
    }

    async function pollSignals() {
      const st = getBridgeState();
      if (Object.keys(pcs).length === 0 && admitted) {
        const pgTxt = st.pg ? (' • ' + st.pg) : '';
        setPill('🟢 Aula (' + MY_ID.slice(0, 6) + ')' + pgTxt + ' [↑' + txCount + ' ↓' + rxCount + ']', '#16a34a');
      }
      while (st.inbox.length > 0) {
        const pkt = st.inbox.shift();
        if (!pkt || (pkt.id && seenSigIds.has(pkt.id))) continue;
        if (pkt.id) seenSigIds.add(pkt.id);
        let m = null;
        try { m = (typeof pkt.json === 'string') ? JSON.parse(pkt.json) : pkt.json; } catch (e) { continue; }
        if (!m || m.from === MY_ID || (m.to && m.to !== MY_ID)) continue;
        rxCount++;
        await processMsg(m);
      }
    }

    function unlockAudio() {
      document.querySelectorAll('#videoGrid video').forEach(v => {
        if (v.id !== 'localVideo') { v.muted = false; v.volume = 1.0; v.play().catch(() => {}); }
      });
      const ab = document.getElementById('audioBtnFloat');
      if (ab) ab.style.display = 'none';
    }
    document.addEventListener('click', unlockAudio, { passive: true });

    function attachRemoteStream(pid, stream) {
      const tileId = 'tile_' + pid;
      let t = document.getElementById(tileId);
      if (!t) {
        t = document.createElement('div');
        t.className = 'ztile cam-mode' + (pid.startsWith('host_') ? ' host' : '');
        t.id = tileId;
        const lbl = peerNames[pid] || (pid.startsWith('host_') ? '🎓 Docente CEI' : '👤 Estudiante CEI');

        const vEl = document.createElement('video');
        vEl.id = 'vid_' + pid;
        vEl.autoplay = true;
        vEl.playsInline = true;
        vEl.setAttribute('autoplay', '');
        vEl.setAttribute('playsinline', '');


        const hEl = document.createElement('div');
        hEl.className = 'zhand';
        hEl.id = 'hand_' + pid;
        hEl.innerText = '✋ Mano';

        const pipBtn = document.createElement('button');
        pipBtn.type = 'button';
        pipBtn.className = 'zmaxbtn';
        pipBtn.style.right = '96px';
        pipBtn.innerText = '🪟 Flotar';
        pipBtn.onclick = function(ev) {
          ev.stopPropagation();
          unlockAudio();
          if (typeof floatTilePiP === 'function') floatTilePiP('vid_' + pid);
        };

        const bEl = document.createElement('button');
        bEl.type = 'button';
        bEl.className = 'zmaxbtn';
        bEl.id = 'maxBtn_' + tileId;
        bEl.innerText = '⛶ Maximizar';
        bEl.onclick = function(ev) {
          ev.stopPropagation();
          unlockAudio();
          toggleTileMax(tileId);
        };

        const tagEl = document.createElement('div');
        tagEl.className = 'ztag';
        tagEl.id = 'tag_' + pid;
        tagEl.innerText = lbl;

        t.appendChild(vEl);
        t.appendChild(hEl);
        t.appendChild(pipBtn);
        t.appendChild(bEl);
        t.appendChild(tagEl);

        const strip = document.getElementById('camStripSide');
        if (activeScreenStream && strip) {
          strip.appendChild(t);
        } else {
          document.getElementById('videoGrid').appendChild(t);
        }
      }
      const v = document.getElementById('vid_' + pid);
      if (v) {
        if (v.srcObject !== stream) v.srcObject = stream;
        v.muted = false;
        v.volume = 1.0;
        v.play().catch(() => {
          let ab = document.getElementById('audioBtnFloat');
          if (!ab) {
            ab = document.createElement('button');
            ab.id = 'audioBtnFloat';
            ab.type = 'button';
            ab.innerText = '🔊 Toca aquí para escuchar el audio de la clase';
            ab.style.cssText = 'position:fixed;top:52px;left:50%;transform:translateX(-50%);background:#eab308;color:#0f172a;border:none;border-radius:999px;padding:8px 18px;font-weight:800;font-size:12.5px;z-index:110;cursor:pointer;';
            ab.onclick = unlockAudio;
            document.body.appendChild(ab);
          }
          ab.style.display = 'block';
        });
      }
      setPill('🟢 En Vivo (' + (Object.keys(pcs).length + 1) + ')', '#16a34a');
    }

    function dropRemote(pid) {
      if (pcs[pid]) { try { pcs[pid].close(); } catch (e) {} delete pcs[pid]; }
      const t = document.getElementById('tile_' + pid);
      if (t) t.remove();
      setPill('🟢 Aula Lista (' + MY_ID.slice(0, 6) + ')', '#16a34a');
    }

    function createPeerConn(remoteId) {
      if (pcs[remoteId]) return pcs[remoteId];
      const pc = new RTCPeerConnection(ICE_CFG);
      pcs[remoteId] = pc;
      const sendStream = activeScreenStream || localStream;
      if (sendStream) sendStream.getTracks().forEach(trk => pc.addTrack(trk, sendStream));
      pc.onicecandidate = ev => { if (ev.candidate) postSignal({ type: 'ice', to: remoteId, candidate: ev.candidate }); };
      const remoteStream = new MediaStream();
      pc.ontrack = ev => {
        if (ev.streams && ev.streams[0]) attachRemoteStream(remoteId, ev.streams[0]);
        else if (ev.track) { remoteStream.addTrack(ev.track); attachRemoteStream(remoteId, remoteStream); }
      };
      pc.oniceconnectionstatechange = () => {
        const st = pc.iceConnectionState;
        if (st === 'connected' || st === 'completed') setPill('🟢 En Vivo (' + (Object.keys(pcs).length + 1) + ')', '#16a34a');
        else if (st === 'checking') setPill('🔄 ICE verificando ruta...', '#0284c7');
        else if (st === 'failed') dropRemote(remoteId);
      };
      pc.onconnectionstatechange = () => {
        if (pc.connectionState === 'connected') setPill('🟢 Conectado P2P (' + (Object.keys(pcs).length + 1) + ')', '#16a34a');
        else if (pc.connectionState === 'failed' || pc.connectionState === 'closed') dropRemote(remoteId);
      };
      return pc;
    }

    async function flushIce(remoteId) {
      const pc = pcs[remoteId];
      const q = pendingIce[remoteId] || [];
      while (pc && pc.remoteDescription && q.length > 0) {
        const cand = q.shift();
        try { await pc.addIceCandidate(new RTCIceCandidate(cand)); } catch (e) {}
      }
    }

    async function initiateOffer(remoteId) {
      if (pcs[remoteId]) {
        const st = pcs[remoteId].connectionState;
        if (st === 'connected' || st === 'connecting') return;
        try { pcs[remoteId].close(); } catch (e) {} delete pcs[remoteId];
      }
      setPill('🔄 Oferta → ' + remoteId.slice(0, 6), '#0284c7');
      const pc = createPeerConn(remoteId);
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      postSignal({ type: 'offer', to: remoteId, sdp: offer });
    }

    async function processMsg(m) {
      if (!m || m.from === MY_ID) return;
      peerNames[m.from] = (m.isHost ? '🎓 ' : '👤 ') + (m.name || 'Participante');
      const tg = document.getElementById('tag_' + m.from); if (tg) tg.innerText = peerNames[m.from];

      if (m.type === 'knock' && IS_HOST) {
        showKnockCard(m.from, m.name || 'Estudiante');
        return;
      }
      if (m.type === 'admit' && m.to === MY_ID && !admitted) {
        admitted = true;
        const wo = document.getElementById('waitingOverlay');
        if (wo) wo.style.display = 'none';
        setPill('🟢 Admitido, enlazando...', '#16a34a');
        postSignal({ type: 'join' });
        return;
      }
      if (m.type === 'deny' && m.to === MY_ID) {
        const wo = document.getElementById('waitingOverlay');
        if (wo) wo.innerHTML = '<div style="font-size:42px;">🚫</div><h3 style="color:#f87171;">Acceso no autorizado por el anfitrión</h3>';
        return;
      }
      if (!admitted) return;

      if (m.type === 'join') {
        if (pcs[m.from]) {
          try { pcs[m.from].close(); } catch (e) {}
          delete pcs[m.from];
        }
        delete pendingIce[m.from];
        postSignal({ type: 'welcome', to: m.from });
        if (MY_ID < m.from) await initiateOffer(m.from);
      } else if (m.type === 'welcome' && m.to === MY_ID) {
        if (!pcs[m.from] && MY_ID < m.from) await initiateOffer(m.from);
      } else if (m.type === 'offer' && m.to === MY_ID) {
        if (pcs[m.from] && pcs[m.from].connectionState === 'connected') return;
        if (pcs[m.from]) { try { pcs[m.from].close(); } catch (e) {} delete pcs[m.from]; }
        setPill('🔄 Recibiendo oferta...', '#0284c7');
        const pc = createPeerConn(m.from);
        await pc.setRemoteDescription(new RTCSessionDescription(m.sdp));
        await flushIce(m.from);
        const ans = await pc.createAnswer();
        await pc.setLocalDescription(ans);
        postSignal({ type: 'answer', to: m.from, sdp: ans });
        setPill('🔄 Answer enviado → ' + m.from.slice(0, 6), '#0284c7');
      } else if (m.type === 'answer' && m.to === MY_ID) {
        const pc = pcs[m.from];
        if (pc && !pc.remoteDescription) {
          await pc.setRemoteDescription(new RTCSessionDescription(m.sdp));
          await flushIce(m.from);
          setPill('🔄 Answer recibido, negociando ICE...', '#0284c7');
        }
      } else if (m.type === 'ice' && m.to === MY_ID && m.candidate) {
        if (!pendingIce[m.from]) pendingIce[m.from] = [];
        pendingIce[m.from].push(m.candidate);
        await flushIce(m.from);
      } else if (m.type === 'chat') {
        addChat(m.name, m.text);
      } else if (m.type === 'hand') {
        const hb = document.getElementById('hand_' + m.from); if (hb) hb.style.display = m.raised ? 'block' : 'none';
      } else if (m.type === 'bye') {
        dropRemote(m.from);
      }
    }

    async function initRoom() {
      try {
        localStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: true });
        document.getElementById('localVideo').srcObject = localStream;
      } catch (e) {
        try {
          localStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
          document.getElementById('localVideo').srcObject = localStream;
        } catch (e2) {
          const cv = document.createElement('canvas');
          cv.width = 640;
          cv.height = 360;
          localStream = cv.captureStream(5);
        }
      }
      setInterval(pollSignals, 400);
      if (IS_HOST) {
        setPill('🟢 Sala Abierta (Anfitrión ' + MY_ID.slice(0, 6) + ')', '#16a34a');
        postSignal({ type: 'join' });
        setInterval(() => {
          if (Object.keys(pcs).length === 0) postSignal({ type: 'join' });
        }, 8000);
      } else {
        const wo = document.getElementById('waitingOverlay');
        if (wo) wo.style.display = 'flex';
        setPill('⏳ Esperando admisión (' + MY_ID.slice(0, 6) + ')', '#d97706');
        postSignal({ type: 'knock' });
        setInterval(() => {
          if (!admitted) postSignal({ type: 'knock' });
        }, 4000);
      }
    }

    function toggleMic() {
      if (!localStream) return;
      micOn = !micOn;
      localStream.getAudioTracks().forEach(t => t.enabled = micOn);
      const b = document.getElementById('btnMic');
      b.innerText = micOn ? '🎙️ Audio' : '🔇 Mudo';
      b.classList.toggle('muted', !micOn);
    }

    function toggleCam() {
      if (!localStream) return;
      camOn = !camOn;
      localStream.getVideoTracks().forEach(t => t.enabled = camOn);
      const b = document.getElementById('btnCam');
      b.innerText = camOn ? '📷 Cámara' : '🚫 Off';
      b.classList.toggle('muted', !camOn);
    }

    function toggleHand() {
      handOn = !handOn;
      document.getElementById('localHand').style.display = handOn ? 'block' : 'none';
      document.getElementById('btnHand').classList.toggle('on', handOn);
      postSignal({ type: 'hand', raised: handOn });
    }

    function togglePanel(pid, bid) {
      ['sideChat', 'sideBoard'].forEach((p, i) => {
        const e = document.getElementById(p);
        const b = document.getElementById(['btnChat', 'btnBoard'][i]);
        const open = (p === pid && e.style.display !== 'flex');
        e.style.display = open ? 'flex' : 'none';
        b.classList.toggle('on', open);
      });
    }

    function sendChat() {
      const i = document.getElementById('chatInput');
      const t = i.value.trim();
      if (!t) return;
      addChat(MY_NAME, t);
      postSignal({ type: 'chat', text: t });
      i.value = '';
    }

    function copyNotes() {
      const t = document.getElementById('zumiNotes').value;
      if (navigator.clipboard && t) navigator.clipboard.writeText(t);
    }

    function copyInvite() {
      if (!IS_HOST) return;
      const b = document.getElementById('btnInvite');
      if (b && navigator.clipboard) {
        navigator.clipboard.writeText('__INVITE_URL__');
        b.innerText = '✅ Copiado';
        setTimeout(() => b.innerText = '🔗 Invitar', 2000);
      }
    }

    async function floatTilePiP(videoId) {
      const v = document.getElementById(videoId);
      if (!v) return;
      try {
        if (document.pictureInPictureElement === v) {
          await document.exitPictureInPicture();
        } else if (document.pictureInPictureEnabled && v.readyState >= 2) {
          await v.requestPictureInPicture();
        }
      } catch (e) {}
    }

    function applyScreenLayout(active) {
      const grid = document.getElementById('videoGrid');
      const localTile = document.getElementById('localTile');
      if (!grid || !localTile) return;
      let strip = document.getElementById('camStripSide');

      if (active) {
        grid.classList.add('screen-sharing');
        localTile.classList.add('is-screen');
        localTile.classList.remove('cam-mode');
        if (!strip) {
          strip = document.createElement('div');
          strip.id = 'camStripSide';
          strip.className = 'cam-strip';
          grid.appendChild(strip);
        }
        document.querySelectorAll('#videoGrid > .ztile').forEach(t => {
          if (t.id !== 'localTile') strip.appendChild(t);
        });
      } else {
        grid.classList.remove('screen-sharing');
        localTile.classList.remove('is-screen');
        localTile.classList.add('cam-mode');
        if (strip) {
          while (strip.firstChild) grid.appendChild(strip.firstChild);
          strip.remove();
        }
      }
    }

    async function toggleScreen() {
      const btn = document.getElementById('btnScreen');
      const vid = document.getElementById('localVideo');
      if (activeScreenStream) {
        try { activeScreenStream.getTracks().forEach(t => t.stop()); } catch (e) {}
        activeScreenStream = null;
        btn.innerText = '🖥️ Pantalla';
        btn.classList.remove('muted');
        vid.srcObject = localStream;
        if (frontCam) vid.classList.add('mirror');
        applyScreenLayout(false);
        if (document.pictureInPictureElement) {
          try { await document.exitPictureInPicture(); } catch (e) {}
        }
        const ct = localStream && localStream.getVideoTracks()[0];
        Object.values(pcs).forEach(pc => {
          const s = pc.getSenders().find(x => x.track && x.track.kind === 'video');
          if (s && ct) s.replaceTrack(ct);
        });
        return;
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) return;
      try {
        const ss = await navigator.mediaDevices.getDisplayMedia({
          video: { displaySurface: 'window' },
          audio: true
        });
        activeScreenStream = ss;
        const st = ss.getVideoTracks()[0];
        btn.innerText = '🛑 Detener';
        btn.classList.add('muted');
        vid.classList.remove('mirror');
        vid.srcObject = ss;
        applyScreenLayout(true);
        const ct = ss.getVideoTracks()[0];
        Object.values(pcs).forEach(pc => {
          const s = pc.getSenders().find(x => x.track && x.track.kind === 'video');
          if (s) s.replaceTrack(ct);
        });
        const remoteVid = document.querySelector('#camStripSide video') || document.querySelector('#videoGrid video:not(#localVideo)');
        if (remoteVid && document.pictureInPictureEnabled && remoteVid.readyState >= 2) {
          remoteVid.requestPictureInPicture().catch(() => {});
        }
        st.onended = () => toggleScreen();
      } catch (e) {
        activeScreenStream = null;
      }
    }


    async function flipCam() {
      frontCam = !frontCam;
      try {
        const ns = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: frontCam ? 'user' : 'environment' },
          audio: true
        });
        if (localStream) localStream.getTracks().forEach(t => t.stop());
        localStream = ns;
        const lv = document.getElementById('localVideo');
        lv.srcObject = ns;
        lv.classList.toggle('mirror', frontCam);
        const vt = ns.getVideoTracks()[0];
        Object.values(pcs).forEach(pc => {
          const s = pc.getSenders().find(x => x.track && x.track.kind === 'video');
          if (s && vt) s.replaceTrack(vt);
        });
      } catch (e) {}
    }

    function hangUp() {
      postSignal({ type: 'bye' });
      try {
        if (localStream) localStream.getTracks().forEach(t => t.stop());
        Object.values(pcs).forEach(pc => pc.close());
      } catch (e) {}
      document.body.innerHTML = '<div style="height:100%;display:flex;flex-direction:column;justify-content:center;align-items:center;background:#0b1120;color:#fff;gap:12px;"><div style="font-size:40px;">📴</div><h2>Llamada finalizada</h2><button onclick="window.location.reload()" style="background:#1d4ed8;color:#fff;border:none;border-radius:8px;padding:10px 18px;font-weight:700;cursor:pointer;">🔄 Volver a entrar</button></div>';
    }

    window.addEventListener('load', initRoom);
  </script></body></html>"""

    zumi_html = (
        zumi_tpl
        .replace("__ROL__", "🎓 Docente CEI" if es_moderador else "👤 Estudiante CEI")
        .replace("__BADGE__", badge_rol)
        .replace("__USER__", user_esc)
        .replace("__HOST_CLS__", host_cls)
        .replace("__INVITE_BTN__", invite_btn_html)
        .replace("__MY_ID__", my_peer_id)
        .replace("__IS_HOST__", is_host_js)
        .replace("__ICE_JSON__", ice_json)
        .replace("__INVITE_URL__", invite_url_esc)
    )
    components.html(zumi_html, height=altura_px, scrolling=False)

    import logging
    logging.getLogger("streamlit.elements.iframe").setLevel(logging.ERROR)

    @st.fragment(run_every=0.7)
    def _zumi_python_pg_bridge():
        raw_val = ""
        try:
            qp_raw = st.query_params.get("zsig", "")
            if isinstance(qp_raw, list):
                qp_raw = qp_raw[0] if qp_raw else ""
            raw_val = str(qp_raw or "")
        except Exception:
            raw_val = ""

        payload_list_str = ""
        cur_sig_id = ""
        if raw_val:
            try:
                parsed = json.loads(raw_val)
                if isinstance(parsed, dict) and "pkts" in parsed:
                    payload_list_str = json.dumps(parsed["pkts"])
                    cur_sig_id = str(parsed.get("id") or parsed.get("seq") or "")
                elif isinstance(parsed, list):
                    payload_list_str = raw_val
                    cur_sig_id = str(hash(raw_val))
            except Exception:
                payload_list_str = ""

        last_seq_key = f"zumi_last_sig_token_{sala_clean}"
        if cur_sig_id and cur_sig_id == st.session_state.get(last_seq_key, ""):
            payload_list_str = ""
        elif cur_sig_id:
            st.session_state[last_seq_key] = cur_sig_id

        incoming_rows, new_last_id, pg_status = _zumi_pg_bridge_sync(
            sala_clean=sala_clean,
            my_peer_id=my_peer_id,
            outbox_json=payload_list_str,
            last_id=int(st.session_state.get(last_id_key, 0)),
        )
        st.session_state[last_id_key] = new_last_id
        in_json = json.dumps(incoming_rows).replace("</", "<\\/")
        pg_status_js = json.dumps(pg_status)
        pump_js = (
            "<script>(function(){try{const p=window.parent;"
            "if(!p.__zumiBridge)p.__zumiBridge={outbox:[],inbox:[],pg:'',seq:0};"
            f"p.__zumiBridge.pg={pg_status_js};"
            f"const inc={in_json};"
            "if(Array.isArray(inc))for(const it of inc)p.__zumiBridge.inbox.push(it);"
            "const out=p.__zumiBridge.outbox.splice(0,25);"
            "if(out.length>0){"
            "p.__zumiBridge.seq=(p.__zumiBridge.seq||0)+1;"
            "const tok=Date.now()+'_'+p.__zumiBridge.seq;"
            "const u=new URL(p.location.href);"
            "u.searchParams.set('zsig',JSON.stringify({id:tok,pkts:out}));"
            "p.history.replaceState(null,'',u.toString());"
            "p.dispatchEvent(new PopStateEvent('popstate'));"
            "}"
            "}catch(e){}})();</script>"
        )
        components.html(pump_js, height=0)

    _zumi_python_pg_bridge()


def render_centro_zumi_cei(
    usuario_actual: str,
    rol_actual: str = "Estudiante",
    is_owner: bool = False,
    es_docente_o_admin: bool = False,
):

    """
    Interfaz Principal de ZUMI (Videollamadas Oficiales de Career English Institute).
    Permite crear aulas virtuales, unirse con un clic, compartir invitación y auditar asistencia.
    """
    st.markdown(
        """
        <style>
        #MainMenu, header, footer, [data-testid="stToolbar"], [data-testid="stDecoration"],
        [data-testid="stStatusWidget"], .viewerBadge_container__1QSob,
        .styles_viewerBadge__1yB5_, div[class*="viewerBadge"] {
            display: none !important;
            visibility: hidden !important;
        }
        [data-stale="true"], .stale-element, div[data-testid="stVerticalBlock"],
        [data-testid="stCustomComponentV1"], iframe {
            opacity: 1 !important;
            transition: none !important;
            filter: none !important;
        }
        </style>

        """,
        unsafe_allow_html=True,
    )
    ensure_zumi_schema()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    base_url, _ = _get_zumi_urls_from_secrets()
    try:
        u_sec = str(st.secrets.get("APP_BASE_URL") or "").strip().rstrip("/")
        if u_sec.startswith("http"):
            base_url = u_sec
    except Exception:
        pass

    st.markdown("## 📹 ZUMI — Plataforma Oficial de Videollamadas CEI")
    st.caption(
        f"Aulas virtuales HD en tiempo real de **Career English Institute** (`{ahora_son.strftime('%Y-%m-%d %H:%M hrs')}` Sonora) • "
        "Con cámara, micrófono, compartir pantalla, chat y registro automático de asistencia."
    )

    with st.expander("📲 Descargar App Oficial ZUMI para Android (.APK) y Código QR", expanded=False):
        web_zumi_url, apk_zumi_url = _get_zumi_urls_from_secrets()
        install_page_zumi = (
            f"https://github.io"
            f"&app={urllib.parse.quote(web_zumi_url, safe='')}"
            f"&apk={urllib.parse.quote(apk_zumi_url, safe='')}"
        )

        import io
        import qrcode
        buf_qz = io.BytesIO()
        qrcode.make(install_page_zumi).save(buf_qz, format="PNG")
        qr_zumi_bytes = buf_qz.getvalue()

        c_apk1, c_apk2 = st.columns([2.1, 1.1])
        with c_apk1:
            with st.container(border=True):
                st.markdown("##### 📱 Descarga Directa e Instalación de ZUMI CEI")
                st.caption("Instala la App oficial de videollamadas en tu celular Android o ábrela en cualquier navegador.")
                st.link_button(
                    "⬇️ DESCARGAR APP ZUMI ANDROID (.APK — 3.45 MB)",
                    url=apk_zumi_url,
                    type="primary",
                    width="stretch",
                )
                st.link_button(
                    "📲 Abrir Instalador Oficial ZUMI (Móvil / PC)",
                    url=install_page_zumi,
                    type="secondary",
                    width="stretch",
                )
                st.link_button(
                    "🌐 Abrir Aula Virtual ZUMI Directo en Navegador →",
                    url=web_zumi_url,
                    width="stretch",
                )
        with c_apk2:
            with st.container(border=True):
                st.markdown("##### 📲 QR Oficial ZUMI")
                st.image(qr_zumi_bytes, width=165, caption="Escanea para instalar ZUMI")
                st.download_button(
                    "⬇️ Descargar QR ZUMI (PNG)",
                    data=qr_zumi_bytes,
                    file_name="QR_Instalar_App_ZUMI_CEI.png",
                    mime="image/png",
                    width="stretch",
                    key="btn_dl_qr_zumi_png",
                )

    sala_url_param = str(st.query_params.get("zumi_sala") or "").strip()
    if sala_url_param and not st.session_state.get("zumi_sala_activa"):
        st.session_state["zumi_sala_activa"] = sala_url_param

    puede_crear_sala = bool(is_owner or es_docente_o_admin)

    if puede_crear_sala:
        with st.expander("➕ Crear Nueva Sala de Clase Virtual ZUMI", expanded=not bool(st.session_state.get("zumi_sala_activa"))):
            c_z1, c_z2, c_z3 = st.columns([1.8, 0.9, 1.3])
            with c_z1:
                tit_clase = st.text_input(
                    "Título de la Clase / Grupo:",
                    placeholder="Ej: Conversación B1 — Turno Vespertino",
                    key="in_zumi_titulo_clase",
                )
            with c_z2:
                niv_zumi = st.selectbox(
                    "Nivel CEFR:",
                    ["A1", "A2", "B1", "B2", "C1", "C2", "General"],
                    index=2,
                    key="sb_zumi_nivel_cefr",
                )
            with c_z3:
                hor_zumi = st.text_input(
                    "Horario (Opcional):",
                    placeholder="Ej: Lun-Mié-Vie 6:00 PM",
                    key="in_zumi_horario",
                )

            if st.button("🚀 Abrir e Iniciar Aula Virtual ZUMI", type="primary", width="stretch", key="btn_create_zumi_room"):
                titulo_final = tit_clase.strip() or f"Clase en Vivo {niv_zumi} — {usuario_actual}"
                cod_nuevo = crear_sala_zumi_pg(
                    titulo_clase=titulo_final,
                    nivel_cefr=niv_zumi,
                    docente_anfitrion=usuario_actual,
                    horario_programado=hor_zumi.strip(),
                )
                st.session_state["zumi_sala_activa"] = cod_nuevo
                st.rerun()

    salas_activas = []
    conn = _open_zumi_pg()
    if conn:
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT codigo_sala, titulo_clase, nivel_cefr, docente_anfitrion, horario_programado, created_at
                    FROM cei_zumi_salas
                    WHERE estatus_sala = 'ACTIVA'
                    ORDER BY id DESC
                    LIMIT 25;
                """)
                for r in cur.fetchall():
                    salas_activas.append({
                        "codigo": str(r[0]),
                        "titulo": str(r[1]),
                        "nivel": str(r[2]),
                        "docente": str(r[3]),
                        "horario": str(r[4] or "En vivo"),
                    })
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass


    c_u1, c_u2, c_u3 = st.columns([2.2, 1.0, 1.0])
    opciones_salas = {
        f"[{s['nivel']}] {s['titulo']} — Prof. {s['docente']} ({s['codigo']})": s["codigo"]
        for s in salas_activas
    }
    if not opciones_salas:
        opciones_salas["[GENERAL] Aula Institucional Abierta CEI (CEI-ZUMI-GENERAL-01)"] = "CEI-ZUMI-GENERAL-01"

    with c_u1:
        sel_sala_lbl = st.selectbox(
            "📡 Seleccionar Aula Virtual ZUMI Disponible:",
            list(opciones_salas.keys()),
            key="sb_zumi_join_room",
        )
        cod_seleccionado = opciones_salas[sel_sala_lbl]
    with c_u2:
        st.write("")
        if st.button("📹 Entrar a Clase ZUMI", type="primary", width="stretch", key="btn_join_zumi_now"):
            st.session_state["zumi_sala_activa"] = cod_seleccionado
            st.rerun()
    with c_u3:
        st.write("")
        if st.session_state.get("zumi_sala_activa"):
            if st.button("📴 Salir del Aula", type="secondary", width="stretch", key="btn_leave_zumi_now"):
                st.session_state["zumi_sala_activa"] = ""
                st.session_state["zumi_panel_central_activo"] = False
                st.session_state["zumi_ver_leccion_inline"] = False
                if "zumi_sala" in st.query_params:
                    del st.query_params["zumi_sala"]
                st.rerun()

    sala_en_curso = str(st.session_state.get("zumi_sala_activa") or "").strip()
    if sala_en_curso:
        registrar_ingreso_zumi_pg(
            codigo_sala=sala_en_curso,
            usuario=usuario_actual,
            rol=rol_actual,
        )
        link_invitacion = f"{base_url}/?zumi_sala={sala_en_curso}"
        panel_central_abierto = bool(st.session_state.get("zumi_panel_central_activo", False))
 
        with st.container(border=True):
            st.success(
                f"🟢 **Aula Virtual ZUMI:** `{sala_en_curso}` • "
                f"Asistencia activa para **{usuario_actual}**."
            )

        if puede_crear_sala and not panel_central_abierto:
            st.code(link_invitacion, language="text")
            st.caption("📲 Copia y envía este enlace por WhatsApp a tus estudiantes para que entren directo a esta clase.")

        altura_camaras = 310 if panel_central_abierto else 680
        try:
            _render_sala_webrtc_zumi(
                codigo_sala=sala_en_curso,
                nombre_participante=usuario_actual,
                es_moderador=puede_crear_sala,
                altura_px=altura_camaras,
            )
        except Exception as _err_sala:
            st.error(f"⚠️ Error al cargar el aula virtual ZUMI: {_err_sala}")

        if panel_central_abierto:
            st.divider()
            st.markdown(
                "#### 🎓 Ecosistema Completo: Mi Panel Estudiantil / Panel Educativo (Dentro de ZUMI)"
            )
    if puede_crear_sala:
        with st.expander("📋 Bitácora de Asistencias en Vivo por ZUMI", expanded=False):
            conn_a = _open_zumi_pg()
            if conn_a:
                try:
                    with conn_a.cursor() as cur_a:
                        cur_a.execute("""
                            SELECT fecha_sonora, hora_ingreso, codigo_sala, usuario_participante, rol_participante, huella_sha256
                            FROM cei_zumi_asistencias
                            ORDER BY id DESC
                            LIMIT 100;
                        """)
                        rows_a = [
                            {
                                "Fecha": str(ra[0]),
                                "Hora Ingreso (Sonora)": str(ra[1]),
                                "Sala ZUMI": str(ra[2]),
                                "Participante": str(ra[3]),
                                "Rol": str(ra[4]),
                                "Sello SHA-256": str(ra[5])[:16] + "...",
                            }
                            for ra in cur_a.fetchall()
                        ]
                        if rows_a:
                            df_za = pd.DataFrame(rows_a)
                            st.dataframe(df_za, width="stretch", hide_index=True)
                            st.download_button(
                                label="📥 Exportar Asistencias ZUMI (CSV)",
                                data=df_za.to_csv(index=False).encode("utf-8-sig"),
                                file_name=f"Asistencias_ZUMI_CEI_{ahora_son.date()}.csv",
                                mime="text/csv",
                                key="btn_dl_zumi_asist_csv",
                            )
                        else:
                            st.info("Aún no hay registros de ingreso en ZUMI.")
                except Exception:
                    pass
                finally:
                    try:
                        conn_a.close()
                    except Exception:
                        pass

# ==============================================================================
# ARRANQUE DIRECTO DE ZUMI (ESTÁNDAR INSTITUCIONAL ZERO-TRUST Y SALA DE ESPERA)
# ==============================================================================
def _autenticar_participante_zumi_pg(identificador: str, clave: str) -> dict | None:
    """Valida credenciales contra Owner Secrets y users_padron (clave_hash) en PostgreSQL."""
    id_clean = str(identificador or "").strip()
    pw_clean = str(clave or "").strip()
    if not id_clean or not pw_clean:
        return None

    # 1. Validación directa del Owner desde st.secrets
    try:
        ow_u = str(st.secrets.get("OWNER_USER") or st.secrets.get("owner_user") or "").strip()
        ow_p = str(st.secrets.get("OWNER_PASSWORD") or st.secrets.get("owner_password") or "").strip()
        if ow_u and ow_p and id_clean.lower() == ow_u.lower() and pw_clean == ow_p:
            return {
                "usuario": ow_u,
                "nombre_completo": str(st.secrets.get("OWNER_NAME") or ow_u).strip(),
                "matricula": "OWNER-CEI",
                "rol": "Owner / Dirección General",
                "is_owner": True,
                "es_docente_o_admin": True,
            }
    except Exception:
        pass

    # 2. Conexión directa a PostgreSQL (URL o parámetros PG_HOST/PG_USER/PG_PASSWORD)
    conn = _open_zumi_pg()
    if not conn and psycopg is not None:
        try:
            pg_h = str(st.secrets.get("PG_HOST") or "").strip()
            pg_p = int(st.secrets.get("PG_PORT") or 6543)
            pg_d = str(st.secrets.get("PG_DBNAME") or "postgres").strip()
            pg_u = str(st.secrets.get("PG_USER") or "").strip()
            pg_w = str(st.secrets.get("PG_PASSWORD") or "").strip()
            if pg_h and pg_u and pg_w:
                conn = psycopg.connect(
                    host=pg_h, port=pg_p, dbname=pg_d, user=pg_u, password=pg_w,
                    sslmode="require", connect_timeout=8
                )
        except Exception:
            conn = None

    if not conn:
        st.warning("⚠️ Sin enlace activo con la base de datos institucional. Revisa PG_HOST / DATABASE_URL en Secrets.")
        return None

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT usuario, clave_hash, rol, COALESCE(matricula, ''), COALESCE(estatus, 'Activo'), COALESCE(nivel_cefr, 'B1')
                FROM users_padron
                WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s))
                   OR LOWER(TRIM(COALESCE(matricula, ''))) = LOWER(TRIM(%s))
                LIMIT 1;
            """, (id_clean, id_clean))
            row = cur.fetchone()
            if not row:
                return None

            u_db = str(row[0] or "").strip()
            val_pw = str(row[1] or "").strip()
            rol_db = str(row[2] or "Estudiante").strip()
            m_db = str(row[3] or "").strip()
            est_db = str(row[4] or "Activo").strip().lower()
            niv_db = str(row[5] or "B1").strip()

            if est_db != "activo":
                st.warning("⛔ Tu cuenta estudiantil se encuentra actualmente Inactiva. Contacta a Administración CEI.")
                return None

            pw_sha = hashlib.sha256(pw_clean.encode("utf-8")).hexdigest()
            pw_ok = (pw_clean == val_pw or pw_sha == val_pw)
            if not pw_ok and "$" in val_pw:
                try:
                    from werkzeug.security import check_password_hash
                    pw_ok = check_password_hash(val_pw, pw_clean)
                except Exception:
                    parts_s = val_pw.split("$")
                    if len(parts_s) == 2:
                        pw_ok = (hashlib.sha256((parts_s[0] + pw_clean).encode("utf-8")).hexdigest() == parts_s[1])

            if pw_ok:
                rol_low = rol_db.lower()
                es_owner_z = ("owner" in rol_low or "propietario" in rol_low)
                es_doc_z = es_owner_z or any(
                    k in rol_low for k in ("docente", "teacher", "profesor", "admin", "staff", "coordinador")
                )
                return {
                    "usuario": u_db,
                    "nombre_completo": u_db,
                    "matricula": m_db,
                    "nivel_cefr": niv_db,
                    "rol": "Owner / Dirección" if es_owner_z else ("Docente / Anfitrión" if es_doc_z else "Estudiante"),
                    "is_owner": es_owner_z,
                    "es_docente_o_admin": es_doc_z,
                }
    except Exception as e_auth:
        st.error(f"Error en verificación de identidad: {e_auth}")
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return None

if not st.session_state.get("authenticated"):
    try:
        st.set_page_config(
            page_title="ZUMI — Aula Virtual Segura CEI",
            page_icon="📹",
            layout="wide",
        )
    except Exception:
        pass

    ahora_son_z = datetime.now(ZoneInfo("America/Hermosillo"))
    st.markdown(
        f"""
        <div style="background:linear-gradient(90deg,#0b1120 0%,#1e3a8a 55%,#0284c7 100%);padding:18px 24px;border-radius:14px;margin-bottom:16px;border-bottom:3px solid #38bdf8;box-shadow:0 8px 24px rgba(15,23,42,0.22);">
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
            <div>
              <h2 style="color:#ffffff;margin:0;font-size:21px;letter-spacing:0.3px;">📹 ZUMI — AULA VIRTUAL CEI</h2>
              <p style="color:#bae6fd;margin:4px 0 0 0;font-size:13px;">Career English Institute • Agua Prieta, Sonora • Sincronización Horaria Oficial ({ahora_son_z.strftime('%H:%M hrs UTC-7')})</p>
            </div>
            <div style="background:rgba(255,255,255,0.14);padding:6px 14px;border-radius:999px;color:#ffffff;font-size:12px;font-weight:700;">
              🛡️ Acceso Verificado • Cifrado WebRTC + SHA-256
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    perfil_zumi_act = st.session_state.get("zumi_verified_profile")
    if isinstance(perfil_zumi_act, dict) and perfil_zumi_act.get("usuario"):
        c_top_z1, c_top_z2 = st.columns([3.2, 1.0])
        with c_top_z1:
            mat_tag = f" • 🆔 Matrícula: `{perfil_zumi_act['matricula']}`" if perfil_zumi_act.get("matricula") else ""
            st.success(
                f"✅ **Sesión Verificada en ZUMI:** **{perfil_zumi_act['nombre_completo']}** "
                f"(`{perfil_zumi_act['usuario']}`){mat_tag} • 🏷️ **Perfil:** **{perfil_zumi_act['rol']}**"
            )
        with c_top_z2:
            if st.button("🚪 Cerrar Sesión ZUMI", type="secondary", width="stretch", key="btn_zumi_standalone_logout"):
                st.session_state["zumi_verified_profile"] = None
                st.session_state["zumi_sala_activa"] = ""
                st.rerun()

        render_centro_zumi_cei(
            usuario_actual=perfil_zumi_act["usuario"],
            rol_actual=perfil_zumi_act["rol"],
            is_owner=bool(perfil_zumi_act.get("is_owner")),
            es_docente_o_admin=bool(perfil_zumi_act.get("es_docente_o_admin")),
        )
    else:
        col_gate_l, col_gate_r = st.columns([1.35, 1.15])
        with col_gate_l:
            with st.container(border=True):
                st.markdown("#### 🔐 Acceso Institucional Verificado (Alumnos y Docentes CEI)")
                st.caption("Ingresa con tu **Usuario o Matrícula** y tu **Contraseña oficial de CEI** para validar tu identidad y registrar tu asistencia automáticamente.")
                z_user_in = st.text_input(
                    "👤 Usuario o Matrícula CEI:",
                    placeholder="Ej: CEI-2026-014 o tu usuario",
                    key="in_zumi_auth_user",
                )
                z_pass_in = st.text_input(
                    "🔑 Contraseña Institucional:",
                    type="password",
                    placeholder="Ingresa tu contraseña CEI",
                    key="in_zumi_auth_pass",
                )
                if st.button("🚀 Verificar Identidad y Entrar al Aula", type="primary", width="stretch", key="btn_zumi_auth_login"):
                    perfil_ok = _autenticar_participante_zumi_pg(z_user_in, z_pass_in)
                    if perfil_ok:
                        st.session_state["zumi_verified_profile"] = perfil_ok
                        st.rerun()
                    else:
                        st.error("❌ Credenciales no reconocidas en el padrón oficial de CEI. Verifica tu usuario/matrícula y contraseña.")

        with col_gate_r:
            with st.container(border=True):
                st.markdown("#### 🎟️ Acceso Clase Muestra / Invitado Autorizado")
                st.caption("Si aún no tienes matrícula y recibiste invitación directa de coordinación académica, ingresa tu nombre y código de pase.")
                z_guest_nom = st.text_input(
                    "📝 Nombre Completo del Invitado:",
                    placeholder="Ej: Carlos Mendoza",
                    key="in_zumi_guest_nom",
                ).strip()
                z_guest_pin = st.text_input(
                    "🛡️ Código de Pase Académico:",
                    type="password",
                    placeholder="Solicítalo a tu asesor CEI",
                    key="in_zumi_guest_pin",
                ).strip()
                pin_valido = str(st.secrets.get("ZUMI_GUEST_PIN") or "CEI2026").strip()
                if st.button("🎟️ Entrar como Invitado Verificado", type="secondary", width="stretch", key="btn_zumi_guest_enter"):
                    if len(z_guest_nom) >= 4 and z_guest_pin == pin_valido:
                        st.session_state["zumi_verified_profile"] = {
                            "usuario": f"{z_guest_nom} (Invitado)",
                            "nombre_completo": z_guest_nom,
                            "matricula": "INV-MUESTRA",
                            "rol": "Invitado Clase Muestra",
                            "is_owner": False,
                            "es_docente_o_admin": False,
                        }
                        st.rerun()
                    else:
                        st.warning("⚠️ Ingresa tu nombre completo y un Código de Pase Académico válido.")


