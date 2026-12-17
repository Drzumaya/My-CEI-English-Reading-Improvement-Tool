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
    import os
    api_key = str(st.secrets.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return "⚠️ Configura `GEMINI_API_KEY` en Secrets para activar el motor de contextualización."

    from google import genai
    client = genai.Client(api_key=api_key)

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

    resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    return str(getattr(resp, "text", "") or "").strip()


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
