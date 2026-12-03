# ==============================================================================
# zumi_videollamadas_cei.py — ZUMI: PLATAFORMA OFICIAL DE VIDEOLLAMADAS CEI
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# WebRTC HD Multi-Usuario • Compartir Pantalla • Asistencia Automática • Salas CEFR
# ==============================================================================
import hashlib
import html as html_lib
import re
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

try:
    import psycopg
except Exception:
    psycopg = None


def _open_zumi_pg():
    """Reutiliza la conexión PostgreSQL institucional de CEI."""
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
            c_str = (
                db_url
                if "sslmode=" in db_url
                else (f"{db_url}&sslmode=require" if "?" in db_url else f"{db_url}?sslmode=require")
            )
            return psycopg.connect(c_str, connect_timeout=8)
        except Exception:
            try:
                return psycopg.connect(db_url, connect_timeout=8)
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


def _render_sala_webrtc_zumi(
    codigo_sala: str,
    nombre_participante: str,
    es_moderador: bool = False,
    altura_px: int = 620,
):
    """Inyecta el motor de videollamadas HD WebRTC de ZUMI con cámara, audio, chat y compartir pantalla."""
    sala_clean = re.sub(r"[^a-zA-Z0-9_-]", "", str(codigo_sala or "CEI-ZUMI-GENERAL"))
    user_esc = html_lib.escape(str(nombre_participante or "Participante CEI"), quote=True)
    sala_esc = html_lib.escape(sala_clean, quote=True)
    badge_rol = "🎓 Docente / Anfitrión CEI" if es_moderador else "👤 Estudiante CEI"

    zumi_html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f172a; color: #f8fafc; }}
  .zumi-bar {{
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;
    background: linear-gradient(90deg, #1a2a44 0%, #1d4ed8 100%);
    padding: 10px 16px; border-bottom: 2px solid #38bdf8;
  }}
  .zumi-brand {{ font-weight: 800; font-size: 15px; letter-spacing: 0.4px; display: flex; align-items: center; gap: 8px; }}
  .zumi-pill {{ background: rgba(255,255,255,0.16); padding: 3px 10px; border-radius: 999px; font-size: 11px; font-weight: 700; }}
  #zumi-container {{ width: 100%; height: {altura_px - 48}px; background: #0b1120; }}
</style>
</head>
<body>
  <div class="zumi-bar">
    <div class="zumi-brand">
      <span>📹 ZUMI — AULA VIRTUAL EN VIVO CEI</span>
      <span class="zumi-pill">Sala: {sala_esc}</span>
    </div>
    <div style="display:flex; gap:8px; align-items:center;">
      <span class="zumi-pill">{badge_rol}: {user_esc}</span>
      <span class="zumi-pill" style="background:#16a34a;">🔒 Cifrado HD</span>
    </div>
  </div>
  <div id="zumi-container"></div>
  <script src="https://jit.si"></script>
  <script>
    const domain = 'meet.jit.si';
    const options = {{
      roomName: '{sala_esc}',
      width: '100%',
      height: '100%',
      parentNode: document.querySelector('#zumi-container'),
      lang: 'es',
      userInfo: {{
        displayName: '{user_esc}'
      }},
      configOverwrite: {{
        startWithAudioMuted: {str(not es_moderador).lower()},
        startWithVideoMuted: false,
        prejoinPageEnabled: false,
        disableDeepLinking: true,
        enableWelcomePage: false
      }},
      interfaceConfigOverwrite: {{
        SHOW_JITSI_WATERMARK: false,
        SHOW_WATERMARK_FOR_GUESTS: false,
        APP_NAME: 'ZUMI — Career English Institute',
        DEFAULT_REMOTE_DISPLAY_NAME: 'Estudiante CEI',
        TOOLBAR_BUTTONS: [
          'microphone', 'camera', 'desktop', 'chat', 'raisehand',
          'participants-pane', 'tileview', 'fullscreen', 'settings', 'hangup'
        ]
      }}
    }};
    const api = new JitsiMeetExternalAPI(domain, options);
  </script>
</body>
</html>"""
    components.html(zumi_html, height=altura_px, scrolling=False)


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
    ensure_zumi_schema()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    base_url = "https://streamlit.app"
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
        with st.container(border=True):
            st.success(
                f"🟢 **Conectado al Aula Virtual ZUMI:** `{sala_en_curso}` • "
                f"Asistencia registrada automáticamente para **{usuario_actual}**."
            )
            st.code(link_invitacion, language="text")
            st.caption("📲 Copia y envía este enlace por WhatsApp a tus estudiantes para que entren directo a esta clase.")

        _render_sala_webrtc_zumi(
            codigo_sala=sala_en_curso,
            nombre_participante=usuario_actual,
            es_moderador=puede_crear_sala,
            altura_px=640,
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
                            st.dataframe(pd.DataFrame(rows_a), width="stretch", hide_index=True)
                        else:
                            st.info("Aún no hay registros de ingreso en ZUMI.")
                except Exception:
                    pass
                finally:
                    try:
                        conn_a.close()
                    except Exception:
                        pass
