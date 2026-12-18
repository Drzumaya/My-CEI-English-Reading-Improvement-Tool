import json
import os
import random
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st

from control_escolar_rvoe import _open_rvoe_pg as _open_rvoe_conn

try:
    from rvoe_control_escolar import registrar_auditoria_rvoe
except Exception:
    def registrar_auditoria_rvoe(usuario: str, rol: str, accion: str, detalle: str = ""):
        pass


def _get_gemini_key_ctx() -> str:
    for k_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        if k_name in st.secrets and not isinstance(st.secrets[k_name], dict):
            v = str(st.secrets[k_name]).strip()
            if v:
                return v
        for _, sec in st.secrets.items():
            if isinstance(sec, dict):
                for sk, sv in sec.items():
                    if str(sk).upper() == k_name and str(sv or "").strip():
                        return str(sv).strip()
        ev = str(os.environ.get(k_name) or "").strip()
        if ev:
            return ev
    return ""


def _llamar_gemini_texto(prompt: str) -> str:
    api_key = _get_gemini_key_ctx()
    if not api_key:
        return ""
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        for mod in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                resp = client.models.generate_content(model=mod, contents=prompt)
                txt = str(getattr(resp, "text", "") or "").strip()
                if txt:
                    return txt
            except Exception:
                continue
    except Exception:
        pass
    return ""


def _generar_leccion_situada_completa(
    clave_uac: str,
    nombre_materia: str,
    titulo_base: str,
    contenido_base: str,
    criterio: str,
    enfoque: str,
) -> tuple[str, str]:
    """Devuelve (titulo_generado, markdown_completo) con Introducción, Cuerpo con ejemplos reales/soluciones y Conclusión."""
    es_ingles = ("ingl" in nombre_materia.lower()) or ("english" in titulo_base.lower())
    regla_idioma = (
        "Redacta el contenido principal en inglés académico/laboral (CEFR B1/B2) e incluye un glosario técnico en español."
        if es_ingles
        else "Redacta en español académico claro, riguroso y motivador para Bachillerato en México (MCCEMS)."
    )

    prompt = (
        f"Eres un Arquitecto Senior de Diseño Instruccional y Didáctica Aplicada (MCCEMS / SEP México).\n"
        f"Asignatura: {clave_uac} — {nombre_materia}\n"
        f"Tema Oficial Base: {titulo_base}\n"
        f"Referencia Base: {contenido_base[:900]}\n"
        f"Criterio de Contextualización: {criterio}\n"
        f"Realidad / Proyecto del Estudiante: {enfoque}\n\n"
        f"Genera una LECCIÓN COMPLETA DE ESTUDIO AUTÓNOMO (aprox. 550–750 palabras) siguiendo estricto rigor científico/académico "
        f"y eliminando sesgos culturales o ejemplos genéricos irrelevantes. Estructura exactamente así:\n"
        f"1. **🎯 Objetivo de Aprendizaje Situado**\n"
        f"2. **🌅 Introducción (Relevancia Actual en {enfoque})**: Explica por qué este tema es vital hoy en ese contexto.\n"
        f"3. **⚙️ Cuerpo de Estudio y Ejemplos Prácticos Resueltos**:\n"
        f"   - Explicación conceptual clara y estructurada.\n"
        f"   - **Ejemplo Práctico Real #1** (situación actual en {enfoque}) con **Solución detallada paso a paso**.\n"
        f"   - **Ejemplo Práctico Real #2** (caso aplicado de mayor análisis) con **Solución detallada paso a paso**.\n"
        f"4. **🧭 Conclusión y Síntesis Transferible**: Resumen ejecutivo de ideas clave y criterio de autoverificación.\n"
        f"{regla_idioma}"
    )

    titulo_gen = f"{titulo_base.split(':', 1)[-1].strip()} aplicado a {enfoque}"
    md_out = _llamar_gemini_texto(prompt)
    if md_out:
        return titulo_gen, md_out

    fallback = (
        f"### 🎯 Objetivo de Aprendizaje Situado\n"
        f"Dominar **{titulo_base}** ({clave_uac} — {nombre_materia}) aplicándolo directamente a **{enfoque}** ({criterio}).\n\n"
        f"### 🌅 Introducción\n"
        f"En el contexto actual de **{enfoque}**, los conceptos de *{titulo_base}* permiten analizar datos reales, "
        f"optimizar recursos y fundamentar decisiones profesionales con rigor metodológico.\n\n"
        f"### ⚙️ Cuerpo de Estudio y Ejemplos Prácticos Resueltos\n"
        f"**Fundamento Teórico:** Toda situación en *{enfoque}* involucra variables observables que pueden modelarse "
        f"mediante los principios de esta progresión.\n\n"
        f"**Ejemplo Práctico Real #1 (Con Solución):**\n"
        f"- *Planteamiento:* En un escenario operativo dentro de **{enfoque}**, se requiere evaluar el impacto de una variación del 15% sobre un indicador base de 200 unidades.\n"
        f"- *Solución paso a paso:* 1) Identificamos el valor base (`200`). 2) Calculamos la variación (`200 × 0.15 = 30`). 3) Obtenemos el resultado ajustado (`230` o `170` según incremento/reducción) e interpretamos su efecto práctico.\n\n"
        f"**Ejemplo Práctico Real #2 (Con Solución):**\n"
        f"- *Planteamiento:* Comparación de dos alternativas de mejora en **{enfoque}** bajo criterios de eficiencia y evidencia verificable.\n"
        f"- *Solución paso a paso:* Se definen criterios objetivos, se contrastan resultados y se selecciona la opción con mayor sustento técnico.\n\n"
        f"### 🧭 Conclusión y Síntesis Transferible\n"
        f"Comprender **{titulo_base}** desde **{enfoque}** transforma la teoría en una herramienta concreta de resolución de problemas."
    )
    return titulo_gen, fallback


def _generar_examen_leccion_json(
    clave_uac: str,
    nombre_materia: str,
    titulo_leccion: str,
    contenido_leccion: str,
    variante_num: int = 1,
) -> list[dict]:
    """Genera 5 preguntas inéditas con retroalimentación diagnóstica, corrección y recomendación."""
    prompt = (
        f"Eres un Especialista en Evaluación Educativa (Taxonomía de Bloom y CENEVAL / MCCEMS).\n"
        f"Genera un examen formativo de exactamente 5 preguntas de opción múltiple (Variante #{variante_num}, preguntas nuevas y distintas) "
        f"basado estrictamente en esta lección:\n"
        f"Materia: {clave_uac} — {nombre_materia}\n"
        f"Lección: {titulo_leccion}\n"
        f"Contenido:\n{contenido_leccion[:2200]}\n\n"
        f"Responde ÚNICAMENTE con un arreglo JSON válido (sin markdown ```) de 5 objetos con estas claves exactas:\n"
        f'[{{"pregunta":"...","opciones":{{"A":"...","B":"...","C":"...","D":"..."}},"correcta":"A",'
        f'"explicacion_correcta":"Por qué la opción correcta es exacta",'
        f'"correccion_sesgo":"Qué error conceptual o sesgo ocurre al elegir distractores",'
        f'"recomendacion":"Recomendación concreta de estudio para reforzar este punto"}}]'
    )
    raw = _llamar_gemini_texto(prompt)
    if raw:
        clean = raw.replace("```json", "").replace("```", "").strip()
        try:
            data = json.loads(clean)
            if isinstance(data, list) and len(data) >= 3:
                return data[:5]
        except Exception:
            pass

    return [
        {
            "pregunta": f"(Variante {variante_num}) ¿Cuál es el propósito principal de contextualizar '{titulo_leccion}'?",
            "opciones": {
                "A": "Memorizar definiciones aisladas sin aplicación",
                "B": "Transferir el fundamento teórico a problemas reales y verificables del entorno",
                "C": "Sustituir el programa oficial de estudios",
                "D": "Evitar el análisis paso a paso",
            },
            "correcta": "B",
            "explicacion_correcta": "El aprendizaje situado conecta el rigor teórico del MCCEMS con situaciones reales.",
            "correccion_sesgo": "Confundir memorización mecánica con comprensión aplicada impide resolver problemas nuevos.",
            "recomendacion": "Repasa los dos ejemplos prácticos resueltos en el Cuerpo de la lección.",
        },
        {
            "pregunta": f"(Variante {variante_num}) En los ejemplos prácticos resueltos de {clave_uac}, ¿qué paso garantiza validez en la solución?",
            "opciones": {
                "A": "Omitir las unidades o variables iniciales",
                "B": "Estimar el resultado sin comprobar el procedimiento",
                "C": "Identificar variables, aplicar el procedimiento paso a paso e interpretar el resultado",
                "D": "Copiar únicamente la conclusión",
            },
            "correcta": "C",
            "explicacion_correcta": "Todo modelo riguroso exige identificar variables, ejecutar el método e interpretar.",
            "correccion_sesgo": "Saltar directamente al resultado sin validar el procedimiento genera errores sistemáticos.",
            "recomendacion": "Verifica siempre cada paso intermedio antes de redactar tu conclusión.",
        },
        {
            "pregunta": f"(Variante {variante_num}) ¿Qué elemento de la lección sintetiza las ideas clave para transferirlas a tu proyecto?",
            "opciones": {
                "A": "La Conclusión y Síntesis Transferible",
                "B": "El número de folio",
                "C": "El encabezado institucional",
                "D": "El menú de navegación",
            },
            "correcta": "A",
            "explicacion_correcta": "La conclusión integra los conceptos fundamentales listos para aplicarse en tu entregable.",
            "correccion_sesgo": "Subestimar la síntesis final dificulta articular argumentos sólidos.",
            "recomendacion": "Utiliza los puntos de la conclusión como guía para tu resumen analítico.",
        },
    ]


def render_vista_enfocada_contextualizacion(usuario_actual: str, rol_actual: str, al_mat: str) -> bool:
    """Si la vista enfocada de lección contextualizada está activa, la renderiza y devuelve True."""
    if st.session_state.get("rvoe_vista_enfocada") != "CONTEXTUALIZACION":
        return False

    folio_act = str(st.session_state.get("rvoe_ctx_folio_activo") or "").strip()
    if not folio_act:
        st.session_state["rvoe_vista_enfocada"] = None
        return False

    if st.button("⬅️ Volver a Pantalla Principal del Campus", type="primary", width="stretch", key="btn_volver_campus_ctx"):
        st.session_state["rvoe_vista_enfocada"] = None
        st.rerun()

    conn = _open_rvoe_conn()
    rec = None
    if conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT folio, clave_uac, nombre_materia, titulo_leccion, contenido_markdown,
                           examen_json, intentos_count, ultima_calificacion, mejor_calificacion
                    FROM rvoe_lecciones_contextualizadas
                    WHERE folio = %s
                    LIMIT 1;
                    """,
                    (folio_act,),
                )
                rec = cur.fetchone()
        finally:
            conn.close()

    if not rec:
        st.warning("No se encontró la lección solicitada.")
        return True

    folio, clave_uac, nom_mat, tit_lec, md_lec, ex_json, intentos, ult_cal, mej_cal = rec
    preguntas = ex_json if isinstance(ex_json, list) else []

    st.markdown(f"### 🌍 {tit_lec}")
    c_m1, c_m2, c_m3, c_m4 = st.columns(4)
    c_m1.metric("🆔 Folio Lección", folio)
    c_m2.metric("📘 Asignatura", clave_uac)
    c_m3.metric("🏆 Mejor Calif. (Boletín)", f"{float(mej_cal or 0.0):.1f} / 10.0")
    c_m4.metric("🔄 Intentos Realizados", f"{int(intentos or 0)}")

    with st.container(height=450, border=True):
        st.markdown(md_lec)

    st.divider()
    c_btn1, c_btn2 = st.columns(2)
    with c_btn1:
        lbl_gen_ex = "📝 Generar Examen de la Lección" if not preguntas else "🔄 Generar Nuevo Examen (Variante Inédita)"
        if st.button(lbl_gen_ex, type="primary", width="stretch", key=f"btn_gen_ex_ctx_{folio}"):
            nueva_var = int(intentos or 0) + 1
            with st.spinner("Diseñando examen formativo inédito con reactivos diagnósticos..."):
                nuevas_pregs = _generar_examen_leccion_json(clave_uac, nom_mat, tit_lec, md_lec, variante_num=nueva_var)
                conn_u = _open_rvoe_conn()
                if conn_u:
                    try:
                        with conn_u:
                            with conn_u.cursor() as cur:
                                cur.execute(
                                    """
                                    UPDATE rvoe_lecciones_contextualizadas
                                    SET examen_json = %s::jsonb, updated_at = NOW()
                                    WHERE folio = %s;
                                    """,
                                    (json.dumps(nuevas_pregs, ensure_ascii=False), folio),
                                )
                    finally:
                        conn_u.close()
            st.session_state[f"ctx_eval_res_{folio}"] = None
            st.rerun()

    if preguntas:
        st.markdown("#### 📝 Evaluación Formativa de la Lección")
        with st.form(f"form_eval_ctx_{folio}"):
            respuestas_usr = {}
            for idx, q in enumerate(preguntas, start=1):
                st.markdown(f"**{idx}. {q.get('pregunta', '')}**")
                ops = q.get("opciones") or {}
                lista_ops = [f"{k}) {ops[k]}" for k in ("A", "B", "C", "D") if k in ops]
                sel = st.radio("Selecciona tu respuesta:", lista_ops, index=None, key=f"rad_ctx_{folio}_{intentos}_{idx}")
                respuestas_usr[idx] = sel[0] if sel else ""

            if st.form_submit_button("✅ Evaluar Examen", type="primary", width="stretch"):
                aciertos = 0
                detalle_eval = []
                for idx, q in enumerate(preguntas, start=1):
                    r_usr = respuestas_usr.get(idx, "")
                    r_ok = str(q.get("correcta") or "A").strip().upper()
                    es_ok = (r_usr == r_ok)
                    if es_ok:
                        aciertos += 1
                    ops = q.get("opciones") or {}
                    detalle_eval.append({
                        "num": idx,
                        "pregunta": q.get("pregunta", ""),
                        "es_ok": es_ok,
                        "elegida": f"{r_usr}) {ops.get(r_usr, 'Sin responder')}" if r_usr else "Sin responder",
                        "correcta": f"{r_ok}) {ops.get(r_ok, '')}",
                        "explicacion": q.get("explicacion_correcta", ""),
                        "correccion": q.get("correccion_sesgo", ""),
                        "recomendacion": q.get("recomendacion", ""),
                    })

                calif_actual = round(max(5.0, (aciertos / max(1, len(preguntas))) * 10.0), 1)
                mejor_nueva = max(float(mej_cal or 0.0), calif_actual)

                conn_s = _open_rvoe_conn()
                if conn_s:
                    try:
                        with conn_s:
                            with conn_s.cursor() as cur:
                                cur.execute(
                                    """
                                    UPDATE rvoe_lecciones_contextualizadas
                                    SET intentos_count = intentos_count + 1,
                                        ultima_calificacion = %s,
                                        mejor_calificacion = GREATEST(COALESCE(mejor_calificacion, 0.0), %s),
                                        updated_at = NOW()
                                    WHERE folio = %s;
                                    """,
                                    (calif_actual, calif_actual, folio),
                                )
                    finally:
                        conn_s.close()

                st.session_state[f"ctx_eval_res_{folio}"] = {
                    "aciertos": aciertos,
                    "total": len(preguntas),
                    "calif": calif_actual,
                    "mejor": mejor_nueva,
                    "detalle": detalle_eval,
                }
                registrar_auditoria_rvoe(
                    usuario_actual,
                    rol_actual,
                    "EVALUACION_LECCION_CONTEXTUALIZADA",
                    f"{al_mat} | Folio {folio} | Calif: {calif_actual:.1f} (Mejor: {mejor_nueva:.1f})",
                )
                st.rerun()

    res_eval = st.session_state.get(f"ctx_eval_res_{folio}")
    if res_eval:
        st.success(
            f"🎯 **Resultado de la Evaluación:** `{res_eval['aciertos']}/{res_eval['total']}` aciertos  •  "
            f"**Calificación de este intento:** **`{res_eval['calif']:.1f} / 10.0`**  •  "
            f"**Calificación Más Alta Registrada para Boletín:** **`{res_eval['mejor']:.1f} / 10.0`**"
        )
        with st.container(height=420, border=True):
            st.markdown("#### 📋 Retroalimentación Diagnóstica, Correcciones y Recomendaciones")
            for d in res_eval["detalle"]:
                icono = "✅" if d["es_ok"] else "❌"
                st.markdown(f"**{icono} Reactivo {d['num']}: {d['pregunta']}**")
                st.markdown(f"- **Tu respuesta:** `{d['elegida']}`")
                st.markdown(f"- **✅ Respuesta Correcta:** `{d['correcta']}`")
                st.markdown(f"- **🔍 Observación Académica:** {d['explicacion']}")
                if not d["es_ok"]:
                    st.markdown(f"- **🛠️ Corrección de Sesgo / Error:** {d['correccion']}")
                st.markdown(f"- **💡 Recomendación de Estudio:** {d['recomendacion']}")
                st.divider()

    return True


def render_widget_contextualizacion_y_folio(
    usuario_actual: str,
    rol_actual: str,
    al_mat: str,
    lec_id: int,
    num_p: int,
    clave_uac: str,
    nom_mat: str,
    tit_l: str,
    lect_txt: str,
) -> float:
    """Exige las 2 lecciones situadas (Local/Comunitaria + Nacional/Internacional), busca por folio y calcula puntaje (2.00 pts)."""
    st.markdown("##### 🌍 Lecciones Contextualizadas Obligatorias: Local + Nacional/Internacional (20% = 2.00 pts)")
    with st.container(border=True):
        conn_l = _open_rvoe_conn()
        historial_ctx = []
        if conn_l:
            try:
                with conn_l:
                    with conn_l.cursor() as cur:
                        cur.execute(
                            """
                            CREATE TABLE IF NOT EXISTS rvoe_lecciones_contextualizadas (
                                id SERIAL PRIMARY KEY,
                                folio TEXT UNIQUE NOT NULL,
                                usuario_estudiante TEXT NOT NULL,
                                clave_uac TEXT NOT NULL,
                                nombre_materia TEXT NOT NULL,
                                leccion_base_id INTEGER,
                                ambito_situado TEXT DEFAULT 'LOCAL_COMUNITARIO',
                                criterio_contexto TEXT DEFAULT '',
                                enfoque_usuario TEXT DEFAULT '',
                                titulo_leccion TEXT NOT NULL,
                                contenido_markdown TEXT NOT NULL,
                                examen_json JSONB DEFAULT '[]'::jsonb,
                                intentos_count INTEGER DEFAULT 0,
                                ultima_calificacion NUMERIC(4,2) DEFAULT 0.0,
                                mejor_calificacion NUMERIC(4,2) DEFAULT 0.0,
                                created_at TIMESTAMPTZ DEFAULT NOW(),
                                updated_at TIMESTAMPTZ DEFAULT NOW()
                            );
                            """
                        )
                        cur.execute(
                            """
                            ALTER TABLE rvoe_lecciones_contextualizadas
                            ADD COLUMN IF NOT EXISTS ambito_situado TEXT DEFAULT 'LOCAL_COMUNITARIO';
                            """
                        )
                        cur.execute(
                            """
                            SELECT folio, titulo_leccion, mejor_calificacion, clave_uac,
                                   COALESCE(ambito_situado, 'LOCAL_COMUNITARIO')
                            FROM rvoe_lecciones_contextualizadas
                            WHERE LOWER(TRIM(usuario_estudiante)) = LOWER(TRIM(%s))
                            ORDER BY updated_at DESC
                            LIMIT 50;
                            """,
                            (usuario_actual.strip(),),
                        )
                        historial_ctx = cur.fetchall()
            except Exception:
                pass
            finally:
                conn_l.close()

        # Verificar avance de los 2 enfoques obligatorios para esta asignatura
        tiene_loc = any(h[3] == clave_uac and h[4] == "LOCAL_COMUNITARIO" for h in historial_ctx)
        tiene_int = any(h[3] == clave_uac and h[4] == "NACIONAL_INTERNACIONAL" for h in historial_ctx)
        completados_2 = int(tiene_loc) + int(tiene_int)

        c_st1, c_st2 = st.columns(2)
        c_st1.caption(f"{'✅' if tiene_loc else '⏳'} **1. Enfoque Local / Comunitario**")
        c_st2.caption(f"{'✅' if tiene_int else '⏳'} **2. Enfoque Nacional / Internacional**")

        # 1. Buscador / Menú desplegable de lecciones previamente generadas por Folio
        if historial_ctx:
            c_bus1, c_bus2 = st.columns([2.2, 1.0])
            opciones_folio = {
                f"🆔 {h[0]} | {'🏘️ Local' if h[4] == 'LOCAL_COMUNITARIO' else '🌎 Nac/Int'} | {h[3]} — {str(h[1])[:36]} (Mejor: {float(h[2] or 0.0):.1f}/10)": h[0]
                for h in historial_ctx
            }
            sel_folio_lbl = c_bus1.selectbox(
                "🔎 Buscar o reabrir lección por Folio:",
                list(opciones_folio.keys()),
                key=f"ctx_mod_sb_folio_{lec_id}",
            )
            if c_bus2.button("📂 Abrir Lección", type="secondary", width="stretch", key=f"ctx_mod_open_folio_{lec_id}"):
                st.session_state["rvoe_ctx_folio_activo"] = opciones_folio[sel_folio_lbl]
                st.session_state["rvoe_vista_enfocada"] = "CONTEXTUALIZACION"
                st.rerun()

        # 2. Generador de lección contextualizada (Local/Comunitario vs Nacional/Internacional)
        c_ctx1, c_ctx2 = st.columns([1.2, 1.5])
        criterio_ctx = c_ctx1.selectbox(
            "Enfoque obligatorio de la lección:",
            [
                "🏘️ 1. Local / Comunitario (Obligatorio)",
                "🌎 2. Nacional o Internacional (Obligatorio)",
            ],
            index=0 if not tiene_loc else 1,
            key=f"ctx_mod_crit_{lec_id}",
        )
        ambito_code = "LOCAL_COMUNITARIO" if "1. Local" in criterio_ctx else "NACIONAL_INTERNACIONAL"
        detalle_ctx = c_ctx2.text_input(
            "Define tu contexto específico:",
            value="Agua Prieta, Sonora (Comunidad y Frontera Norte)" if ambito_code == "LOCAL_COMUNITARIO" else "México y Comercio Internacional",
            key=f"ctx_mod_det_{lec_id}",
        )

        if st.button("✨ Generar Caso Contextualizado a mi Realidad", type="primary", width="stretch", key=f"ctx_mod_btn_gen_{lec_id}"):
            if not detalle_ctx.strip():
                st.warning("Escribe un contexto específico para generar tu lección.")
            else:
                ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
                tag_amb = "LOC" if ambito_code == "LOCAL_COMUNITARIO" else "INT"
                folio_nuevo = f"CTX-{tag_amb}-{clave_uac.replace('-', '')}-{ahora_son.strftime('%Y%m%d')}-{random.randint(1000, 9999)}"
                with st.spinner("Generando lección completa (Introducción, Cuerpo con ejemplos reales y Conclusión)..."):
                    tit_gen, md_gen = _generar_leccion_situada_completa(
                        clave_uac=clave_uac,
                        nombre_materia=nom_mat,
                        titulo_base=tit_l,
                        contenido_base=lect_txt,
                        criterio=criterio_ctx,
                        enfoque=detalle_ctx.strip(),
                    )
                    conn_i = _open_rvoe_conn()
                    if conn_i:
                        try:
                            with conn_i:
                                with conn_i.cursor() as cur:
                                    cur.execute(
                                        """
                                        INSERT INTO rvoe_lecciones_contextualizadas (
                                            folio, usuario_estudiante, clave_uac, nombre_materia,
                                            leccion_base_id, ambito_situado, criterio_contexto, enfoque_usuario,
                                            titulo_leccion, contenido_markdown
                                        )
                                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
                                        """,
                                        (
                                            folio_nuevo, usuario_actual.strip(), clave_uac, nom_mat,
                                            lec_id, ambito_code, criterio_ctx, detalle_ctx.strip(), tit_gen, md_gen,
                                        ),
                                    )
                        finally:
                            conn_i.close()

                st.session_state[f"ctx_out_{lec_id}"] = folio_nuevo
                st.session_state["rvoe_ctx_folio_activo"] = folio_nuevo
                st.session_state["rvoe_vista_enfocada"] = "CONTEXTUALIZACION"
                registrar_auditoria_rvoe(
                    usuario_actual,
                    rol_actual,
                    "LECCION_CONTEXTUALIZADA_GENERADA",
                    f"{al_mat} | Folio {folio_nuevo} ({ambito_code}) | {clave_uac} Prog.{num_p}",
                )
                st.rerun()

        nota_ctx_20 = round((completados_2 / 2.0) * 2.00, 2)
        st.progress(
            int((completados_2 / 2.0) * 100),
            text=f"Lecciones situadas completadas ({completados_2}/2): {nota_ctx_20:.2f} / 2.00 pts (20%)",
        )
        return nota_ctx_20
