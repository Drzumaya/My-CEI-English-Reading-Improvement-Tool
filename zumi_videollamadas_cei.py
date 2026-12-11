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
    web_default = "https://" + "videollamadaceizumi.streamlit.app"
    apk_default = "https://" + "https://github.com"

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
    """Intercambia señales WebRTC (Offer/Answer/ICE/Chat) con latencia mínima en Supabase PostgreSQL."""
    conn = _open_zumi_pg()
    if not conn:
        return []
    mensajes_entrantes = []
    try:
        with conn.cursor() as cur:
            # Limpieza ocasional (1 de cada 25 llamadas) para no frenar cada tick de 250ms
            if int(time.time() * 10) % 25 == 0:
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
        {"urls": "stun:" + ".".join(["stun", "l", "google", "com"]) + ":19302"},
        {"urls": "stun:" + ".".join(["stun", "cloudflare", "com"]) + ":3478"},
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
        cf_host = ".".join(["rtc", "live", "cloudflare", "com"])
        url_cf = f"https://{cf_host}/v1/turn/keys/{key_id}/credentials/generate-ice-servers"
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


#F7.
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
    

def _render_sala_webrtc_zumi(
    codigo_sala: str,
    nombre_participante: str,
    es_moderador: bool = False,
    altura_px: int = 690,
):
    """Motor WebRTC Multi-Participante Nativo con Puente Python-PostgreSQL + Cloudflare TURN."""
    sala_clean = re.sub(r"[^a-zA-Z0-9_-]", "", str(codigo_sala or "CEI-ZUMI-GENERAL"))

    peer_ss_key = f"zumi_fixed_peer_{sala_clean}_{es_moderador}"
    if peer_ss_key not in st.session_state:
        prefix_p = "host_" if es_moderador else "stu_"
        st.session_state[peer_ss_key] = prefix_p + hashlib.sha256(
            f"{nombre_participante}:{time.time()}:{os.urandom(4).hex()}".encode()
        ).hexdigest()[:10]
    my_peer_id = st.session_state[peer_ss_key]

    last_id_key = f"zumi_last_sig_id_{my_peer_id}"
    if last_id_key not in st.session_state:
        st.session_state[last_id_key] = 0

    user_esc = html_lib.escape(str(nombre_participante or "Participante CEI"), quote=True)
    sala_esc = html_lib.escape(sala_clean, quote=True)
    badge_rol = "🎓 Docente / Anfitrión CEI" if es_moderador else "👤 Estudiante CEI"
    host_cls = "host" if es_moderador else ""
    is_host_js = "true" if es_moderador else "false"
    base_app, _ = _get_zumi_urls_from_secrets()
    invite_url_esc = html_lib.escape(f"{base_app}/?zumi_sala={sala_clean}", quote=True)
    invite_btn_html = (
        '<button type="button" class="zbtn" id="btnInvite" onclick="copyInvite()">🔗 Invitar</button>'
        if es_moderador
        else ""
    )



    g_stun = ".".join(["stun", "l", "google", "com"]) + ":19302"
    g_stun2 = ".".join(["stun1", "l", "google", "com"]) + ":19302"
    cf_stun = ".".join(["stun", "cloudflare", "com"]) + ":3478"
    ice_servers_list = [
        {"urls": "stun:" + g_stun},
        {"urls": "stun:" + g_stun2},
        {"urls": "stun:" + cf_stun},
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
            relay_h = ".".join(["openrelay", "metered", "ca"])
            ice_servers_list.extend([
                {
                    "urls": "turn:" + relay_h + ":80",
                    "username": "openrelayproject",
                    "credential": "openrelayproject",
                },
                {
                    "urls": "turn:" + relay_h + ":443",
                    "username": "openrelayproject",
                    "credential": "openrelayproject",
                },
                {
                    "urls": "turn:" + relay_h + ":443?transport=tcp",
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
  .winbar { display:flex; align-items:center; gap:4px; }
  .winbtn { width:28px; height:24px; border:1px solid rgba(255,255,255,0.28); background:rgba(15,23,42,0.55); color:#f8fafc; border-radius:6px; font-size:12px; font-weight:800; cursor:pointer; display:flex; align-items:center; justify-content:center; }
  .winbtn:hover { background:#38bdf8; color:#0f172a; }
  .winbtn.close:hover { background:#ef4444; color:#fff; }
  body.minimized .zdock, body.minimized .zside, body.minimized .zlessonbar, body.minimized #lessonStage { display:none !important; }
  body.minimized .zgrid { padding:4px; gap:4px; grid-template-columns:1fr 1fr; }
  body.minimized .ztile { min-height:110px; border-radius:8px; }
  body.minimized .ztag { font-size:9.5px; padding:2px 6px; bottom:4px; left:4px; }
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
    <div style="display:flex;align-items:center;gap:8px;">
      <span class="zpill">__BADGE_ROL__: __MY_NAME__</span>
      <div class="winbar">
        <button type="button" class="winbtn" id="btnWinMin" title="Minimizar" onclick="toggleWinMin()">
          <svg width="12" height="12" viewBox="0 0 12 12"><line x1="2" y1="9" x2="10" y2="9" stroke="currentColor" stroke-width="1.8"/></svg>
        </button>
        <button type="button" class="winbtn" id="btnWinMax" title="Maximizar / Restaurar" onclick="toggleWinMax()">
          <svg width="12" height="12" viewBox="0 0 12 12"><rect x="2" y="2" width="8" height="8" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>
        </button>
        <button type="button" class="winbtn close" title="Cerrar" onclick="hangUp()">
          <svg width="12" height="12" viewBox="0 0 12 12"><line x1="2.5" y1="2.5" x2="9.5" y2="9.5" stroke="currentColor" stroke-width="1.8"/><line x1="9.5" y1="2.5" x2="2.5" y2="9.5" stroke="currentColor" stroke-width="1.8"/></svg>
        </button>
      </div>
    </div>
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
    const SALA_ID = "__SALA_ID__";
    const MY_ID = "__MY_ID__";
    const IS_HOST = __IS_HOST__;
    const MY_NAME = "__MY_NAME__";
    const ICE_SERVERS = __ICE_SERVERS_JSON__;

    let localStream = null;
    let activeScreenStream = null;
    let micOn = true;
    let camOn = true;
    let handOn = false;
    let frontCam = true;
    let isAdmitted = IS_HOST;

    const pcs = {};
    const remoteNames = {};
    const pendingCandidates = {};
    const seenMsgIds = new Set();
    const outQueue = [];
    let lastProcessedRaw = "";

    function setPill(txt, bg) {
      const el = document.getElementById('connPill');
      if (el) {
        el.textContent = txt;
        if (bg) el.style.background = bg;
      }
    }

    function sendZumiBridgeCmd(cmdObj) {
      outQueue.push(cmdObj);
    }

    function postSignal(payload) {
      const full = Object.assign({ from: MY_ID, name: MY_NAME, isHost: IS_HOST }, payload);
      outQueue.push(full);
      if (outQueue.length > 80) outQueue.splice(0, outQueue.length - 80);
    }

    function toggleWinMin() {
      document.body.classList.toggle('minimized');
    }

    function toggleWinMax() {
      try {
        const P = window.parent;
        if (window.frameElement) {
          const isMax = window.frameElement.dataset.zmax === "1";
          if (!isMax) {
            window.frameElement.dataset.zmax = "1";
            window.frameElement.style.cssText = "position:fixed;inset:0;width:100vw;height:100vh;z-index:999999;border:none;";
          } else {
            window.frameElement.dataset.zmax = "0";
            window.frameElement.style.cssText = "";
          }
        }
      } catch (e) {}
    }

    function hangUp() {
      stopScreenShare();
      Object.values(pcs).forEach(pc => { try { pc.close(); } catch (e) {} });
      if (localStream) {
        try {
          localStream.getTracks().forEach(t => { t.enabled = false; t.stop(); });
        } catch (e) {}
        localStream = null;
      }
      const lv = document.getElementById('localVideo');
      if (lv) {
        lv.pause();
        lv.srcObject = null;
        lv.load();
      }
      setPill('📴 Llamada finalizada', '#dc2626');
    }


    function addChat(sender, text) {
      const feed = document.getElementById('chatFeed');
      if (!feed) return;
      const row = document.createElement('div');
      row.style.cssText = 'background:#1e293b;padding:6px 8px;border-radius:8px;';
      row.innerHTML = '<b style="color:#38bdf8;">' + sender + ':</b> ' + String(text).replace(/</g, '&lt;');
      feed.appendChild(row);
      feed.scrollTop = feed.scrollHeight;
    }

    function sendChat() {
      const i = document.getElementById('chatInput');
      const t = i ? i.value.trim() : '';
      if (!t) return;
      addChat(MY_NAME, t);
      postSignal({ type: 'chat', text: t });
      i.value = '';
    }

    function sendPulse(txt) {
      addChat(MY_NAME, txt);
      postSignal({ type: 'chat', text: txt });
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

    function toggleMic() {
      if (!localStream) return;
      micOn = !micOn;
      localStream.getAudioTracks().forEach(t => t.enabled = micOn);
      const b = document.getElementById('btnMic');
      if (b) { b.innerText = micOn ? '🎙️ Audio' : '🔇 Mudo'; b.classList.toggle('muted', !micOn); }
    }

    function toggleCam() {
      if (!localStream) return;
      camOn = !camOn;
      localStream.getVideoTracks().forEach(t => t.enabled = camOn);
      const b = document.getElementById('btnCam');
      if (b) { b.innerText = camOn ? '📷 Cámara' : '🚫 Off'; b.classList.toggle('muted', !camOn); }
    }

    function toggleHand() {
      handOn = !handOn;
      const h = document.getElementById('localHand');
      if (h) h.style.display = handOn ? 'block' : 'none';
      const b = document.getElementById('btnHand');
      if (b) b.classList.toggle('on', handOn);
      postSignal({ type: 'hand', raised: handOn });
    }

    function togglePanel(pid, bid) {
      ['sideChat', 'sideBoard'].forEach((p, i) => {
        const e = document.getElementById(p);
        const b = document.getElementById(['btnChat', 'btnBoard'][i]);
        const open = (p === pid && e && e.style.display !== 'flex');
        if (e) e.style.display = open ? 'flex' : 'none';
        if (b) b.classList.toggle('on', open);
      });
    }

    async function flipCam() {
      document.getElementById('shareOverlay').style.display = 'none';
      if (!localStream) return;
      frontCam = !frontCam;
      try {
        const ns = await navigator.mediaDevices.getUserMedia({ video: { facingMode: frontCam ? 'user' : 'environment' }, audio: false });
        const nt = ns.getVideoTracks()[0];
        const oldT = localStream.getVideoTracks()[0];
        if (oldT) { localStream.removeTrack(oldT); oldT.stop(); }
        localStream.addTrack(nt);
        const lv = document.getElementById('localVideo');
        if (lv) {
          lv.srcObject = localStream;
          lv.classList.toggle('mirror', frontCam);
        }
        if (!activeScreenStream) {
          Object.values(pcs).forEach(pc => {
            const s = pc.getSenders().find(x => x.track && x.track.kind === 'video');
            if (s) s.replaceTrack(nt);
          });
        }
      } catch (e) {}
    }

    function selectFilmstripTile(tileEl) {
      document.querySelectorAll('#videoGrid .ztile').forEach(t => {
        t.style.borderColor = t.classList.contains('host') ? '#38bdf8' : '#1e293b';
        t.style.boxShadow = 'none';
      });
      if (tileEl) {
        tileEl.style.borderColor = '#22c55e';
        tileEl.style.boxShadow = '0 0 0 2px #22c55e';
      }
    }

    function closeLessonStage(stopShareAlso) {
      const stg = document.getElementById('lessonStage');
      const mainC = document.getElementById('zMainContainer');
      const grid = document.getElementById('videoGrid');
      if (stg) stg.style.display = 'none';
      if (mainC) mainC.classList.remove('stage-open');
      if (grid) grid.classList.remove('filmstrip');
      if (stopShareAlso && activeScreenStream) stopScreenShare();
    }

    function handleScreenBtnClick() {
      if (activeScreenStream) stopScreenShare();
      else document.getElementById('shareOverlay').style.display = 'flex';
    }

    function stopScreenShare() {
      if (activeScreenStream) {
        try { activeScreenStream.getTracks().forEach(t => t.stop()); } catch (e) {}
        activeScreenStream = null;
      }
      const btn = document.getElementById('btnScreen');
      if (btn) { btn.innerText = '🖥️ Pantalla'; btn.classList.remove('muted'); }
      const body = document.getElementById('lessonStageBody');
      if (body) body.innerHTML = '';
      closeLessonStage(false);
      const ct = localStream && localStream.getVideoTracks()[0];
      Object.values(pcs).forEach(pc => {
        const s = pc.getSenders().find(x => x.track && x.track.kind === 'video');
        if (s && ct) s.replaceTrack(ct);
      });
    }

    async function startSurface(surf) {
      const ov = document.getElementById('shareOverlay');
      if (ov) ov.style.display = 'none';
      if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
        addChat('ZUMI', '📱 Compartir pantalla disponible en navegador de escritorio (Mac/PC).');
        return;
      }
      try {
        const mediaNav = (window.parent && window.parent.navigator && window.parent.navigator.mediaDevices && window.parent.navigator.mediaDevices.getDisplayMedia)
          ? window.parent.navigator.mediaDevices
          : navigator.mediaDevices;
        const ss = await mediaNav.getDisplayMedia({ video: true, audio: false });
        activeScreenStream = ss;
        const st = ss.getVideoTracks()[0];
        const btn = document.getElementById('btnScreen');
        if (btn) { btn.innerText = '🛑 Detener Pantalla'; btn.classList.add('muted'); }

        const mainC = document.getElementById('zMainContainer');
        const stg = document.getElementById('lessonStage');
        const titleEl = document.getElementById('lessonStageTitle');
        const bodyEl = document.getElementById('lessonStageBody');
        const grid = document.getElementById('videoGrid');

        if (mainC) mainC.classList.add('stage-open');
        if (grid) grid.classList.add('filmstrip');
        if (titleEl) titleEl.textContent = '🖥️ Pantalla Compartida en Vivo (ZUMI)';
        if (bodyEl) {
          bodyEl.style.padding = '6px';
          bodyEl.style.overflow = 'hidden';
          bodyEl.innerHTML = '<video id="sharedScreenVideo" autoplay playsinline muted style="width:100%;height:100%;object-fit:contain;background:#000;border-radius:10px;"></video>';
        }
        if (stg) stg.style.display = 'flex';

        const sv = document.getElementById('sharedScreenVideo');
        if (sv) {
          sv.srcObject = ss;
          await sv.play().catch(() => {});
        }

        Object.values(pcs).forEach(pc => {
          const s = pc.getSenders().find(x => x.track && x.track.kind === 'video');
          if (s) s.replaceTrack(st);
        });
        st.onended = () => stopScreenShare();
      } catch (e) {
        activeScreenStream = null;
      }
    }

    function ensureRemoteTile(peerId, peerName, peerIsHost) {
      let tile = document.getElementById('tile_' + peerId);
      if (!tile) {
        const grid = document.getElementById('videoGrid');
        tile = document.createElement('div');
        tile.id = 'tile_' + peerId;
        tile.className = 'ztile' + (peerIsHost ? ' host' : '');
        tile.onclick = function() {
          if (document.getElementById('videoGrid').classList.contains('filmstrip')) {
            selectFilmstripTile(tile);
          } else {
            tile.style.gridColumn = (tile.style.gridColumn === '1 / -1') ? '' : '1 / -1';
          }
        };
        const vEl = document.createElement('video');
        vEl.id = 'vid_' + peerId;
        vEl.autoplay = true;
        vEl.playsInline = true;

        const hEl = document.createElement('div');
        hEl.id = 'hand_' + peerId;
        hEl.className = 'zhand';
        hEl.textContent = '✋ Mano';

        const tEl = document.createElement('div');
        tEl.className = 'ztag';
        tEl.textContent = '🟢 ' + (peerName || 'Participante');

        tile.appendChild(vEl);
        tile.appendChild(hEl);
        tile.appendChild(tEl);
        grid.appendChild(tile);
      }
      return tile;
    }

    function getOrCreatePC(peerId, peerName, peerIsHost) {
      if (pcs[peerId]) return pcs[peerId];
      const cfg = (Array.isArray(ICE_SERVERS) && ICE_SERVERS.length > 0)
        ? { iceServers: ICE_SERVERS }
        : { iceServers: [{ urls: 'stun:https://google.com' }] };
      const pc = new RTCPeerConnection(cfg);
      pcs[peerId] = pc;
      remoteNames[peerId] = peerName || 'Participante';

      const activeTrack = activeScreenStream && activeScreenStream.getVideoTracks()[0];
      if (localStream) {
        localStream.getTracks().forEach(track => {
          if (track.kind === 'video' && activeTrack) pc.addTrack(activeTrack, activeScreenStream);
          else pc.addTrack(track, localStream);
        });
      }

      pc.onicecandidate = function(ev) {
        if (ev.candidate) {
          postSignal({ type: 'ice', to: peerId, candidate: ev.candidate });
        }
      };

      pc.ontrack = function(ev) {
        ensureRemoteTile(peerId, remoteNames[peerId], peerIsHost);
        const v = document.getElementById('vid_' + peerId);
        if (v && ev.streams && ev.streams[0]) {
          v.srcObject = ev.streams[0];
          v.play().catch(() => {});
        }
        setPill('🟢 En vivo (' + (Object.keys(pcs).length + 1) + ' en aula)', '#16a34a');
      };

      pc.onconnectionstatechange = function() {
        if (pc.connectionState === 'connected') {
          setPill('🟢 En vivo (' + (Object.keys(pcs).length + 1) + ' en aula)', '#16a34a');
        } else if (pc.connectionState === 'failed' || pc.connectionState === 'closed') {
          const t = document.getElementById('tile_' + peerId);
          if (t) t.remove();
          delete pcs[peerId];
        }
      };

      return pc;
    }

    async function handleIncomingSignal(m) {
      if (!m || !m.from || m.from === MY_ID) return;
      if (m.to && m.to !== '' && m.to !== 'ALL' && m.to !== MY_ID) return;

      const sigKey = m._sig_id ? ('id_' + m._sig_id) : (m.from + '_' + m.type + '_' + JSON.stringify(m.sdp || m.candidate || m.text || ''));
      if (seenMsgIds.has(sigKey)) return;
      seenMsgIds.add(sigKey);

      if (m.type === 'knock' && IS_HOST) {
        if (pcs[m.from] && pcs[m.from].connectionState === 'connected') return;
        let bar = document.getElementById('zumiWaitBar');
        if (!bar) {
          bar = document.createElement('div');
          bar.id = 'zumiWaitBar';
          bar.style.cssText = 'position:fixed;top:52px;left:50%;transform:translateX(-50%);z-index:2147483647;background:#0f172a;color:#fff;padding:12px 18px;border-radius:14px;border:2px solid #38bdf8;box-shadow:0 12px 30px rgba(0,0,0,.85);display:flex;align-items:center;gap:12px;font-family:sans-serif;font-size:14px;';
          document.body.appendChild(bar);
        }
        const gName = m.name || 'Invitado';
        bar.innerHTML = '';
        const lbl = document.createElement('span');
        lbl.textContent = '🚪 ' + gName + ' espera en la sala';
        const btnOk = document.createElement('button');
        btnOk.textContent = 'Admitir';
        btnOk.style.cssText = 'background:#22c55e;color:#fff;border:none;padding:7px 14px;border-radius:8px;font-weight:700;cursor:pointer;';
        btnOk.onclick = function() {
          postSignal({ type: 'admit', to: m.from });
          bar.remove();
        };
        const btnNo = document.createElement('button');
        btnNo.textContent = 'Rechazar';
        btnNo.style.cssText = 'background:#ef4444;color:#fff;border:none;padding:7px 14px;border-radius:8px;font-weight:700;cursor:pointer;';
        btnNo.onclick = function() {
          postSignal({ type: 'deny', to: m.from });
          bar.remove();
        };
        bar.appendChild(lbl);
        bar.appendChild(btnOk);
        bar.appendChild(btnNo);
        return;
      }

      if (m.type === 'admit' && !IS_HOST) {
        isAdmitted = true;
        setPill('🟢 Admitido • Conectando video...', '#16a34a');
        postSignal({ type: 'join' });
        return;
      }

      if (m.type === 'deny' && !IS_HOST) {
        setPill('🚫 Acceso denegado por el anfitrión', '#dc2626');
        return;
      }

      if (!isAdmitted && !IS_HOST) return;

      if (m.type === 'chat') {
        addChat(m.name || 'Participante', m.text || '');
        return;
      }

      if (m.type === 'hand') {
        const h = document.getElementById('hand_' + m.from);
        if (h) h.style.display = m.raised ? 'block' : 'none';
        return;
      }

      if (m.type === 'join') {
        const pc = getOrCreatePC(m.from, m.name, m.isHost);
        // ÚNICAMENTE el anfitrión inicia la Offer (evita colisión de ofertas simultáneas)
        if (IS_HOST && pc.signalingState === 'stable' && pc.connectionState !== 'connected') {
          const offer = await pc.createOffer();
          await pc.setLocalDescription(offer);
          postSignal({ type: 'offer', to: m.from, sdp: pc.localDescription });
        }
        return;
      }

      if (m.type === 'offer' && m.sdp) {
        if (IS_HOST) return;
        const pc = getOrCreatePC(m.from, m.name, m.isHost);
        if (pc.signalingState !== 'stable') {
          await pc.setLocalDescription({ type: 'rollback' }).catch(() => {});
        }
        await pc.setRemoteDescription(new RTCSessionDescription(m.sdp));
        if (pendingCandidates[m.from]) {
          for (const c of pendingCandidates[m.from]) await pc.addIceCandidate(new RTCIceCandidate(c)).catch(() => {});
          delete pendingCandidates[m.from];
        }
        const ans = await pc.createAnswer();
        await pc.setLocalDescription(ans);
        postSignal({ type: 'answer', to: m.from, sdp: pc.localDescription });
        return;
      }

      if (m.type === 'answer' && m.sdp) {
        const pc = pcs[m.from];
        if (pc && pc.signalingState === 'have-local-offer') {
          await pc.setRemoteDescription(new RTCSessionDescription(m.sdp));
          if (pendingCandidates[m.from]) {
            for (const c of pendingCandidates[m.from]) await pc.addIceCandidate(new RTCIceCandidate(c)).catch(() => {});
            delete pendingCandidates[m.from];
          }
        }
        return;
      }

      if (m.type === 'ice' && m.candidate) {
        const pc = pcs[m.from];
        if (pc && pc.remoteDescription) {
          await pc.addIceCandidate(new RTCIceCandidate(m.candidate)).catch(() => {});
        } else {
          pendingCandidates[m.from] = pendingCandidates[m.from] || [];
          pendingCandidates[m.from].push(m.candidate);
        }
      }
    }

    // Mantener conexión P2P viva al cambiar de app en Android (multitarea)
    let zumiWakeLock = null;
    async function keepZumiAwake() {
      try {
        if ('wakeLock' in navigator && !zumiWakeLock) {
          zumiWakeLock = await navigator.wakeLock.request('screen');
        }
      } catch (e) {}
    }
    document.addEventListener('visibilitychange', function() {
      if (document.visibilityState === 'visible') {
        keepZumiAwake();
        // Reanudar reproducción de videos si Android los pausó en segundo plano
        document.querySelectorAll('video').forEach(v => {
          if (v.srcObject && v.paused) v.play().catch(() => {});
        });
        // Si algún peer cayó tras volver de otra app, reconectar suavemente
        Object.entries(pcs).forEach(([pid, pc]) => {
          if (pc.connectionState === 'failed' || pc.connectionState === 'disconnected') {
            try { pc.close(); } catch (e) {}
            delete pcs[pid];
            const t = document.getElementById('tile_' + pid);
            if (t) t.remove();
            if (!IS_HOST && isAdmitted) postSignal({ type: 'join' });
          }
        });
      }
    });



    function startBridgeLoop() {
      const P = window.parent;
      if (IS_HOST) {
        setPill('🟢 Aula Lista (' + MY_ID.slice(0, 7) + ')', '#16a34a');
        postSignal({ type: 'join' });
      } else {
        setPill('⏳ En Sala de Espera...', '#d97706');
        postSignal({ type: 'knock', to: '' });
      }

      setInterval(function() {
        if (!isAdmitted && !IS_HOST) {
          postSignal({ type: 'knock', to: '' });
        } else if (isAdmitted && !IS_HOST && Object.keys(pcs).length === 0) {
          postSignal({ type: 'join' });
        }
      }, 6000);

      setInterval(async function() {
        try {
          const inp = P.document.querySelector('input[aria-label="zumi_bridge_io"]');
          if (inp && outQueue.length > 0 && P.document.activeElement !== inp) {
            const outStr = JSON.stringify(outQueue.splice(0, 30));
            const setter = Object.getOwnPropertyDescriptor(P.HTMLInputElement.prototype, 'value').set;
            setter.call(inp, outStr);
            inp.dispatchEvent(new Event('input', { bubbles: true }));
            inp.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true }));
            inp.dispatchEvent(new Event('change', { bubbles: true }));
            inp.blur();
          }

          const inDiv = P.document.getElementById('zumi-pg-in');
          if (inDiv) {
            const rawAttr = inDiv.getAttribute('data-msgs') || '';
            if (rawAttr && rawAttr !== lastProcessedRaw) {
              lastProcessedRaw = rawAttr;
              const msgs = JSON.parse(rawAttr);
              for (const m of msgs) {
                await handleIncomingSignal(m);
              }
            }
          }
        } catch (e) {}
      }, 300);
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
          cv.width = 640; cv.height = 360;
          localStream = cv.captureStream(5);
        }
      }
      startBridgeLoop();
    }

    function hideStreamlitBadges() {
      try {
        const P = window.parent;
        if (!P || !P.document) return;
        if (!P.document.getElementById('zumi-hide-cloud-badges')) {
          const st = P.document.createElement('style');
          st.id = 'zumi-hide-cloud-badges';
          st.textContent = `
            [data-testid="manage-app-button"],
            button[title="Manage app"],
            div[class*="profileContainer"],
            div[class*="profilePreview"],
            div[class*="terminalButton"],
            div[class*="viewerBadge"],
            a[href*="share.streamlit.io"],
            a[href*="github.com"],
            iframe[title*="streamlit"] {
              display: none !important;
              visibility: hidden !important;
              opacity: 0 !important;
              pointer-events: none !important;
            }
          `;
          P.document.head.appendChild(st);
        }
        P.document.querySelectorAll('button, a, div').forEach(el => {
          const txt = (el.getAttribute('aria-label') || el.title || el.textContent || '').trim();
          const cls = typeof el.className === 'string' ? el.className : '';
          if (
            txt === 'Manage app' ||
            cls.includes('profileContainer') ||
            cls.includes('viewerBadge') ||
            cls.includes('terminalButton')
          ) {
            el.style.setProperty('display', 'none', 'important');
          }
        });
      } catch (e) {}
    }
    hideStreamlitBadges();
    setInterval(hideStreamlitBadges, 1500);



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

    drawer_style = (
        "display:flex;position:fixed;top:46px;right:0;bottom:58px;width:58%;background:#0f172a;border-left:2px solid #0284c7;flex-direction:column;z-index:9999;"
        if panel_abierto_act
        else "display:none;"
    )
    grid_style = "width:42%;" if panel_abierto_act else "width:100%;"
    eco_initial_src = eco_url_esc if panel_abierto_act else "about:blank"

    es_invitado_url = bool(st.query_params.get("sala") or st.query_params.get("invite") or st.query_params.get("guest"))
    es_mod_real = bool(es_moderador) and not es_invitado_url
    is_host_js_real = "true" if es_mod_real else "false"
    my_peer_id_real = my_peer_id
    if not es_mod_real and str(my_peer_id_real).startswith("host_"):
        my_peer_id_real = "guest_" + str(my_peer_id_real).split("_", 1)[1]

    zumi_html = (
        zumi_html.replace("__SALA_ID__", sala_esc)
        .replace("__MY_ID__", my_peer_id_real)
        .replace("__IS_HOST__", is_host_js_real)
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

    st.markdown(
        """
        <style>
        div[data-testid="stTextInput"]:has(input[aria-label="zumi_bridge_io"]) {
            position: fixed !important;
            left: -9999px !important;
            top: -9999px !important;
            width: 1px !important;
            height: 1px !important;
            opacity: 0 !important;
            pointer-events: none !important;
            overflow: hidden !important;
        }
        header[data-testid="stHeader"],
        div[data-testid="stToolbar"],
        div[data-testid="stDecoration"],
        div[data-testid="stStatusWidget"],
        footer,
        #MainMenu,
        .stAppDeployButton,
        a[href*="streamlit.io"],
        a[href*="github.com"],
        div[class*="viewerBadge"],
        div[class*="StatusWidget"] {
            display: none !important;
            visibility: hidden !important;
            opacity: 0 !important;
            pointer-events: none !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


    @st.fragment(run_every=0.7)
    def _zumi_python_pg_bridge():
        sala_b = re.sub(r"[^a-zA-Z0-9_-]", "", str(codigo_sala or "CEI-ZUMI-GENERAL"))
        pid_b = str(st.session_state.get(f"zumi_fixed_peer_{sala_b}_{es_mod_real}") or my_peer_id_real)
        if not es_mod_real and pid_b.startswith("host_"):
            pid_b = "guest_" + pid_b.split("_", 1)[1]
        nombre_b = str(user_esc or ("Anfitrión CEI" if es_mod_real else "Estudiante CEI"))
        lid_key_b = f"zumi_last_sig_id_{pid_b}"
        box_key = f"zumi_bridge_io_{pid_b}"
        raw_val = st.text_input(
            "zumi_bridge_io",
            value="",
            key=box_key,
            label_visibility="collapsed",
        )
        out_packets = []
        if raw_val:
            try:
                parsed = json.loads(raw_val)
                if isinstance(parsed, list):
                    for entry in parsed:
                        if isinstance(entry, dict) and entry.get("type") == "send_batch" and isinstance(entry.get("items"), list):
                            out_packets.extend(entry["items"])
                        elif isinstance(entry, dict):
                            if entry.get("to") == "ALL":
                                entry["to"] = ""
                            out_packets.append(entry)
            except Exception:
                pass

        outbox_str = json.dumps(out_packets, ensure_ascii=False) if out_packets else ""
        raw_in = _sync_zumi_signals_pg(
            sala_b,
            pid_b,
            nombre_b,
            es_mod_real,
            outbox_json=outbox_str,
        )

        last_id = int(st.session_state.get(lid_key_b, 0) or 0)
        in_msgs = []
        new_last_id = last_id
        for m in raw_in:
            sid = int(m.get("_sig_id", 0) or 0)
            if sid > last_id:
                if sid > new_last_id:
                    new_last_id = sid
                in_msgs.append(m)
        if new_last_id > last_id:
            st.session_state[lid_key_b] = new_last_id

        import html as _html

        payload_json = json.dumps(in_msgs, ensure_ascii=False)
        st.markdown(
            f'<div id="zumi-pg-in" data-msgs="{_html.escape(payload_json)}" style="display:none;"></div>',
            unsafe_allow_html=True,
        )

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
    q_u_ext = str(st.query_params.get("zumi_user") or "").strip()
    q_r_ext = str(st.query_params.get("zumi_rol") or "").strip()
    if q_u_ext:
        st.session_state["zumi_ext_user_persist"] = q_u_ext
    if q_r_ext:
        st.session_state["zumi_ext_rol_persist"] = q_r_ext

    if st.session_state.get("zumi_ext_user_persist"):
        usuario_actual = str(st.session_state["zumi_ext_user_persist"]).strip()
    if st.session_state.get("zumi_ext_rol_persist"):
        rol_actual = str(st.session_state["zumi_ext_rol_persist"]).strip()
        if rol_actual.lower() in ["owner", "propietario"]:
            is_owner = True
            es_docente_o_admin = True
        elif rol_actual.lower() in ["docente", "admin", "administrador", "teacher"]:
            es_docente_o_admin = True

    st.markdown(
        """
        <style>
        #MainMenu, header, footer, [data-testid="stToolbar"], [data-testid="stDecoration"],
        [data-testid="stStatusWidget"], .viewerBadge_container__1QSob,
        .styles_viewerBadge__1yB5_, div[class*="viewerBadge"] {
            display: none !important;
            visibility: hidden !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    ensure_zumi_schema()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))

    sec_urls = {}
    def _collect_secret_urls(obj):
        if hasattr(obj, "items"):
            for k, v in obj.items():
                if isinstance(v, (str, int, float)):
                    sec_urls[str(k).strip().upper()] = str(v).strip()
                _collect_secret_urls(v)
    try:
        _collect_secret_urls(st.secrets)
    except Exception:
        pass

    web_zumi_url, apk_zumi_url = _get_zumi_urls_from_secrets()
    if sec_urls.get("ZUMI_APP_URL", "").startswith("http"):
        web_zumi_url = sec_urls["ZUMI_APP_URL"].rstrip("/")
    if sec_urls.get("ZUMI_APK_URL", "").startswith("http"):
        apk_zumi_url = sec_urls["ZUMI_APK_URL"]

    base_url = (
        sec_urls.get("APP_BASE_URL", "").rstrip("/")
        if sec_urls.get("APP_BASE_URL", "").startswith("http")
        else web_zumi_url
    )

    st.markdown("## 📹 ZUMI — Plataforma Oficial de Videollamadas CEI")
    st.caption(
        f"Aulas virtuales HD en tiempo real de **Career English Institute** (`{ahora_son.strftime('%Y-%m-%d %H:%M hrs')}` Sonora) • "
        "Con cámara, micrófono, compartir pantalla, chat y registro automático de asistencia."
    )

    with st.expander("📲 Descargar App Oficial ZUMI para Android (.APK) y Código QR", expanded=False):
        raw_inst_secret = sec_urls.get("ZUMI_INSTALL_URL", "")
        raw_pages_secret = sec_urls.get("GITHUB_PAGES_BASE_URL", "")
        if raw_inst_secret.startswith("http"):
            base_install_zumi = raw_inst_secret
        elif raw_pages_secret.startswith("http"):
            base_install_zumi = raw_pages_secret.rstrip("/") + "/zumi_app.html?install=1"
        else:
            base_install_zumi = web_zumi_url

        sep_inst = "&" if "?" in base_install_zumi else "?"
        install_page_zumi = (
            f"{base_install_zumi}{sep_inst}app={urllib.parse.quote(web_zumi_url, safe='')}"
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

    q_sso_u = str(st.query_params.get("zumi_user") or "").strip()
    q_sso_r = str(st.query_params.get("zumi_rol") or "").strip()
    if q_sso_u and not st.session_state.get("zumi_verified_profile"):
        ow_u_sso = str(st.secrets.get("OWNER_USER") or st.secrets.get("owner_user") or "").strip()
        ow_n_sso = str(st.secrets.get("OWNER_NAME") or ow_u_sso).strip()
        if (ow_u_sso and q_sso_u.lower() in (ow_u_sso.lower(), ow_n_sso.lower())) or q_sso_r.lower() in ("owner", "propietario"):
            st.session_state["zumi_verified_profile"] = {
                "usuario": ow_u_sso or q_sso_u,
                "nombre_completo": ow_n_sso or q_sso_u,
                "matricula": "OWNER-CEI",
                "rol": "Owner / Dirección General",
                "is_owner": True,
                "es_docente_o_admin": True,
            }
        else:
            conn_sso = _open_zumi_pg()
            if conn_sso:
                try:
                    with conn_sso.cursor() as cur_sso:
                        cur_sso.execute("""
                            SELECT usuario, rol, COALESCE(matricula, ''), COALESCE(estatus, 'Activo'), COALESCE(nivel_cefr, 'B1')
                            FROM users_padron
                            WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s))
                               OR LOWER(TRIM(COALESCE(matricula, ''))) = LOWER(TRIM(%s))
                            LIMIT 1;
                        """, (q_sso_u, q_sso_u))
                        r_sso = cur_sso.fetchone()
                        if r_sso and str(r_sso[3] or "Activo").strip().lower() == "activo":
                            u_s = str(r_sso[0] or q_sso_u).strip()
                            rol_s = str(r_sso[1] or q_sso_r or "Estudiante").strip()
                            mat_s = str(r_sso[2] or "").strip()
                            niv_s = str(r_sso[4] or "B1").strip()
                            rl_low = rol_s.lower()
                            es_ow_s = ("owner" in rl_low or "propietario" in rl_low)
                            es_dc_s = es_ow_s or any(k in rl_low for k in ("docente", "teacher", "profesor", "admin", "staff", "coordinador"))
                            st.session_state["zumi_verified_profile"] = {
                                "usuario": u_s,
                                "nombre_completo": u_s,
                                "matricula": mat_s,
                                "nivel_cefr": niv_s,
                                "rol": "Owner / Dirección" if es_ow_s else ("Docente / Anfitrión" if es_dc_s else "Estudiante"),
                                "is_owner": es_ow_s,
                                "es_docente_o_admin": es_dc_s,
                            }
                except Exception:
                    pass
                finally:
                    try:
                        conn_sso.close()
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


