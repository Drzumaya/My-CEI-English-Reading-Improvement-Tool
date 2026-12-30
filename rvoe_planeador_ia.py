import io
import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

try:
    from control_escolar_rvoe import _open_rvoe_pg
except Exception:
    import psycopg
    def _open_rvoe_pg():
        db_url = str(st.secrets.get("DATABASE_URL") or st.secrets.get("POSTGRES_URL") or "").strip()
        return psycopg.connect(db_url, connect_timeout=10, prepare_threshold=None) if db_url else None

try:
    from modules.rvoe_control_escolar import registrar_auditoria_rvoe
except Exception:
    def registrar_auditoria_rvoe(usuario: str, rol: str, accion: str, detalle: str = ""):
        pass

def _llamar_ia_mccems(prompt: str) -> str:
    import os
    api_key = ""
    for k_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        if k_name in st.secrets and not isinstance(st.secrets[k_name], dict):
            api_key = str(st.secrets[k_name]).strip()
            if api_key:
                break
        for _, sec in st.secrets.items():
            if isinstance(sec, dict):
                for sk, sv in sec.items():
                    if str(sk).upper() == k_name and str(sv or "").strip():
                        api_key = str(sv).strip()
                        break
        if not api_key:
            api_key = str(os.environ.get(k_name) or "").strip()
        if api_key:
            break

    if not api_key:
        raise RuntimeError("Falta GEMINI_API_KEY en Secrets.")

    from google import genai
    client = genai.Client(api_key=api_key)
    last_err = None
    for mod in ("gemini-3.5-flash-lite", "gemini-2.0-flash"):
        try:
            resp = client.models.generate_content(model=mod, contents=prompt)
            txt = str(getattr(resp, "text", "") or "").strip()
            if txt:
                return txt
        except Exception as e_m:
            last_err = e_m
            continue
    raise RuntimeError(f"No se pudo conectar con Gemini: {last_err}")


def _generar_pdf_planeacion_mensual(plan: dict, materia: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=letter,
        leftMargin=0.55 * inch, rightMargin=0.55 * inch,
        topMargin=0.5 * inch, bottomMargin=0.5 * inch,
    )
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("PTitle", parent=styles["Heading1"], fontSize=12.5, textColor=colors.HexColor("#0F2240"), alignment=1, spaceAfter=2)
    sub_st = ParagraphStyle("PSub", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#334155"), alignment=1, spaceAfter=8)
    cell_st = ParagraphStyle("PCell", parent=styles["Normal"], fontSize=8.5, leading=11)
    hdr_st = ParagraphStyle("PHdr", parent=styles["Heading3"], fontSize=9.5, textColor=colors.HexColor("#0F2240"), spaceBefore=6, spaceAfter=3)

    now_son = datetime.now(ZoneInfo("America/Hermosillo")).strftime("%d/%m/%Y %H:%M hrs")
    story = [
        Paragraph("CAREER ENGLISH INSTITUTE — BACHILLERATO GENERAL EN LÍNEA", title_st),
        Paragraph("PLANEACIÓN DIDÁCTICA MENSUAL (MCCEMS / ACUERDO 450 SEP — PLAN CUATRIMESTRAL 2 AÑOS)", sub_st),
    ]

    meta_rows = [
        [Paragraph(f"<b>UAC / Materia:</b> {materia.get('clave_uac','')} — {materia.get('nombre_materia','')}", cell_st), Paragraph(f"<b>Cuatrimestre / Mes:</b> {materia.get('cuatrimestre',1)}° Cuat. • Mes {plan.get('mes_numero',1)} de 4", cell_st)],
        [Paragraph(f"<b>Campo Disciplinar:</b> {materia.get('campo_disciplinar','')}", cell_st), Paragraph(f"<b>Ciclo Cuatrimestral:</b> {plan.get('ciclo_cuatrimestral','2026-2027/C1')}", cell_st)],
        [Paragraph(f"<b>Horas MD / EI:</b> {materia.get('horas_md',16)}h Docente / {materia.get('horas_ei',48)}h Indep.", cell_st), Paragraph(f"<b>Créditos UAC:</b> {materia.get('creditos',8)} cr.", cell_st)],
        [Paragraph(f"<b>Docente Titular:</b> {plan.get('docente_autor','')}", cell_st), Paragraph(f"<b>Cédula Profesional:</b> {plan.get('cedula_docente') or 'En trámite'} | {now_son}", cell_st)],
    ]
    t_meta = Table(meta_rows, colWidths=[3.85 * inch, 3.45 * inch])
    t_meta.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#0F2240")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([t_meta, Spacer(1, 8)])

    secciones = [
        ("1. Progresiones de Aprendizaje DGB (4 Semanas del Mes)", plan.get("progresiones_mes", "")),
        ("2. Metas de Aprendizaje y Transversalidad MCCEMS", f"{plan.get('metas_aprendizaje','')}\nTransversalidad: {plan.get('transversalidad','')}"),
        ("3. Estrategia de Mediación Docente (Horas MD — ZUMI y Retroalimentación)", plan.get("estrategia_md", "")),
        ("4. Estrategia de Estudio Independiente (Horas EI — Plataforma IA, PhET y Entregables)", plan.get("estrategia_ei", "")),
        ("5. Instrumentos de Evaluación Formativa y Sumativa (Escala 5.0–10.0)", plan.get("instrumentos_evaluacion", "")),
        ("6. Referencias Bibliográficas y Recursos Digitales (APA 7)", plan.get("bibliografia_apa7", "")),
    ]
    for tit_s, body_s in secciones:
        story.append(Paragraph(tit_s, hdr_st))
        story.append(Paragraph(str(body_s or "").replace("\n", "<br/>"), cell_st))

    story.extend([
        Spacer(1, 24),
        Paragraph(
            f"_____________________________________________<br/><b>{plan.get('docente_autor','')}</b><br/>"
            f"Docente Titular • Cédula Profesional: {plan.get('cedula_docente') or 'En trámite'}<br/>Career English Institute • Agua Prieta, Sonora",
            ParagraphStyle("PFoot", parent=styles["Normal"], fontSize=8, alignment=1, textColor=colors.HexColor("#475569")),
        ),
    ])
    doc.build(story)
    return buf.getvalue()

CATALOGO_PROGRESIONES_DGB = {
    "MAT-101": [
        "Progresión 1: Toma de decisiones mediante conteo, razones, proporciones y porcentajes en contextos reales.",
        "Progresión 2: Magnitudes variables, constantes y modelado aritmético de fenómenos cotidianos.",
        "Progresión 3: Variación proporcional directa e inversa aplicada a finanzas personales y comercio.",
        "Progresión 4: Sucesiones, patrones numéricos y pensamiento variacional básico.",
        "Progresión 5: Lenguaje algebraico y traducción de problemas reales a expresiones simbólicas.",
        "Progresión 6: Operaciones con polinomios y simplificación algebraica con sentido.",
        "Progresión 7: Ecuaciones lineales de una variable y resolución de problemas aplicados.",
        "Progresión 8: Sistemas de ecuaciones lineales 2x2: métodos gráficos y algebraicos.",
        "Progresión 9: Desigualdades lineales e interpretación de intervalos de solución.",
        "Progresión 10: Introducción al plano cartesiano, pendiente y ecuación de la recta.",
        "Progresión 11: Interpretación de gráficas lineales en economía, física y estadística.",
        "Progresión 12: Medidas de tendencia central (media, mediana, moda) en conjuntos de datos.",
        "Progresión 13: Medidas de dispersión (rango, varianza y desviación estándar).",
        "Progresión 14: Probabilidad clásica, eventos simples y compuestos en la toma de decisiones.",
        "Progresión 15: Tablas de frecuencia, histogramas y análisis crítico de información estadística.",
        "Progresión 16: Proyecto integrador de modelado matemático y análisis de datos comunitarios.",
    ],
    "CIE-101": [
        "Progresión 1: La materia: propiedades físicas y químicas, y su relación con la energía cinética.",
        "Progresión 2: Estados de agregación de la materia y cambios de fase por temperatura y presión.",
        "Progresión 3: Sustancias puras (elementos y compuestos) frente a mezclas homogéneas y heterogéneas.",
        "Progresión 4: Métodos físicos de separación de mezclas aplicados a la industria y el ambiente.",
        "Progresión 5: Estructura atómica: partículas subatómicas, número atómico e isótopos.",
        "Progresión 6: Organización de la Tabla Periódica y propiedades periódicas de los elementos.",
        "Progresión 7: Enlaces químicos (iónico, covalente y metálico) y propiedades de los materiales.",
        "Progresión 8: Nomenclatura química básica de compuestos inorgánicos de uso cotidiano.",
        "Progresión 9: Reacciones químicas, ecuaciones balanceadas y Ley de Conservación de la Materia.",
        "Progresión 10: Tipos de reacciones químicas (síntesis, descomposición, sustitución y combustión).",
        "Progresión 11: Estequiometría básica: concepto de mol y masa molar.",
        "Progresión 12: Energía en las reacciones químicas: procesos exotérmicos y endotérmicos.",
        "Progresión 13: Velocidad de reacción y factores que la modifican (temperatura, catalizadores).",
        "Progresión 14: Ácidos, bases, escala de pH y neutralización en sistemas biológicos e industriales.",
        "Progresión 15: Impacto ambiental de materiales sintéticos, polímeros y química verde.",
        "Progresión 16: Proyecto experimental de laboratorio virtual sobre transformación de la materia.",
    ],
    "HUM-101": [
        "Progresión 1: Cuestionamiento filosófico: ¿por qué es importante examinar nuestras creencias y decisiones?",
        "Progresión 2: Origen y sentido de las humanidades: razón, mito, logos y pensamiento crítico.",
        "Progresión 3: El cuidado de sí mismo y el autoconocimiento frente a los condicionamientos sociales.",
        "Progresión 4: Ética, moral y libertad: responsabilidad individual en la vida cotidiana.",
        "Progresión 5: Argumentación racional: estructura de premisas, conclusiones y validez lógica.",
        "Progresión 6: Detección de falacias argumentativas y sesgos cognitivos en medios digitales.",
        "Progresión 7: Dignidad humana, derechos fundamentales y justicia social.",
        "Progresión 8: Alteridad y empatía: convivencia democrática e interculturalidad.",
        "Progresión 9: Poder, autoridad y legitimidad en las instituciones sociales.",
        "Progresión 10: Trabajo, alienación y realización humana en la sociedad contemporánea.",
        "Progresión 11: Ciencia, tecnología y dilemas bioéticos / inteligencia artificial.",
        "Progresión 12: Relación ser humano–naturaleza: ética ambiental y sustentabilidad.",
        "Progresión 13: Estética, arte y sensibilidad como formas de comprensión de la realidad.",
        "Progresión 14: Construcción de proyecto de vida y ciudadanía activa.",
        "Progresión 15: Diálogo deliberativo y resolución pacífica de conflictos comunitarios.",
        "Progresión 16: Ensayo argumentativo integrador sobre un dilema ético actual.",
    ],
    "ING-101": [
        "Progression 1: Verb To Be, Personal Pronouns, and Formal Workplace Introductions.",
        "Progression 2: Possessive Adjectives, Articles (a/an/the), and Office/Academic Vocabulary.",
        "Progression 3: Present Simple (Affirmative/Negative) for Daily & Professional Routines.",
        "Progression 4: Present Simple Questions (Wh- words) and Scheduling Meetings.",
        "Progression 5: Adverbs of Frequency and Time Expressions in Workplace Communication.",
        "Progression 6: There is / There are and Prepositions of Place for Facilities & Logistics.",
        "Progression 7: Countable and Uncountable Nouns (some, any, much, many) in Inventory & Budgets.",
        "Progression 8: Modal Verb Can / Can't for Skills, Abilities, and Permissions.",
        "Progression 9: Present Continuous for Ongoing Actions and Project Status Updates.",
        "Progression 10: Contrast between Present Simple and Present Continuous in Business Contexts.",
        "Progression 11: Imperatives and Polite Requests (Could you / Would you) in Customer Service.",
        "Progression 12: Object Pronouns and Functional Dialogues on the Phone / Video Calls.",
        "Progression 13: Comparatives and Superlatives for Product & Service Evaluation.",
        "Progression 14: Past Simple of Verb To Be (was/were) and Past Time Markers.",
        "Progression 15: Past Simple Regular and Irregular Verbs for Reporting Past Events.",
        "Progression 16: Integrated Bilingual Presentation: Professional Profile & Workplace Simulation.",
    ],
}

def _obtener_progresiones_oficiales_dgb(clave_uac: str, campo_disciplinar: str, mes_num: int) -> list[str]:
    """Devuelve exactamente las 4 progresiones oficiales SEP/DGB del mes seleccionado (1 a 4)."""
    c_clean = str(clave_uac or "").strip().upper()
    lista_16 = CATALOGO_PROGRESIONES_DGB.get(c_clean)

    if not lista_16:
        campo_low = str(campo_disciplinar or "").lower()
        if "matem" in campo_low:
            lista_16 = CATALOGO_PROGRESIONES_DGB["MAT-101"]
        elif "ciencia" in campo_low or "quím" in campo_low or "fís" in campo_low:
            lista_16 = CATALOGO_PROGRESIONES_DGB["CIE-101"]
        elif "ingl" in campo_low or "laboral" in campo_low:
            lista_16 = CATALOGO_PROGRESIONES_DGB["ING-101"]
        else:
            lista_16 = CATALOGO_PROGRESIONES_DGB["HUM-101"]

    idx_ini = max(0, (int(mes_num) - 1) * 4)
    return lista_16[idx_ini : idx_ini + 4]



    # Filtrar únicamente las materias asignadas al docente (o todas si es Inspector/Admin sin filtro)
    conn_m = _open_rvoe_pg()
    materias = []
    if conn_m:
        try:
            with conn_m.cursor() as cur:
                cur.execute("SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = 'rvoe_docente_asignaciones');")
                tiene_tabla_asig = bool(cur.fetchone()[0])
                if tiene_tabla_asig and usuario_actual.strip().lower() != "inspector_sep":
                    cur.execute(
                        """
                        SELECT m.id, m.clave_uac, m.nombre_materia, m.cuatrimestre, m.campo_disciplinar,
                               m.tipo_entregable, m.creditos, COALESCE(m.horas_md, 16), COALESCE(m.horas_ei, 48)
                        FROM rvoe_materias m
                        JOIN rvoe_docente_asignaciones a ON a.materia_id = m.id
                        WHERE m.activa = TRUE AND a.activa = TRUE
                          AND LOWER(TRIM(a.usuario_docente)) = LOWER(TRIM(%s))
                        ORDER BY m.cuatrimestre ASC, m.clave_uac ASC;
                        """,
                        (usuario_actual.strip(),),
                    )
                    materias = cur.fetchall()

                if not materias:
                    cur.execute(
                        """
                        SELECT id, clave_uac, nombre_materia, cuatrimestre, campo_disciplinar,
                               tipo_entregable, creditos, COALESCE(horas_md, 16), COALESCE(horas_ei, 48)
                        FROM rvoe_materias
                        WHERE activa = TRUE
                        ORDER BY cuatrimestre ASC, clave_uac ASC;
                        """
                    )
                    materias = cur.fetchall()
        finally:
            conn_m.close()

    if not materias:
        st.info("ℹ️ Aún no hay materias asignadas. Actívalas en la pestaña **1. Cédula Profesional y Carga de Materias**.")
        return

    mapa_mat = {f"{m[3]}° Periodo | {m[1]} — {m[2]} ({m[4]})": m for m in materias}
    c_sel1, c_sel2 = st.columns([2.4, 1.0])
    sel_m_lbl = c_sel1.selectbox("📘 Tu Carga de Materias Asignadas:", list(mapa_mat.keys()), key=f"plan_sel_mat_{es_docente}")
    if c_sel2.button("📂 Abrir Materia", type="primary", width="stretch", key="btn_abrir_materia_plan"):
        st.session_state["rvoe_materia_abierta_id"] = mapa_mat[sel_m_lbl][0]

    mat_id, clave_uac, nom_mat, cuat_m, campo_m, tipo_ent, cred_m, h_md, h_ei = mapa_mat[sel_m_lbl]
    if st.session_state.get("rvoe_materia_abierta_id") != mat_id:
        st.info("👆 Selecciona una de tus materias asignadas y pulsa **📂 Abrir Materia** para desplegar sus **Progresiones Oficiales DGB/SEP**, su **Planeación Semanal** y su **Master Class**.")
        return

    # Una vez abierta la materia, desplegar las 16 Progresiones Oficiales DGB/SEP
    todas_progs_16 = []
    for mes_i in (1, 2, 3, 4):
        todas_progs_16.extend(_obtener_progresiones_oficiales_dgb(clave_uac, campo_m, mes_i))

    st.success(f"📖 **Materia Abierta:** `{clave_uac}` — **{nom_mat}** ({cuat_m}° Periodo • {campo_m})")
    prog_elegida = st.selectbox(
        "🎯 Selecciona la Progresión Oficial DGB / SEP a impartir:",
        options=todas_progs_16,
        key=f"sel_prog_masterclass_{mat_id}",
    )
    num_prog_sel = todas_progs_16.index(prog_elegida) + 1
    enfasis_local = st.text_input(
        "🌍 Contexto o enfoque aplicado para esta sesión (Opcional):",
        value="Agua Prieta, Sonora y entorno productivo fronterizo",
        key=f"enf_mc_{mat_id}_{num_prog_sel}",
    )

    if st.button("🚀 Generar Planeación Semanal + Master Class Guía del Docente", type="primary", width="stretch", key=f"btn_gen_mc_{mat_id}_{num_prog_sel}"):
        with st.spinner("Diseñando Planeación Semanal MCCEMS y Master Class magistral..."):
            prompt_dual = (
                f"Eres un Arquitecto Curricular de la SEP México (MCCEMS / Acuerdo 450) y Formador de Docentes de Élite.\n"
                f"Asignatura: {clave_uac} — {nom_mat} ({cuat_m}° Periodo, Campo: {campo_m})\n"
                f"Semana {num_prog_sel} de 16 | {prog_elegida}\n"
                f"Contexto aplicado: {enfasis_local}\n\n"
                f"Responde ÚNICAMENTE en JSON válido con dos claves exactas:\n"
                f"1. 'planeacion_semanal': Texto estructurado en Markdown con: Meta de Aprendizaje DGB, Transversalidad, "
                f"Secuencia Didáctica (Apertura 15 min, Desarrollo 50 min, Cierre 25 min), Estrategia Mediación Docente ZUMI (20% horas), "
                f"Estrategia Estudio Independiente (80% horas) e Instrumento de Evaluación (Rúbrica SEP 5.0–10.0).\n"
                f"2. 'master_class': Guion magistral completo para el docente con: Gancho inicial (Hook), Explicación conceptual profunda, "
                f"2 Ejemplos prácticos reales resueltos paso a paso en pizarrón/ZUMI, 4 Preguntas detonadoras de pensamiento crítico "
                f"para evaluar la defensa oral del estudiante y Errores/sesgos frecuentes a corregir."
            )
            try:
                raw_dual = _llamar_ia_mccems(prompt_dual).replace("```json", "").replace("```", "").strip()
                st.session_state[f"mc_pack_{mat_id}_{num_prog_sel}"] = json.loads(raw_dual)
            except Exception as e_mc:
                st.error(f"Error al generar con IA: {e_mc}")

    pack_actual = st.session_state.get(f"mc_pack_{mat_id}_{num_prog_sel}")
    if pack_actual:
        col_plan, col_mc = st.columns([1.0, 1.15], gap="medium")
        with col_plan:
            st.markdown("#### 📋 1. Planeación Semanal Oficial (MCCEMS / SEP)")
            with st.container(height=500, border=True):
                st.markdown(pack_actual.get("planeacion_semanal", ""))
        with col_mc:
            st.markdown("#### 🎓 2. Master Class — Guía Magistral del Docente")
            with st.container(height=500, border=True):
                st.markdown(pack_actual.get("master_class", ""))
