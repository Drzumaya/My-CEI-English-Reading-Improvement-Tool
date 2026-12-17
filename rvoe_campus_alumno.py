import time
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st
import streamlit.components.v1 as components

from control_escolar_rvoe import _open_rvoe_pg as _open_rvoe_conn

try:
    from rvoe_control_escolar import registrar_auditoria_rvoe
except Exception:
    def registrar_auditoria_rvoe(usuario: str, rol: str, accion: str, detalle: str = ""):
        pass


def _aplicar_candados_sep_js():
    components.html(
        """
        <script>
        (function() {
            const doc = window.parent.document;
            if (!doc || doc.getElementById('rvoe-sep-lock-style')) return;
            const style = doc.createElement('style');
            style.id = 'rvoe-sep-lock-style';
            style.innerHTML = `
                .stApp { user-select: none !important; -webkit-user-select: none !important; }
                button[title*="Pronunciar"], button[title*="Traducir"] { display: none !important; }
            `;
            doc.head.appendChild(style);
            doc.addEventListener('contextmenu', e => e.preventDefault());
            doc.addEventListener('copy', e => e.preventDefault());
            doc.addEventListener('paste', e => e.preventDefault());
        })();
        </script>
        """,
        height=0,
    )

def _buscar_api_key_gemini() -> str:
    import os
    for k_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        if k_name in st.secrets and not isinstance(st.secrets[k_name], dict):
            val = str(st.secrets[k_name]).strip()
            if val:
                return val
        for _, v in st.secrets.items():
            if isinstance(v, dict):
                for sk, sv in v.items():
                    if str(sk).upper() == k_name and str(sv or "").strip():
                        return str(sv).strip()
        env_v = str(os.environ.get(k_name) or "").strip()
        if env_v:
            return env_v
    return ""

@st.cache_data(ttl=86400, show_spinner=False)
def _generar_contextualizacion_situada(
    clave_uac: str,
    nombre_materia: str,
    titulo_leccion: str,
    contenido_base: str,
    criterio: str,
    enfoque_usuario: str,
) -> str:
    """Genera y cachea por 24h una contextualización situada anclada a la progresión SEP."""
    api_key = _buscar_api_key_gemini()
    es_ingles = ("ingl" in nombre_materia.lower()) or ("english" in titulo_leccion.lower())
    idioma_salida = (
        "Redacta en inglés académico/laboral (nivel B1/B2) con glosario breve al español."
        if es_ingles
        else "Redacta en español académico claro para Bachillerato en México (MCCEMS)."
    )

    prompt = (
        f"Eres un Arquitecto de Diseño Instruccional especializado en Aprendizaje Situado y MCCEMS (SEP México).\n"
        f"Materia: {clave_uac} — {nombre_materia}\n"
        f"Progresión Oficial: {titulo_leccion}\n"
        f"Contenido Base: {contenido_base[:900]}\n\n"
        f"CRITERIO DE CONTEXTUALIZACIÓN: {criterio}\n"
        f"PARÁMETRO ESPECÍFICO DEL ESTUDIANTE: {enfoque_usuario}\n\n"
        f"Instrucciones estrictas:\n"
        f"1. Mantén el rigor científico/académico de la progresión sin salirte del tema oficial.\n"
        f"2. Aterriza el concepto directamente al parámetro '{enfoque_usuario}' bajo el enfoque de '{criterio}'.\n"
        f"3. Estructura la respuesta exactamente en 4 apartados breves con Markdown:\n"
        f"   - **🎯 Objetivo Contextualizado**\n"
        f"   - **🌅 Introducción Situada** (por qué importa en ese contexto)\n"
        f"   - **⚙️ Cuerpo / Aplicación Práctica** (caso resuelto, simulación o análisis aplicado)\n"
        f"   - **🧭 Conclusión y Reto de Transferencia** (pregunta crítica para su entregable)\n"
        f"4. {idioma_salida}"
    )

    if api_key:
        try:
            from google import genai
            client = genai.Client(api_key=api_key)
            for modelo_id in ("gemini-2.5-flash", "gemini-2.0-flash"):
                try:
                    resp = client.models.generate_content(model=modelo_id, contents=prompt)
                    txt_ok = str(getattr(resp, "text", "") or "").strip()
                    if txt_ok:
                        return txt_ok
                except Exception:
                    continue
        except Exception:
            pass

    # Respaldo didáctico estructurado si la API externa está en pausa o sin cuota
    return (
        f"**🎯 Objetivo Contextualizado ({clave_uac} — {nombre_materia})**\n"
        f"Aplicar los principios de *{titulo_leccion}* directamente al contexto de **{enfoque_usuario}** ({criterio}).\n\n"
        f"**🌅 Introducción Situada**\n"
        f"En el entorno real de **{enfoque_usuario}**, comprender esta progresión permite tomar decisiones fundamentadas "
        f"con evidencia cuantitativa y pensamiento crítico.\n\n"
        f"**⚙️ Cuerpo / Aplicación Práctica**\n"
        f"1. Identifica las variables principales de *{titulo_leccion}* presentes en **{enfoque_usuario}**.\n"
        f"2. Contrasta el contenido base de la lección con un caso real observable en tu comunidad o área de interés.\n"
        f"3. Documenta tu análisis o procedimiento paso a paso para integrarlo en tu entregable.\n\n"
        f"**🧭 Conclusión y Reto de Transferencia**\n"
        f"¿De qué manera concreta la aplicación de **{titulo_leccion}** mejora una situación real dentro de **{enfoque_usuario}**? "
        f"Responde esta pregunta dentro de tu resumen o PDF de entregable."
    )


    resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    return str(getattr(resp, "text", "") or "").strip()

def _verificar_pago_puntual_rvoe(usuario_login: str) -> tuple[bool, str]:
    """Reutiliza evaluar_estado_financiero_alumno de ceigrammarly.py para validar pago puntual."""
    import sys
    for mod_name in ("ceigrammarly", "__main__"):
        mod_obj = sys.modules.get(mod_name)
        fn_fin = getattr(mod_obj, "evaluar_estado_financiero_alumno", None) if mod_obj else None
        if callable(fn_fin):
            try:
                est = fn_fin(usuario_login) or {}
                if bool(est.get("en_mora")) or bool(est.get("bloqueado_mora")):
                    return False, str(est.get("mensaje_estado") or "Adeudo vencido detectado. Regulariza tu bloque en Mis Pagos.")
                return True, "Pago puntual al corriente"
            except Exception:
                pass
    return True, "Pago puntual al corriente"

def _generar_boletin_cei_rvoe_pdf(
    usuario: str,
    matricula: str,
    curp: str,
    cuatrimestre: int,
    filas_materias: list[dict],
) -> tuple[bytes, str]:
    """Genera el Boletín de Calificaciones RVOE con el formato institucional de CEI English."""
    import hashlib
    import hmac
    import io
    import random
    import qrcode
    from fpdf import FPDF

    ahora = datetime.now(ZoneInfo("America/Hermosillo"))
    folio_bol = f"BOL-RVOE-{ahora.strftime('%Y%m%d')}-{random.randint(1000, 9999)}"
    sello = hmac.new(
        b"CEI-SONORA-RVOE-2026-SECURE",
        f"{folio_bol}|{matricula}|{cuatrimestre}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest().upper()[:32]

    def _lat(s: str) -> str:
        return str(s or "").replace("—", "-").replace("•", "*").encode("latin-1", "replace").decode("latin-1")

    pdf = FPDF(orientation="P", unit="mm", format="Letter")
    pdf.add_page()

    # Encabezado institucional estilo CEI English (Azul Marino + Dorado)
    pdf.set_fill_color(15, 34, 64)
    pdf.rect(12, 10, 192, 25, style="F")
    pdf.set_draw_color(212, 175, 55)
    pdf.set_line_width(0.8)
    pdf.line(12, 35, 204, 35)

    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_xy(15, 13)
    pdf.cell(186, 6, _lat("CAREER ENGLISH INSTITUTE (CEI) - BACHILLERATO RVOE"), ln=True, align="C")
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_x(15)
    pdf.cell(186, 5, _lat("BOLETIN OFICIAL DE CALIFICACIONES Y RUBRICA INTEGRAL (SEC SONORA / SEP)"), ln=True, align="C")
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_x(15)
    pdf.cell(186, 4.5, _lat("Agua Prieta, Sonora, Mexico | Acuerdo 450 & MCCEMS (Plan 2 Anos)"), ln=True, align="C")

    # Datos del estudiante
    pdf.set_text_color(20, 25, 35)
    pdf.set_fill_color(244, 247, 252)
    pdf.set_draw_color(180, 195, 215)
    pdf.set_line_width(0.3)
    pdf.rect(12, 39, 192, 22, style="FD")
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_xy(15, 41.5)
    pdf.cell(105, 5, _lat(f"Estudiante: {usuario[:42]}"))
    pdf.cell(80, 5, _lat(f"Matricula: {matricula}"), ln=True)
    pdf.set_x(15)
    pdf.cell(105, 5, _lat(f"CURP: {curp or 'EN VALIDACION RENAPO'}"))
    pdf.cell(80, 5, _lat(f"Cuatrimestre: {cuatrimestre} de 6"), ln=True)
    pdf.set_x(15)
    pdf.set_font("Helvetica", "", 8)
    pdf.cell(185, 5, _lat(f"Folio Boletin: {folio_bol} | Emision: {ahora.strftime('%Y-%m-%d %H:%M')} (Hora Sonora)"), ln=True)

    # Tabla desglosada por criterios de rúbrica
    pdf.set_xy(12, 65)
    pdf.set_fill_color(26, 48, 84)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.8)
    cols = (22, 66, 20, 20, 22, 20, 22)
    hdrs = ("Clave", "Asignatura (UAC)", "Vid 10%", "Ctx 20%", "Ent/Ex 70%", "Final", "Estatus")
    for w, h in zip(cols, hdrs):
        pdf.cell(w, 7, _lat(h), border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "", 7.8)
    notas = []
    for i, r in enumerate(filas_materias, start=1):
        pdf.set_fill_color(248, 250, 253) if i % 2 == 0 else pdf.set_fill_color(255, 255, 255)
        pdf.set_x(12)
        c_fin = float(r.get("final", 0.0))
        if c_fin > 0:
            notas.append(c_fin)
        vals = (
            str(r.get("clave", ""))[:10],
            str(r.get("materia", ""))[:36],
            f"{float(r.get('vid', 0.0)):.2f}",
            f"{float(r.get('ctx', 0.0)):.2f}",
            f"{float(r.get('resto', 0.0)):.2f}",
            f"{c_fin:.1f}" if c_fin > 0 else "Cursando",
            str(r.get("estatus", "En curso"))[:12],
        )
        aligns = ("C", "L", "C", "C", "C", "C", "C")
        for w, v, a in zip(cols, vals, aligns):
            pdf.cell(w, 6.5, _lat(v), border=1, align=a, fill=True)
        pdf.ln()

    prom = round(sum(notas) / len(notas), 2) if notas else 0.0
    pdf.set_x(12)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_fill_color(235, 242, 252)
    pdf.cell(150, 7, _lat("PROMEDIO GENERAL ACUMULADO (ESCALA OFICIAL SEP 5.0 - 10.0):"), border=1, align="R", fill=True)
    pdf.cell(42, 7, _lat(f"{prom:.2f}"), border=1, align="C", fill=True)
    pdf.ln(12)

    qr_buf = io.BytesIO()
    qrcode.make(f"https://streamlit.app{folio_bol}").save(qr_buf, format="PNG")
    qr_buf.seek(0)
    y_q = pdf.get_y()
    pdf.image(qr_buf, x=14, y=y_q, w=20)
    pdf.set_xy(37, y_q + 2)
    pdf.set_font("Helvetica", "B", 7.5)
    pdf.cell(160, 4, _lat("TIMBRE DIGITAL INSTITUCIONAL CEI (HMAC-SHA256) - VALIDEZ ACADEMICA"), ln=True)
    pdf.set_x(37)
    pdf.set_font("Helvetica", "", 7)
    pdf.multi_cell(160, 4, _lat(f"Folio: {folio_bol} | Sello Criptografico: {sello}\nDocumento expedido por cumplimiento de pago puntual."))
    return bytes(pdf.output()), folio_bol


def render_rvoe_campus_alumno(usuario_actual: str, rol_actual: str = "Alumno", is_owner: bool = False):
    st.markdown("### 🎒 Campus Bachillerato en Línea RVOE (SEC Sonora / SEP — Plan 2 Años)")
    st.caption("Modalidad Cuatrimestral (6 Cuatrimestres) • Acuerdo 450 & MCCEMS • Trazabilidad Oficial Auditada.")

    conn = _open_rvoe_conn()
    if not conn:
        st.error("⚠️ No hay conexión activa con PostgreSQL en Supabase.")
        return

    with conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                ALTER TABLE users_padron
                ADD COLUMN IF NOT EXISTS dias_clase TEXT DEFAULT 'Por asignar',
                ADD COLUMN IF NOT EXISTS horario_clase TEXT DEFAULT 'Por asignar',
                ADD COLUMN IF NOT EXISTS docente_asignado TEXT DEFAULT 'Claustro Docente CEI';
                """
            )
            cur.execute(
                """
                SELECT id, COALESCE(matricula, 'CEI-2026-' || LPAD(id::text, 4, '0')),
                       COALESCE(curp, ''), COALESCE(cuatrimestre_actual, 1),
                       COALESCE(dias_clase, 'Por asignar'), COALESCE(horario_clase, 'Por asignar'),
                       COALESCE(docente_asignado, 'Claustro Docente CEI')
                FROM users_padron
                WHERE LOWER(TRIM(usuario)) = LOWER(TRIM(%s))
                LIMIT 1;
                """,
                (usuario_actual.strip(),),
            )
            u_row = cur.fetchone()
    conn.close()


    if not u_row and not is_owner:
        st.warning("Tu usuario aún no tiene matrícula activa en el padrón RVOE.")
        return

    al_id = u_row[0] if u_row else None
    al_mat = u_row[1] if u_row else "CEI-INSPECTOR-SEP"
    al_curp = u_row[2] if u_row else ""
    cuat_vigente = int(u_row[3]) if u_row else 1
    dias_agenda = str(u_row[4] or "Por asignar")
    horario_agenda = str(u_row[5] or "Por asignar")
    docente_agenda = str(u_row[6] or "Claustro Docente CEI")

    st.info(
        f"👤 **Alumno(a):** `{usuario_actual}`  •  🆔 **Matrícula:** `{al_mat}`  •  "
        f"📅 **Cuatrimestre Vigente:** **{cuat_vigente}° de 6 (Plan 2 Años)**"
    )
    # ==========================================================================
    # VISTA ENFOCADA (LIMPIA EL CONTENEDOR AL GENERAR CONTEXTUALIZACIÓN O BOLETÍN)
    # ==========================================================================
    vista_enfocada = st.session_state.get("rvoe_vista_enfocada")
    if vista_enfocada == "CONTEXTUALIZACION" and st.session_state.get("rvoe_ctx_activa_texto"):
        if st.button("⬅️ Volver a Pantalla Principal del Campus", type="primary", width="stretch", key="btn_back_from_ctx"):
            st.session_state["rvoe_vista_enfocada"] = None
            st.rerun()

        st.markdown(f"#### 🌍 {st.session_state.get('rvoe_ctx_activa_titulo', 'Caso Contextualizado a tu Realidad')}")
        st.success("✅ **Puntaje de Contextualización Situada acreditado: 2.00 / 2.00 pts (20%)**")
        with st.container(height=460, border=True):
            st.markdown(st.session_state["rvoe_ctx_activa_texto"])
        return

    if vista_enfocada == "BOLETIN" and st.session_state.get("last_bol_rvoe_pdf"):
        if st.button("⬅️ Volver a Pantalla Principal del Campus", type="primary", width="stretch", key="btn_back_from_bol"):
            st.session_state["rvoe_vista_enfocada"] = None
            st.rerun()

        f_b = st.session_state.get("last_bol_rvoe_folio", "BOLETIN-RVOE")
        st.markdown(f"#### 📜 Boletín Oficial de Calificaciones RVOE — Folio `{f_b}`")
        with st.container(height=460, border=True):
            filas_prev = st.session_state.get("last_bol_rvoe_filas") or []
            if filas_prev:
                st.table([
                    {
                        "Clave": r["clave"],
                        "Asignatura": r["materia"],
                        "Video (10%)": f"{r['vid']:.2f}",
                        "Contexto (20%)": f"{r['ctx']:.2f}",
                        "Entregable/Ex (70%)": f"{r['resto']:.2f}",
                        "Calif. Final": f"{r['final']:.1f}" if r["final"] > 0 else "Cursando",
                        "Estatus": r["estatus"],
                    }
                    for r in filas_prev
                ])
            st.download_button(
                label=f"⬇️ Descargar Boletín Oficial en PDF ({f_b}.pdf)",
                data=st.session_state["last_bol_rvoe_pdf"],
                file_name=f"{f_b}.pdf",
                mime="application/pdf",
                type="primary",
                width="stretch",
                key="btn_dl_bol_focused_view",
            )
        return

    # ==========================================================================
    # BOTONES: RÚBRICA DE EVALUACIÓN GENERAL Y BOLETÍN VINCULADO A PAGO PUNTUAL
    # ==========================================================================
    if "rvoe_ver_rubrica_gral" not in st.session_state:
        st.session_state["rvoe_ver_rubrica_gral"] = False

    c_rb1, c_rb2 = st.columns([1.2, 1.2])
    with c_rb1:
        lbl_rb = "🔽 Ocultar Rúbrica General" if st.session_state["rvoe_ver_rubrica_gral"] else "📊 Rúbrica de Evaluación General"
        if st.button(lbl_rb, type="secondary", width="stretch", key="btn_toggle_rubrica_rvoe"):
            st.session_state["rvoe_ver_rubrica_gral"] = not st.session_state["rvoe_ver_rubrica_gral"]
            st.rerun()

    with c_rb2:
        pago_puntual_ok, msg_pago_rvoe = _verificar_pago_puntual_rvoe(usuario_actual)
        if not pago_puntual_ok:
            st.button("🔒 Boletín Bloqueado (Requiere Pago Puntual)", disabled=True, width="stretch", key="btn_bol_locked_rvoe")
        else:
            if st.button("📥 Generar Boletín de Calificaciones (PDF)", type="primary", width="stretch", key="btn_gen_bol_rvoe"):
                conn_b = _open_rvoe_conn()
                filas_bol = []
                if conn_b:
                    try:
                        with conn_b.cursor() as cur:
                            cur.execute(
                                """
                                SELECT m.clave_uac, m.nombre_materia,
                                       COALESCE(MAX(e.video_calif_10), 0.0),
                                       COALESCE(MAX(e.ctx_calif_20), 0.0),
                                       COALESCE(MAX(a.calificacion_num), 0.0),
                                       COALESCE(MAX(a.resultado), 'Cursando')
                                FROM rvoe_materias m
                                LEFT JOIN rvoe_lecciones l ON l.materia_id = m.id
                                LEFT JOIN rvoe_entregas_alumnos e ON e.leccion_id = l.id AND e.user_id = %s
                                LEFT JOIN cei_rvoe_actas a ON LOWER(TRIM(a.usuario_estudiante)) = LOWER(TRIM(%s))
                                     AND a.asignatura_modulo LIKE (m.clave_uac || '%%')
                                WHERE m.activa = TRUE AND m.cuatrimestre = %s
                                GROUP BY m.clave_uac, m.nombre_materia
                                ORDER BY m.clave_uac ASC;
                                """,
                                (al_id or -1, usuario_actual.strip(), cuat_vigente),
                            )
                            for r_b in cur.fetchall():
                                v_10, c_20, act_num, act_res = float(r_b[2] or 0.0), float(r_b[3] or 0.0), float(r_b[4] or 0.0), str(r_b[5] or "Cursando")
                                resto_70 = round(max(0.0, act_num - v_10 - c_20), 2) if act_num > 0 else 0.0
                                filas_bol.append({
                                    "clave": r_b[0],
                                    "materia": r_b[1],
                                    "vid": v_10,
                                    "ctx": c_20,
                                    "resto": resto_70,
                                    "final": act_num,
                                    "estatus": act_res,
                                })
                    finally:
                        conn_b.close()

                bol_bytes, bol_folio = _generar_boletin_cei_rvoe_pdf(
                    usuario=usuario_actual,
                    matricula=al_mat,
                    curp=al_curp,
                    cuatrimestre=cuat_vigente,
                    filas_materias=filas_bol,
                )
                st.session_state["last_bol_rvoe_pdf"] = bol_bytes
                st.session_state["last_bol_rvoe_folio"] = bol_folio
                st.session_state["last_bol_rvoe_filas"] = filas_bol
                st.session_state["rvoe_vista_enfocada"] = "BOLETIN"
                st.rerun()                
                registrar_auditoria_rvoe(usuario_actual, rol_actual, "DESCARGA_BOLETIN_RVOE", f"{al_mat} | {bol_folio}")

    if not pago_puntual_ok:
        st.warning(f"💳 **Acceso a Boletín Oficial restringido por pago:** {msg_pago_rvoe}")

    if st.session_state.get("last_bol_rvoe_pdf"):
        f_b = st.session_state.get("last_bol_rvoe_folio", "BOLETIN-RVOE")
        st.download_button(
            label=f"⬇️ Guardar Boletín Oficial RVOE ({f_b}.pdf)",
            data=st.session_state["last_bol_rvoe_pdf"],
            file_name=f"{f_b}.pdf",
            mime="application/pdf",
            type="primary",
            width="stretch",
            key="btn_dl_bol_rvoe_ready",
        )

    if st.session_state.get("rvoe_ver_rubrica_gral", False):
        with st.container(border=True):
            st.markdown("#### 📊 Rúbrica Oficial de Evaluación Cuatrimestral (Escala SEP 5.0 a 10.0)")
            st.table([
                {"Criterio Evaluable": "1. Visualización de Video Explicativo", "Ponderación": "10%", "Puntaje Máx.": "1.00 pt", "Evidencia Auditada": "Minutos vistos / Duración total"},
                {"Criterio Evaluable": "2. Contextualización Situada (Aprendizaje Aplicado)", "Ponderación": "20%", "Puntaje Máx.": "2.00 pts", "Evidencia Auditada": "Caso situado aplicado a Geografía/Proyecto"},
                {"Criterio Evaluable": "3. Entregable de Progresión y Simulador PhET", "Ponderación": "30%", "Puntaje Máx.": "3.00 pts", "Evidencia Auditada": "Resumen + Audio o PDF de Procedimientos"},
                {"Criterio Evaluable": "4. Evaluación Sumativa Oficial (Candados SEP)", "Ponderación": "40%", "Puntaje Máx.": "4.00 pts", "Evidencia Auditada": "Examen estandarizado + Cámara ZUMI ≥ 80%"},
                {"Criterio Evaluable": "CALIFICACIÓN FINAL DE ASIGNATURA", "Ponderación": "100%", "Puntaje Máx.": "10.00 pts", "Evidencia Auditada": "Mínima aprobatoria SEP: 6.0 pts"},
            ])

    # ==========================================================================
    # BOTÓN AGENDA RVOE, CÁLCULO 20% MEDIACIÓN DOCENTE (SEP) Y ASISTENCIA ZUMI
    # ==========================================================================
    if "rvoe_ver_agenda_zumi" not in st.session_state:
        st.session_state["rvoe_ver_agenda_zumi"] = True

    c_ag_btn1, c_ag_btn2 = st.columns([1.4, 1.0])
    with c_ag_btn1:
        lbl_ag = (
            "🔽 Ocultar Agenda y Horas ZUMI (20% SEP)"
            if st.session_state["rvoe_ver_agenda_zumi"]
            else "📅 Ver Agenda de Clases y Horas ZUMI (20% SEP)"
        )
        if st.button(lbl_ag, type="secondary", width="stretch", key="btn_toggle_agenda_rvoe"):
            st.session_state["rvoe_ver_agenda_zumi"] = not st.session_state["rvoe_ver_agenda_zumi"]
            st.rerun()
    with c_ag_btn2:
        if st.button("📹 Entrar a Clase en Vivo (ZUMI)", type="primary", width="stretch", key="btn_go_zumi_from_rvoe"):
            registrar_auditoria_rvoe(
                usuario_actual,
                rol_actual,
                "ASISTENCIA_ZUMI_RVOE",
                f"{al_mat} | Ingreso a sesión síncrona ZUMI (Cuat. {cuat_vigente}°)",
            )
            st.session_state["active_stage_5"] = "PORTAL"
            st.session_state["active_student_workspace"] = "📹 ZUMI (Videollamada en Vivo)"
            st.session_state["zumi_panel_central_activo"] = True
            st.rerun()

    if st.session_state.get("rvoe_ver_agenda_zumi", True):
        creditos_cuat = 0
        sesiones_zumi_cnt = 0
        min_cam_real = 0.0

        conn_z = _open_rvoe_conn()
        if conn_z:
            try:
                with conn_z.cursor() as cur:
                    cur.execute(
                        "SELECT COALESCE(SUM(creditos), 0) FROM rvoe_materias WHERE activa = TRUE AND cuatrimestre = %s;",
                        (cuat_vigente,),
                    )
                    creditos_cuat = int(cur.fetchone()[0] or 0)

                    cur.execute(
                        "SELECT COUNT(*) FROM rvoe_logs_auditoria WHERE LOWER(TRIM(usuario_nombre)) = LOWER(TRIM(%s)) AND accion = 'ASISTENCIA_ZUMI_RVOE';",
                        (usuario_actual.strip(),),
                    )
                    sesiones_zumi_cnt = int(cur.fetchone()[0] or 0)

                    cur.execute("SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'cei_asistencia');")
                    if bool(cur.fetchone()[0]):
                        cur.execute(
                            """
                            SELECT COUNT(*) FROM cei_asistencia
                            WHERE LOWER(TRIM(usuario_estudiante)) = LOWER(TRIM(%s))
                              AND LOWER(COALESCE(estatus, 'presente')) IN ('presente', 'asistio', 'retardo');
                            """,
                            (usuario_actual.strip(),),
                        )
                        sesiones_zumi_cnt += int(cur.fetchone()[0] or 0)

                    cur.execute("SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'rvoe_asistencia_zumi_minutos');")
                    if bool(cur.fetchone()[0]):
                        cur.execute(
                            """
                            SELECT COALESCE(SUM(minutos_camara_activa), 0.0)
                            FROM rvoe_asistencia_zumi_minutos
                            WHERE LOWER(TRIM(usuario_estudiante)) = LOWER(TRIM(%s));
                            """,
                            (usuario_actual.strip(),),
                        )
                        min_cam_real = float(cur.fetchone()[0] or 0.0)
            except Exception:
                pass
            finally:
                try:
                    conn_z.close()
                except Exception:
                    pass

        horas_totales_sep = creditos_cuat * 16
        horas_md_20_req = round(horas_totales_sep * 0.20, 1)
        horas_ei_80_req = round(horas_totales_sep * 0.80, 1)
        horas_zumi_acum = round(min_cam_real / 60.0, 2) if min_cam_real > 0 else round(sesiones_zumi_cnt * 1.5, 1)
        pct_md_cumplido = min(100, int((horas_zumi_acum / max(1.0, horas_md_20_req)) * 100)) if horas_md_20_req > 0 else 0

        with st.container(border=True):
            st.markdown(f"#### 📅 Agenda Cuatrimestral y Cómputo de Horas SEP (Acuerdo 450 — {cuat_vigente}° Cuatrimestre)")
            m_z1, m_z2, m_z3, m_z4 = st.columns(4)
            m_z1.metric("📚 Horas Totales (100%)", f"{horas_totales_sep} hrs", f"{creditos_cuat} créditos SEP")
            m_z2.metric("🧑‍🏫 Mediación Docente (20%)", f"{horas_md_20_req} hrs", "Mínimo Acuerdo 450")
            m_z3.metric("💻 Estudio Independiente (80%)", f"{horas_ei_80_req} hrs", "Plataforma 24/7")
            m_z4.metric("📹 Horas ZUMI Acreditadas", f"{horas_zumi_acum} hrs", f"{min_cam_real:.0f} min cámara")

            st.progress(
                pct_md_cumplido,
                text=f"Cumplimiento de Mediación Docente ZUMI (20% SEP): {horas_zumi_acum} / {horas_md_20_req} hrs ({pct_md_cumplido}%)",
            )

            st.markdown(
                f"🗓️ **Días de Sesión Síncrona:** `{dias_agenda}`  •  "
                f"⏰ **Horario Asignado:** `{horario_agenda}`  •  "
                f"👨‍🏫 **Docente Titular:** **{docente_agenda}**"
            )

    tab_estudio, tab_examen, tab_mi_exp = st.tabs([
        "📚 1. Modo Estudio y Entregables Multimateria",
        "🔒 2. Modo Examen Oficial (Candados SEP)",
        "📂 3. Mi Expediente y Calificaciones Oficiales",
    ])

    conn = _open_rvoe_conn()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, clave_uac, nombre_materia, cuatrimestre, campo_disciplinar, tipo_entregable, creditos
            FROM rvoe_materias
            WHERE activa = TRUE AND cuatrimestre = %s
            ORDER BY clave_uac ASC;
            """,
            (cuat_vigente,),
        )
        materias = cur.fetchall()
        if not materias:
            cur.execute(
                """
                SELECT id, clave_uac, nombre_materia, cuatrimestre, campo_disciplinar, tipo_entregable, creditos
                FROM rvoe_materias WHERE activa = TRUE ORDER BY cuatrimestre ASC, clave_uac ASC;
                """
            )
            materias = cur.fetchall()
    conn.close()

    with tab_estudio:
        if not materias:
            st.info("Control Escolar aún no ha cargado las Unidades de Aprendizaje Curricular (UAC) para este cuatrimestre.")
        else:
            mapa_mat = {f"{m[3]}° Cuat. | {m[1]} — {m[2]} ({m[4]})": m for m in materias}
            sel_m_lbl = st.selectbox("Selecciona Unidad de Aprendizaje Curricular (Materia):", list(mapa_mat.keys()), key="rvoe_al_sel_mat")
            mat_id, clave_uac, nom_mat, cuat_m, campo_m, tipo_ent, cred_m = mapa_mat[sel_m_lbl]

            conn = _open_rvoe_conn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, numero_progresion, titulo, contenido_lectura, video_url, simulador_url, instrucciones_entregable
                    FROM rvoe_lecciones WHERE materia_id = %s ORDER BY numero_progresion ASC;
                    """,
                    (mat_id,),
                )
                lecciones = cur.fetchall()
            conn.close()

            if not lecciones:
                st.info(f"Aún no hay progresiones publicadas para **{clave_uac} — {nom_mat}**.")
            else:
                mapa_lec = {f"Progresión {l[1]}: {l[2]}": l for l in lecciones}
                sel_l_lbl = st.selectbox("Selecciona Progresión / Lección:", list(mapa_lec.keys()), key="rvoe_al_sel_lec")
                lec_id, num_p, tit_l, lect_txt, vid_url, sim_url, inst_ent = mapa_lec[sel_l_lbl]

                st.markdown(f"#### 📖 {tit_l}")
                st.caption("🟢 **Modo Estudio Activo:** Video, simulador interactivo y resumen integrados en un mismo espacio.")

                tema_limpio_yt = str(tit_l or "").split(":", 1)[-1].strip()
                es_ingles_uac = ("ingl" in str(nom_mat or "").lower()) or ("english" in str(tit_l or "").lower())
                sufijo_yt = "ESL lesson explanation" if es_ingles_uac else "bachillerato clase explicacion"
                yt_query_tema = f"{str(nom_mat or '')} {tema_limpio_yt} {sufijo_yt}".strip()
                yt_search_url = "https://youtube.com" + urllib.parse.quote_plus(yt_query_tema)

                vid_timer_key = f"rvoe_vid_start_{lec_id}"
                vid_acum_key = f"rvoe_vid_acum_sec_{lec_id}"
                if vid_timer_key not in st.session_state:
                    st.session_state[vid_timer_key] = time.time()
                if vid_acum_key not in st.session_state:
                    st.session_state[vid_acum_key] = 0.0

                with st.container(border=True):
                    col_izq, col_der = st.columns([1.25, 1.15], gap="medium")

                    with col_izq:
                        st.markdown("##### 🎬 Video Explicativo y Evaluación de Tiempo (10%)")
                        tiene_video_curado = bool(vid_url and "dQw4w9WgXcQ" not in vid_url)
                        if tiene_video_curado:
                            st.video(vid_url)

                        st.link_button(
                            "🔍 Ver Videos Afines al Tema en YouTube",
                            url=yt_search_url,
                            width="stretch",
                        )

                        with st.container(border=True):
                            c_v1, c_v2 = st.columns(2)
                            dur_total_min = c_v1.number_input(
                                "⏱️ Duración total del video (min):",
                                min_value=1.0,
                                max_value=180.0,
                                value=10.0,
                                step=1.0,
                                key=f"dur_vid_{lec_id}",
                            )
                            seg_transcurridos = (time.time() - float(st.session_state[vid_timer_key])) + float(st.session_state[vid_acum_key])
                            min_auto = round(seg_transcurridos / 60.0, 2)
                            min_vistos_in = c_v2.number_input(
                                "👁️ Minutos vistos:",
                                min_value=0.0,
                                max_value=float(dur_total_min),
                                value=min(float(dur_total_min), max(0.0, min_auto)),
                                step=0.5,
                                key=f"vistos_vid_{lec_id}",
                            )

                            pct_visto = min(100.0, (float(min_vistos_in) / max(1.0, float(dur_total_min))) * 100.0)
                            nota_video_10 = round((pct_visto / 100.0) * 1.0, 2)

                            st.progress(int(pct_visto), text=f"Avance de video: {pct_visto:.0f}% → Aporte: {nota_video_10:.2f} / 1.00 pt (10%)")
                            c_vb1, c_vb2 = st.columns(2)
                            if c_vb1.button("🔄 Actualizar Cronómetro", key=f"btn_sync_vid_{lec_id}", width="stretch"):
                                st.rerun()
                            if c_vb2.button("✅ Marcar Video Completo (100%)", key=f"btn_full_vid_{lec_id}", width="stretch"):
                                st.session_state[vid_acum_key] = float(dur_total_min) * 60.0
                                st.rerun()

                        if sim_url:
                            st.markdown("##### 🧪 Simulador Interactivo de Laboratorio (PhET)")
                            components.iframe(sim_url, height=420, scrolling=True)
                            st.link_button("↗️ Abrir Simulador en Pantalla Completa", url=sim_url, width="stretch")

                    with col_der:
                        st.markdown("##### 📄 Guía de Lectura y Bosquejo Estructural")
                        with st.container(border=True):
                            st.markdown(
                                f"**🎯 Objetivo de la Progresión:** Dominar los fundamentos de *{tema_limpio_yt}* "
                                f"correspondientes a **{clave_uac} — {nom_mat}**.\n\n"
                                f"**1. Introducción:** Contextualización conceptual y relevancia académica.\n"
                                f"**2. Cuerpo (Desarrollo Base):**\n\n{lect_txt}\n\n"
                                f"**3. Conclusión:** Síntesis de conceptos clave listos para su transferencia práctica."
                            )

                        # ==========================================================
                        # SECCIÓN DE APRENDIZAJE SITUADO (CONTEXTUALIZACIÓN IA)
                        # ==========================================================
                        st.markdown("##### 🌍 Contextualización Situada (Aprendizaje Aplicado)")
                        with st.container(border=True):
                            c_ctx1, c_ctx2 = st.columns([1.1, 1.6])
                            criterio_ctx = c_ctx1.selectbox(
                                "Criterio de contextualización:",
                                [
                                    "📍 Geografía / Entorno Local",
                                    "💼 Asunto / Área de Interés",
                                    "🧩 Problema Real a Resolver",
                                    "🚀 Proyecto Específico",
                                ],
                                key=f"crit_ctx_{lec_id}",
                            )
                            placeholder_map = {
                                "📍 Geografía / Entorno Local": "Ej: Agua Prieta, Sonora / Industria maquiladora y comercio fronterizo",
                                "💼 Asunto / Área de Interés": "Ej: Logística internacional, salud, finanzas o tecnología",
                                "🧩 Problema Real a Resolver": "Ej: Optimización de costos energéticos o atención a clientes bilingües",
                                "🚀 Proyecto Específico": "Ej: Plan de negocios de exportación o prototipo sustentable",
                            }
                            detalle_ctx = c_ctx2.text_input(
                                "Define tu contexto específico:",
                                value="Agua Prieta, Sonora (Frontera Norte)" if "Geografía" in criterio_ctx else "",
                                placeholder=placeholder_map.get(criterio_ctx, ""),
                                key=f"det_ctx_{lec_id}",
                            )

                            if st.button(
                                "✨ Generar Caso Contextualizado a mi Realidad",
                                type="secondary",
                                width="stretch",
                                key=f"btn_gen_ctx_{lec_id}",
                            ):
                                if not detalle_ctx.strip():
                                    st.warning("Escribe un lugar, asunto, problema o proyecto para contextualizar la lección.")
                                else:
                                    with st.spinner("Construyendo andamiaje situado con IA..."):
                                        txt_ctx = _generar_contextualizacion_situada(
                                            clave_uac=clave_uac,
                                            nombre_materia=nom_mat,
                                            titulo_leccion=tit_l,
                                            contenido_base=lect_txt,
                                            criterio=criterio_ctx,
                                            enfoque_usuario=detalle_ctx.strip(),
                                        )
                                        st.session_state[f"ctx_out_{lec_id}"] = txt_ctx
                                        registrar_auditoria_rvoe(
                                            usuario_actual,
                                            rol_actual,
                                            "CONTEXTUALIZACION_SITUADA_RVOE",
                                            f"{al_mat} | {clave_uac} Prog.{num_p} | {criterio_ctx}: {detalle_ctx.strip()[:60]}",
                                        )

                            if st.session_state.get(f"ctx_out_{lec_id}"):
                                st.markdown(st.session_state[f"ctx_out_{lec_id}"])
                            nota_ctx_20 = 2.00 if st.session_state.get(f"ctx_out_{lec_id}") else 0.00
                            st.progress(
                                int((nota_ctx_20 / 2.0) * 100),
                                text=f"Puntaje de Contextualización Situada: {nota_ctx_20:.2f} / 2.00 pts (20%)",
                            )
                st.session_state["rvoe_ctx_activa_titulo"] = f"{clave_uac} — {nom_mat} ({criterio_ctx})"
                st.session_state["rvoe_ctx_activa_texto"] = txt_ctx
                st.session_state["rvoe_vista_enfocada"] = "CONTEXTUALIZACION"
                st.rerun()


                        st.markdown("##### ✍️ Resumen y Entregable de la Progresión")
                        if inst_ent:
                            st.caption(f"📋 {inst_ent}")

                        if tipo_ent == "PDF_PROCEDIMIENTO":
                            st.info("📐 **Matemáticas / Ciencias:** Registra el enlace de tu PDF/imagen de procedimientos y tu resumen de resultados.")
                            ev_url_in = st.text_input("Enlace a PDF o Imagen de Procedimientos (Supabase/Drive):", key=f"ev_pdf_{lec_id}")
                            notas_proc = st.text_area("Resumen de procedimiento y resultados:", height=130, key=f"not_pdf_{lec_id}")
                            palabras_proc = len([w for w in notas_proc.split() if w.strip()])
                            st.caption(f"📊 Conteo: **{palabras_proc} palabras** • Video: **{nota_video_10:.2f}/1.00 pt (10%)**")

                            if st.button("📨 Enviar Procedimiento y Registrar Video (10%)", type="primary", key=f"btn_sub_pdf_{lec_id}", width="stretch"):
                                if not ev_url_in.strip():
                                    st.warning("Ingresa el enlace a tu archivo PDF o imagen.")
                                elif al_id is None:
                                    st.warning("Modo vista previa inspector: no se guarda entrega.")
                                else:
                                    conn = _open_rvoe_conn()
                                    with conn:
                                        with conn.cursor() as cur:
                                            cur.execute(
                                                """
                                                INSERT INTO rvoe_entregas_alumnos (
                                                    user_id, leccion_id, evidencia_url, texto_resumen,
                                                    conteo_palabras, video_minutos_vistos, video_calif_10
                                                )
                                                VALUES (%s, %s, %s, %s, %s, %s, %s);
                                                """,
                                                (al_id, lec_id, ev_url_in.strip(), notas_proc.strip(), palabras_proc, float(min_vistos_in), float(nota_video_10)),
                                            )
                                    conn.close()
                                    registrar_auditoria_rvoe(usuario_actual, rol_actual, "ENTREGA_PDF_Y_VIDEO_RVOE", f"{al_mat} | {clave_uac} Prog.{num_p} | Video {pct_visto:.0f}% ({nota_video_10:.2f}/1.0)")
                                    st.success(f"✅ Procedimiento enviado y **{nota_video_10:.2f}/1.00 pt (10%)** de video registrado.")
                        else:
                            st.info("🗣️ **Idiomas / Humanidades:** Redacta tu resumen analítico al lado del video y adjunta el enlace de tu audio.")
                            resumen_in = st.text_area("Resumen Analítico:", height=160, key=f"res_hum_{lec_id}")
                            palabras_cnt = len([w for w in resumen_in.split() if w.strip()])
                            st.caption(f"📊 Conteo en tiempo real: **{palabras_cnt} palabras** • Video: **{nota_video_10:.2f}/1.00 pt (10%)**")
                            audio_url_in = st.text_input("Enlace a Grabación de Audio (Supabase/Drive):", key=f"aud_hum_{lec_id}")

                            if st.button("📨 Enviar Resumen, Audio y Video (10%)", type="primary", key=f"btn_sub_hum_{lec_id}", width="stretch"):
                                if palabras_cnt < 25:
                                    st.warning("Escribe al menos 25 palabras en tu resumen analítico.")
                                elif al_id is None:
                                    st.warning("Modo vista previa inspector: no se guarda entrega.")
                                else:
                                    conn = _open_rvoe_conn()
                                    with conn:
                                        with conn.cursor() as cur:
                                            cur.execute(
                                                """
                                                INSERT INTO rvoe_entregas_alumnos (
                                                    user_id, leccion_id, evidencia_url, texto_resumen,
                                                    conteo_palabras, video_minutos_vistos, video_calif_10
                                                )
                                                VALUES (%s, %s, %s, %s, %s, %s, %s);
                                                """,
                                                (al_id, lec_id, audio_url_in.strip() or "resumen-texto", resumen_in.strip(), palabras_cnt, float(min_vistos_in), float(nota_video_10)),
                                            )
                                    conn.close()
                                    registrar_auditoria_rvoe(usuario_actual, rol_actual, "ENTREGA_AUDIO_RESUMEN_VIDEO_RVOE", f"{al_mat} | {clave_uac} Prog.{num_p} ({palabras_cnt} pal. | Video {nota_video_10:.2f}/1.0)")
                                    st.success(f"✅ Entrega registrada ({palabras_cnt} palabras + **{nota_video_10:.2f}/1.00 pt** de video).")

    with tab_examen:
        st.warning("🔒 **Módulo de Evaluación Sumativa Oficial (Acuerdo 450 SEP):** Al iniciar el examen se bloquea el traductor, pronunciación asistida y copiar/pegar, y se registra tu validación facial y tiempo de sesión.")
        if not materias:
            st.info("No hay materias disponibles para evaluación.")
        else:
            mapa_ex = {f"{m[3]}° Cuat. | {m[1]} — {m[2]}": m for m in materias}
            c_ex1, c_ex2 = st.columns([2, 1])
            sel_ex_m = c_ex1.selectbox("Materia a evaluar:", list(mapa_ex.keys()), key="rvoe_ex_mat")
            tipo_ev = c_ex2.selectbox("Tipo de Evaluación:", ["PARCIAL_1", "PARCIAL_2", "FINAL"], key="rvoe_ex_tipo")
            ex_mat_id, ex_clave, ex_nom, _, _, _, _ = mapa_ex[sel_ex_m]

            exam_active_key = f"rvoe_exam_active_{ex_mat_id}_{tipo_ev}"
            exam_start_key = f"rvoe_exam_start_{ex_mat_id}_{tipo_ev}"

            if not st.session_state.get(exam_active_key, False):
                foto_id = st.camera_input("📸 Paso 1 Obligatorio: Captura de Validación de Identidad previa al examen SEP", key=f"cam_sep_{ex_mat_id}_{tipo_ev}")
                if foto_id is not None:
                    if st.button("🚀 Iniciar Examen Oficial con Candados SEP (45 min)", type="primary", key=f"btn_start_ex_{ex_mat_id}_{tipo_ev}"):
                        st.session_state[exam_active_key] = True
                        st.session_state[exam_start_key] = time.time()
                        registrar_auditoria_rvoe(usuario_actual, rol_actual, "INICIO_EXAMEN_OFICIAL", f"{al_mat} | {ex_clave} ({tipo_ev}) | Identidad webcam verificada")
                        st.rerun()
            else:
                _aplicar_candados_sep_js()
                transcurrido = int(time.time() - float(st.session_state.get(exam_start_key, time.time())))
                restante = max(0, 2700 - transcurrido)
                mins, secs = divmod(restante, 60)
                st.error(f"🛡️ **EXAMEN EN CURSO — CANDADOS SEP ACTIVOS** | ⏱️ Tiempo restante: **{mins:02d}:{secs:02d} min**")

                conn = _open_rvoe_conn()
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT id, pregunta, opcion_a, opcion_b, opcion_c, opcion_d, respuesta_correcta
                        FROM rvoe_bancos_preguntas
                        WHERE materia_id = %s AND tipo_evaluacion = %s
                        ORDER BY id ASC;
                        """,
                        (ex_mat_id, tipo_ev),
                    )
                    reactivos = cur.fetchall()
                conn.close()

                if not reactivos:
                    st.info(f"Aún no hay reactivos cargados para **{ex_clave} ({tipo_ev})**. El docente debe cargarlos en el banco oficial.")
                    if st.button("Cerrar Vista de Examen", key=f"btn_cancel_ex_{ex_mat_id}_{tipo_ev}"):
                        st.session_state[exam_active_key] = False
                        st.rerun()
                else:
                    with st.form(f"form_exam_sep_{ex_mat_id}_{tipo_ev}"):
                        respuestas_al = {}
                        for idx_q, q in enumerate(reactivos, start=1):
                            q_id, q_txt, op_a, op_b, op_c, op_d, resp_ok = q
                            st.markdown(f"**{idx_q}. {q_txt}**")
                            opciones = [f"A) {op_a}", f"B) {op_b}", f"C) {op_c}", f"D) {op_d}"]
                            sel_op = st.radio("Selecciona respuesta:", opciones, index=None, key=f"q_sep_{q_id}")
                            respuestas_al[q_id] = (sel_op[0] if sel_op else "", resp_ok)

                        if st.form_submit_button("🔏 Finalizar y Asentar Examen Oficial", type="primary"):
                            aciertos = sum(1 for v in respuestas_al.values() if v[0] == v[1])
                            total_q = len(reactivos)
                            calif_sep = round(max(5.0, (aciertos / total_q) * 10.0), 1)
                            estatus_final = "ACREDITADO" if calif_sep >= 6.0 else "NO ACREDITADO"
                            folio_ex = f"EX-{ex_clave}-{datetime.now(ZoneInfo('America/Hermosillo')).strftime('%Y%m%d%H%M')}"

                            if al_id is not None:
                                conn = _open_rvoe_conn()
                                with conn:
                                    with conn.cursor() as cur:
                                        cur.execute(
                                            """
                                            INSERT INTO cei_rvoe_actas (
                                                folio_acta, acuerdo_rvoe, ciclo_escolar, asignatura_modulo,
                                                docente_titular, usuario_estudiante, matricula_oficial,
                                                nombre_estudiante, curp_estudiante, calificacion_num, resultado, emitido_por
                                            )
                                            VALUES (%s, 'RVOE-PREPA-SEC-SON-2026', '2026-2027/C1', %s, 'Evaluación Estandarizada SEP', %s, %s, %s, %s, %s, %s, 'Sistema Examen SEP');
                                            """,
                                            (folio_ex, f"{ex_clave} - {ex_nom} ({tipo_ev})", usuario_actual, al_mat, usuario_actual, al_curp, calif_sep, estatus_final),
                                        )
                                conn.close()

                            st.session_state[exam_active_key] = False
                            registrar_auditoria_rvoe(usuario_actual, rol_actual, "EXAMEN_OFICIAL_FINALIZADO", f"{al_mat} | {ex_clave} ({tipo_ev}) | {aciertos}/{total_q} = {calif_sep:.1f} ({estatus_final})")
                            st.success(f"🎓 Examen finalizado: **{aciertos}/{total_q} aciertos** → Calificación Oficial SEP: **{calif_sep:.1f}** (**{estatus_final}**).")

    with tab_mi_exp:
        st.markdown("#### 📂 Historial Oficial de Actas y Bitácora Auditada (SEC Sonora / SEP)")
        conn = _open_rvoe_conn()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT folio_acta, ciclo_escolar, asignatura_modulo, calificacion_num, resultado,
                       TO_CHAR(fecha_emision AT TIME ZONE 'America/Hermosillo', 'DD/MM/YYYY HH24:MI')
                FROM cei_rvoe_actas
                WHERE LOWER(TRIM(usuario_estudiante)) = LOWER(TRIM(%s))
                ORDER BY id DESC;
                """,
                (usuario_actual.strip(),),
            )
            mis_actas = cur.fetchall()

            cur.execute(
                """
                SELECT accion, detalle, TO_CHAR(created_at AT TIME ZONE 'America/Hermosillo', 'DD/MM/YYYY HH24:MI')
                FROM rvoe_logs_auditoria
                WHERE LOWER(TRIM(usuario_nombre)) = LOWER(TRIM(%s))
                ORDER BY created_at DESC LIMIT 20;
                """,
                (usuario_actual.strip(),),
            )
            mis_logs = cur.fetchall()
        conn.close()

        if mis_actas:
            st.table([
                {"Folio": a[0], "Ciclo": a[1], "Asignatura": a[2], "Calif. SEP": f"{float(a[3]):.1f}", "Resultado": a[4], "Fecha": a[5]}
                for a in mis_actas
            ])
        else:
            st.info("Aún no tienes actas oficiales asentadas en tu historial.")

        with st.expander("🛡️ Ver mi Bitácora Oficial de Trazabilidad (Inspección SEP)"):
            for lg in mis_logs:
                st.write(f"- `{lg[2]}` | **{lg[0]}**: {lg[1]}")
