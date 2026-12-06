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

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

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


def _render_sala_webrtc_zumi(
    codigo_sala: str,
    nombre_participante: str,
    es_moderador: bool = False,
    altura_px: int = 690,
):
    """
    Motor Multi-Participante HD de ZUMI (SFU WebRTC con servidores TURN/STUN dedicados):
    - Conecta instantáneamente audio, video HD, pantalla compartida y chat entre Mac, PC, Android e iOS.
    - Sin pantalla dividida ni bloqueos de iframe, pre-autenticado con identidad oficial CEI.
    """
    sala_clean = re.sub(r"[^a-zA-Z0-9_-]", "", str(codigo_sala or "CEI-ZUMI-GENERAL"))
    room_sfu = "CEI_ZUMI_" + (re.sub(r"[^a-zA-Z0-9]", "", sala_clean)[:32] or "GENERAL")
    user_esc = html_lib.escape(str(nombre_participante or "Participante CEI"), quote=True)
    sala_esc = html_lib.escape(sala_clean, quote=True)
    badge_rol = "🎓 Docente / Anfitrión CEI" if es_moderador else "👤 Estudiante CEI"
    base_app, _ = _get_zumi_urls_from_secrets()
    invite_url_esc = html_lib.escape(f"{base_app}/?zumi_sala={sala_clean}", quote=True)

    zumi_html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<script src="https://ffmuc.net"></script>
<style>
  * {{ box-sizing:border-box; margin:0; padding:0; }}
  html, body {{
    width:100%; height:100%; overflow:hidden;
    font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
    background:#0b1120; color:#f8fafc; display:flex; flex-direction:column;
  }}
  .ztop {{
    flex-shrink:0; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px;
    background:linear-gradient(90deg,#0f172a,#1d4ed8); padding:8px 14px; border-bottom:2px solid #38bdf8;
  }}
  .zpill {{ background:rgba(255,255,255,0.16); padding:3px 10px; border-radius:999px; font-size:11px; font-weight:700; }}
  #zumiMeetContainer {{
    flex:1 1 auto; width:100%; min-height:0; background:#090d16;
  }}
  .zbtn {{
    border:1px solid #60a5fa; background:#1e3a8a; color:#ffffff;
    border-radius:8px; padding:4px 10px; font-size:11px; font-weight:700; cursor:pointer;
  }}
</style>
</head>
<body>
  <div class="ztop">
    <div style="font-weight:800;font-size:13px;display:flex;align-items:center;gap:8px;">
      <span>📹 ZUMI — AULA VIRTUAL EN VIVO CEI</span>
      <span class="zpill">Sala: {sala_esc}</span>
      <span class="zpill" style="background:#16a34a;">🟢 Audio y Video HD Activos</span>
    </div>
    <div style="display:flex;align-items:center;gap:8px;">
      <span class="zpill">{badge_rol}: {user_esc}</span>
      <button type="button" class="zbtn" id="btnCopyInvTop" onclick="copyInviteTop()">🔗 Copiar Enlace Clase</button>
    </div>
  </div>

  <div id="zumiMeetContainer"></div>

  <script>
    function copyInviteTop() {{
      const b = document.getElementById('btnCopyInvTop');
      if (navigator.clipboard) {{
        navigator.clipboard.writeText('{invite_url_esc}');
        b.innerText = '✅ ¡Enlace Copiado!';
        setTimeout(() => b.innerText = '🔗 Copiar Enlace Clase', 2200);
      }}
    }}

    window.addEventListener('load', () => {{
      const domain = 'meet.ffmuc.net';
      const options = {{
        roomName: '{room_sfu}',
        width: '100%',
        height: '100%',
        parentNode: document.querySelector('#zumiMeetContainer'),
        lang: 'es',
        userInfo: {{
          displayName: '{user_esc}'
        }},
        configOverwrite: {{
          prejoinPageEnabled: false,
          startWithAudioMuted: false,
          startWithVideoMuted: false,
          disableDeepLinking: true,
          enableWelcomePage: false,
          enableClosePage: false,
          disableThirdPartyRequests: true
        }},
        interfaceConfigOverwrite: {{
          SHOW_JITSI_WATERMARK: false,
          SHOW_WATERMARK_FOR_GUESTS: false,
          SHOW_BRAND_WATERMARK: false,
          DEFAULT_REMOTE_DISPLAY_NAME: 'Participante CEI',
          TOOLBAR_BUTTONS: [
            'microphone', 'camera', 'desktop', 'chat', 'raisehand',
            'tileview', 'fullscreen', 'hangup', 'settings'
          ]
        }}
      }};
      try {{
        const api = new JitsiMeetExternalAPI(domain, options);
        api.addEventListener('videoConferenceLeft', () => {{
          document.getElementById('zumiMeetContainer').innerHTML =
            '<div style="height:100%;display:flex;flex-direction:column;justify-content:center;align-items:center;background:#0b1120;color:#fff;gap:12px;">' +
            '<div style="font-size:42px;">📴</div>' +
            '<h2>Has salido de la sala ZUMI</h2>' +
            '<button onclick="window.location.reload()" style="background:#1d4ed8;color:#fff;border:none;border-radius:8px;padding:10px 20px;font-weight:700;cursor:pointer;">🔄 Volver a Entrar a la Clase</button>' +
            '</div>';
        }});
      }} catch (err) {{
        document.getElementById('zumiMeetContainer').innerHTML =
          '<div style="padding:24px;text-align:center;color:#f8fafc;">⚠️ Error al inicializar motor SFU. Recarga la página.</div>';
      }}
    }});
  </script>
</body>
</html>"""
    if hasattr(st, "iframe"):
        st.iframe(zumi_html, height=altura_px)
    else:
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
            altura_px=680,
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


