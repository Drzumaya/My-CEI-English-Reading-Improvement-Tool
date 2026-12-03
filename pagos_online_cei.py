# ==============================================================================
# pagos_online_cei.py — MOTOR FINANCIERO DE PAGOS EN LÍNEA Y CONCILIACIÓN CEI
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# Stripe Checkout (Tarjeta / SPEI / OXXO) + Conciliación SHA-256 + Afiliados
# ==============================================================================
import hashlib
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

try:
    import psycopg
except Exception:
    psycopg = None


def _open_fin_pg():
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
            c_str = db_url if "sslmode=" in db_url else (f"{db_url}&sslmode=require" if "?" in db_url else f"{db_url}?sslmode=require")
            return psycopg.connect(c_str, connect_timeout=8)
        except Exception:
            try:
                return psycopg.connect(db_url, connect_timeout=8)
            except Exception:
                continue
    return None


def _get_stripe_secret_key() -> str:
    """Obtiene STRIPE_SECRET_KEY desde st.secrets o variables de entorno sin exponerla en UI."""
    for k_name in ("STRIPE_SECRET_KEY", "stripe_secret_key", "STRIPE_API_KEY"):
        try:
            val = str(st.secrets.get(k_name) or "").strip()
            if val.startswith("sk_"):
                return val
        except Exception:
            pass
        env_v = str(os.environ.get(k_name) or "").strip()
        if env_v.startswith("sk_"):
            return env_v
    return ""


def _get_base_app_url() -> str:
    try:
        u = str(st.secrets.get("APP_BASE_URL") or "").strip().rstrip("/")
        if u.startswith("http"):
            return u
    except Exception:
        pass
    return "https://streamlit.app"


def ensure_transacciones_online_schema():
    """Crea la tabla auditada cei_transacciones_online para trazabilidad bancaria e impositiva."""
    conn = _open_fin_pg()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_transacciones_online (
                        id SERIAL PRIMARY KEY,
                        referencia_interna TEXT UNIQUE NOT NULL,
                        stripe_session_id TEXT UNIQUE DEFAULT '',
                        usuario_estudiante TEXT NOT NULL,
                        matricula TEXT DEFAULT '',
                        bloque_numero INTEGER NOT NULL,
                        monto_base_mxn NUMERIC(12, 2) DEFAULT 0.00,
                        iva_mxn NUMERIC(12, 2) DEFAULT 0.00,
                        recargo_mxn NUMERIC(12, 2) DEFAULT 0.00,
                        monto_total_mxn NUMERIC(12, 2) NOT NULL,
                        moneda TEXT DEFAULT 'MXN',
                        metodo_pago TEXT DEFAULT 'Tarjeta / SPEI / OXXO',
                        estatus_pasarela TEXT DEFAULT 'PENDIENTE',
                        socio_afiliado TEXT DEFAULT '',
                        comision_afiliado_mxn NUMERIC(12, 2) DEFAULT 0.00,
                        huella_sha256 TEXT NOT NULL,
                        created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
                        conciliado_at TIMESTAMP WITH TIME ZONE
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


def crear_sesion_checkout_stripe(
    usuario_estudiante: str,
    matricula: str,
    bloque_num: int,
    monto_base: float,
    iva_monto: float,
    recargo_monto: float,
    socio_afiliado: str = "",
    pct_comision: float = 0.0,
) -> dict:
    """Crea una sesión oficial de Stripe Checkout (Tarjeta, SPEI y OXXO en MXN) via REST API nativa."""
    ensure_transacciones_online_schema()
    sk_key = _get_stripe_secret_key()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    monto_total = round(float(monto_base) + float(iva_monto) + float(recargo_monto), 2)
    comision_mxn = round(float(monto_base) * (float(pct_comision) / 100.0), 2) if socio_afiliado else 0.0
    ref_interna = f"PAY-CEI-{matricula or 'EST'}-B{int(bloque_num):02d}-{ahora_son.strftime('%Y%m%d%H%M%S')}"
    sha_tx = hashlib.sha256(
        f"{ref_interna}|{usuario_estudiante}|{bloque_num}|{monto_total:.2f}|CEI-FINTECH".encode("utf-8")
    ).hexdigest()

    if not sk_key:
        return {
            "ok": False,
            "modo_respaldo": True,
            "referencia": ref_interna,
            "monto_total": monto_total,
            "sha256": sha_tx,
            "mensaje": "Pasarela bancaria en modo configuración. Usa Transferencia SPEI Directa o activa STRIPE_SECRET_KEY en Secrets.",
        }

    base_url = _get_base_app_url()
    success_url = f"{base_url}/?cei_pay_status=success&cei_sid={{CHECKOUT_SESSION_ID}}&cei_ref={urllib.parse.quote(ref_interna)}"
    cancel_url = f"{base_url}/?cei_pay_status=cancelled&cei_ref={urllib.parse.quote(ref_interna)}"

    centavos_mxn = int(round(monto_total * 100))
    concepto_str = (
        f"Colegiatura CEI — Bloque {int(bloque_num)}/9 (4 Semanas) | Alumno: {usuario_estudiante} ({matricula})"
    )
    if recargo_monto > 0:
        concepto_str += f" [Incluye recargo Sem. 5: ${recargo_monto:,.2f} MXN]"

    payload_stripe = {
        "mode": "payment",
        "success_url": success_url,
        "cancel_url": cancel_url,
        "client_reference_id": ref_interna,
        "payment_method_types[0]": "card",
        "payment_method_types[1]": "oxxo",
        "payment_method_types[2]": "customer_balance",
        "payment_method_options[customer_balance][funding_type]": "bank_transfer",
        "payment_method_options[customer_balance][bank_transfer][type]": "mx_bank_transfer",
        "line_items[0][quantity]": "1",
        "line_items[0][price_data][currency]": "mxn",
        "line_items[0][price_data][unit_amount]": str(centavos_mxn),
        "line_items[0][price_data][product_data][name]": f"Career English Institute — Bloque {int(bloque_num)}/9",
        "line_items[0][price_data][product_data][description]": concepto_str,
        "metadata[referencia_interna]": ref_interna,
        "metadata[usuario_estudiante]": usuario_estudiante,
        "metadata[matricula]": matricula,
        "metadata[bloque_numero]": str(int(bloque_num)),
        "metadata[socio_afiliado]": socio_afiliado,
        "metadata[huella_sha256]": sha_tx,
    }

    try:
        encoded_data = urllib.parse.urlencode(payload_stripe).encode("utf-8")
        req = urllib.request.Request(
            "https://stripe.com",
            data=encoded_data,
            headers={
                "Authorization": f"Bearer {sk_key}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            res_json = json.loads(resp.read().decode("utf-8"))
            checkout_url = str(res_json.get("url") or "").strip()
            session_id = str(res_json.get("id") or "").strip()

            conn = _open_fin_pg()
            if conn:
                try:
                    with conn:
                        with conn.cursor() as cur:
                            cur.execute("""
                                INSERT INTO cei_transacciones_online (
                                    referencia_interna, stripe_session_id, usuario_estudiante, matricula,
                                    bloque_numero, monto_base_mxn, iva_mxn, recargo_mxn, monto_total_mxn,
                                    estatus_pasarela, socio_afiliado, comision_afiliado_mxn, huella_sha256
                                )
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'INICIADA', %s, %s, %s)
                                ON CONFLICT (referencia_interna) DO NOTHING;
                            """, (
                                ref_interna, session_id, usuario_estudiante, matricula,
                                int(bloque_num), float(monto_base), float(iva_monto), float(recargo_monto),
                                monto_total, socio_afiliado, comision_mxn, sha_tx
                            ))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass

            return {
                "ok": True,
                "checkout_url": checkout_url,
                "session_id": session_id,
                "referencia": ref_interna,
                "monto_total": monto_total,
                "sha256": sha_tx,
            }
    except Exception as e_st:
        return {
            "ok": False,
            "modo_respaldo": True,
            "referencia": ref_interna,
            "monto_total": monto_total,
            "sha256": sha_tx,
            "mensaje": f"No se pudo abrir la pasarela externa en este instante ({e_st}). Usa Transferencia SPEI Directa abajo.",
        }


def verificar_y_conciliar_retorno_stripe(usuario_actual: str):
    """
    Detecta el retorno de Stripe (?cei_pay_status=success&cei_sid=...), valida criptográficamente
    el pago con la API de Stripe, acredita el bloque en PostgreSQL y dispersa comisión al afiliado.
    """
    pay_status = str(st.query_params.get("cei_pay_status") or "").strip().lower()
    session_id = str(st.query_params.get("cei_sid") or "").strip()
    ref_param = str(st.query_params.get("cei_ref") or "").strip()

    if pay_status == "cancelled":
        st.warning(f"⚠️ El proceso de pago en línea (`{ref_param}`) fue cancelado. Puedes reintentarlo en cualquier momento.")
        for qp in ("cei_pay_status", "cei_sid", "cei_ref"):
            if qp in st.query_params:
                del st.query_params[qp]
        return

    if pay_status != "success" or not session_id:
        return

    sk_key = _get_stripe_secret_key()
    if not sk_key:
        return

    try:
        req_v = urllib.request.Request(
            f"https://stripe.com{urllib.parse.quote(session_id)}",
            headers={"Authorization": f"Bearer {sk_key}"},
            method="GET",
        )
        with urllib.request.urlopen(req_v, timeout=12) as resp_v:
            sess_data = json.loads(resp_v.read().decode("utf-8"))

        payment_status = str(sess_data.get("payment_status") or "").lower()
        meta = sess_data.get("metadata") or {}
        usr_pagador = str(meta.get("usuario_estudiante") or usuario_actual).strip()
        ref_interna = str(meta.get("referencia_interna") or ref_param).strip()
        bloque_num = int(meta.get("bloque_numero") or 1)
        monto_pagado = round(float(sess_data.get("amount_total") or 0) / 100.0, 2)

        if payment_status == "paid":
            ensure_transacciones_online_schema()
            conn = _open_fin_pg()
            ya_conciliado = False
            if conn:
                try:
                    with conn:
                        with conn.cursor() as cur:
                            cur.execute(
                                "SELECT estatus_pasarela FROM cei_transacciones_online WHERE stripe_session_id = %s LIMIT 1;",
                                (session_id,)
                            )
                            r_chk = cur.fetchone()
                            if r_chk and str(r_chk[0]).upper() == "PAGADO_CONCILIADO":
                                ya_conciliado = True
                            else:
                                cur.execute("""
                                    UPDATE cei_transacciones_online
                                    SET estatus_pasarela = 'PAGADO_CONCILIADO',
                                        conciliado_at = CURRENT_TIMESTAMP
                                    WHERE stripe_session_id = %s;
                                """, (session_id,))
                finally:
                    try:
                        conn.close()
                    except Exception:
                        pass

            if not ya_conciliado:
                try:
                    import ceigrammarly as _cei_main
                    fn_reg = getattr(_cei_main, "registrar_pago_mensual_y_comision_pg", None)
                    if callable(fn_reg):
                        fn_reg(
                            student_user=usr_pagador,
                            registrado_por=f"Pasarela Online ({ref_interna})",
                        )
                        st.cache_data.clear()
                except Exception:
                    pass

            st.success(
                f"✅ **PAGO EN LÍNEA CONFIRMADO Y CONCILIADO:** Se acreditaron **`${monto_pagado:,.2f} MXN`** "
                f"correspondientes al **Bloque {bloque_num}/9** (`Ref: {ref_interna}`). Tu boletín y acceso están al corriente."
            )
            for qp in ("cei_pay_status", "cei_sid", "cei_ref"):
                if qp in st.query_params:
                    del st.query_params[qp]
        elif payment_status == "unpaid":
            st.info(
                f"⏳ **Ficha de Pago Generada (`{ref_interna}`):** Si elegiste pago en efectivo OXXO o transferencia SPEI, "
                "tu bloque se acreditará automáticamente en cuanto el banco confirme la liquidación."
            )
            for qp in ("cei_pay_status", "cei_sid", "cei_ref"):
                if qp in st.query_params:
                    del st.query_params[qp]
    except Exception as e_ver:
        st.error(f"Error al verificar conciliación bancaria: {e_ver}")


def render_boton_pago_inteligente_cei(
    usuario_estudiante: str,
    fin_estado: dict,
    key_prefix: str = "pay_smart",
):
    """
    Despliega automáticamente el aviso de semana de pago / vencimiento junto con el botón
    de acción inmediata '💳 PAGAR BLOQUE X AHORA' conectado a pasarela en línea.
    """
    if not isinstance(fin_estado, dict):
        return

    en_semana_pago = bool(fin_estado.get("en_semana_pago"))
    bloqueado_atraso = not bool(fin_estado.get("descarga_permitida", True))
    dias_retraso = int(fin_estado.get("dias_retraso") or 0)
    ciclo_cobrar = int(fin_estado.get("ciclo_a_cobrar") or 1)
    mensualidad_base = float(fin_estado.get("mensualidad") or 1500.0)
    recargo_aplicable = float(fin_estado.get("recargo_tardio") or 0.0) if (dias_retraso > 0 or bloqueado_atraso) else 0.0
    aplicar_iva = bool(fin_estado.get("aplicar_iva", False))
    iva_calc = round((mensualidad_base + recargo_aplicable) * 0.16, 2) if aplicar_iva else 0.0
    total_pagar = round(mensualidad_base + recargo_aplicable + iva_calc, 2)
    matricula_st = str(fin_estado.get("matricula") or "CEI-EST").strip()
    afiliado_st = str(fin_estado.get("socio_afiliado") or "").strip()
    pct_com_st = float(fin_estado.get("pct_comision") or 0.0)

    if not (en_semana_pago or bloqueado_atraso or dias_retraso > 0):
        return

    with st.container(border=True):
        if bloqueado_atraso or dias_retraso > 0:
            st.error(
                f"🚨 **AVISO DE PAGO VENCIDO — Bloque {ciclo_cobrar}/9 ({dias_retraso} días de retraso):** "
                f"Monto actualizado a liquidar: **`${total_pagar:,.2f} MXN`** "
                f"(Base `${mensualidad_base:,.2f}` + Recargo `${recargo_aplicable:,.2f}`)."
            )
        else:
            st.warning(
                f"📅 **SEMANA DE PAGO ACTIVA (4.ª Semana) — Bloque {ciclo_cobrar}/9:** "
                f"Liquida hoy sin recargos por **`${total_pagar:,.2f} MXN`**."
            )

        c_p1, c_p2 = st.columns([1.4, 1.4])
        with c_p1:
            if st.button(
                f"💳 PAGAR BLOQUE {ciclo_cobrar} EN LÍNEA (${total_pagar:,.2f} MXN)",
                type="primary",
                width="stretch",
                key=f"{key_prefix}_btn_checkout_{ciclo_cobrar}",
            ):
                with st.spinner("Generando enlace seguro de pago bancario (Tarjeta / SPEI / OXXO)..."):
                    res_chk = crear_sesion_checkout_stripe(
                        usuario_estudiante=usuario_estudiante,
                        matricula=matricula_st,
                        bloque_num=ciclo_cobrar,
                        monto_base=mensualidad_base,
                        iva_monto=iva_calc,
                        recargo_monto=recargo_aplicable,
                        socio_afiliado=afiliado_st,
                        pct_comision=pct_com_st,
                    )
                    st.session_state[f"{key_prefix}_last_checkout"] = res_chk

        with c_p2:
            if st.button(
                "📎 Subir Comprobante de Transferencia",
                type="secondary",
                width="stretch",
                key=f"{key_prefix}_btn_go_receipt_{ciclo_cobrar}",
            ):
                st.session_state["active_stage_5"] = "PORTAL"
                st.session_state["active_student_workspace"] = "💳 Mis Pagos (9 Bloques)"
                st.rerun()

        chk_res = st.session_state.get(f"{key_prefix}_last_checkout")
        if isinstance(chk_res, dict):
            if chk_res.get("ok") and chk_res.get("checkout_url"):
                st.success(
                    f"🔐 **Orden Segura Generada (`{chk_res['referencia']}`):** "
                    f"Haz clic abajo para completar tu pago con Tarjeta, SPEI o OXXO."
                )
                st.link_button(
                    f"🚀 CONTINUAR A PASARELA DE PAGO SEGURA (${chk_res['monto_total']:,.2f} MXN) ↗",
                    url=chk_res["checkout_url"],
                    type="primary",
                    width="stretch",
                )
            elif chk_res.get("modo_respaldo"):
                st.info(
                    f"🏦 **Pago por Transferencia Bancaria Directa CEI (`{chk_res['referencia']}`):**\n"
                    f"- **Monto exacto:** `${chk_res['monto_total']:,.2f} MXN`\n"
                    f"- **Concepto / Referencia:** `{chk_res['referencia']}`\n"
                    f"- Una vez realizada la transferencia, pulsa **📎 Subir Comprobante de Transferencia** para acreditarlo."
                )


def render_visor_tesoreria_pagos_cei(usuario_actual: str, is_owner: bool = False):
    """
    Centro Ejecutivo de Tesorería, Conciliación Bancaria y Flujo de Pagos en Tiempo Real.
    Consolida pagos en línea (Stripe/SPEI/OXXO) y pagos acreditados institucionalmente.
    """
    ensure_transacciones_online_schema()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    hoy_dt = ahora_son.date()

    c_hdr1, c_hdr2 = st.columns([3.0, 1.0])
    with c_hdr1:
        st.markdown("### 💰 Visor Ejecutivo de Pagos y Tesorería en Tiempo Real")
        st.caption(
            f"Monitoreo financiero y conciliación bancaria en vivo (`{ahora_son.strftime('%Y-%m-%d %H:%M hrs')}` Sonora UTC-7) • "
            "Trazabilidad fiscal, comisiones de afiliados y sellado SHA-256."
        )
    with c_hdr2:
        st.write("")
        if st.button("🔄 Actualizar en Vivo", type="secondary", width="stretch", key="btn_refresh_treasury_live"):
            st.cache_data.clear()
            st.rerun()

    conn = _open_fin_pg()
    if not conn:
        st.error("❌ No hay conexión activa con PostgreSQL en Supabase.")
        return

    c_f1, c_f2, c_f3 = st.columns([1.1, 1.1, 1.4])
    with c_f1:
        f_desde = st.date_input("📅 Desde fecha:", value=hoy_dt.replace(day=1), key="dt_treasury_desde")
    with c_f2:
        f_hasta = st.date_input("📅 Hasta fecha:", value=hoy_dt, key="dt_treasury_hasta")
    with c_f3:
        fil_est = st.selectbox(
            "🎯 Estatus de Operación:",
            ["Todos", "Pagado / Conciliado", "Pendiente / Iniciada"],
            index=0,
            key="sb_treasury_status_fil",
        )

    ver_todo_historial = st.checkbox(
        "📊 Mostrar todo el historial de pagos registrados (sin restricción de fechas)",
        value=True,
        key="chk_treasury_all_history",
    )

    movimientos = []
    try:
        with conn.cursor() as cur:
            # 1. Leer operaciones de pasarela en línea (cei_transacciones_online)
            cur.execute("""
                SELECT referencia_interna, stripe_session_id, usuario_estudiante, matricula,
                       bloque_numero, monto_base_mxn, iva_mxn, recargo_mxn, monto_total_mxn,
                       metodo_pago, estatus_pasarela, socio_afiliado, comision_afiliado_mxn,
                       huella_sha256, created_at, conciliado_at
                FROM cei_transacciones_online
                ORDER BY id DESC;
            """)
            for r in cur.fetchall():
                dt_cr = r[14].astimezone(ZoneInfo("America/Hermosillo")) if r[14] else ahora_son
                if not ver_todo_historial and not (f_desde <= dt_cr.date() <= f_hasta):
                    continue
                est_raw = str(r[10] or "INICIADA").upper()
                est_norm = "Pagado / Conciliado" if "PAGADO" in est_raw else "Pendiente / Iniciada"
                movimientos.append({
                    "Fecha y Hora (Sonora)": dt_cr.strftime("%Y-%m-%d %H:%M:%S"),
                    "Referencia": str(r[0] or ""),
                    "Matrícula": str(r[3] or "S/M"),
                    "Estudiante": str(r[2] or ""),
                    "Bloque": f"Bloque {int(r[4] or 1)}/9",
                    "Base ($ MXN)": round(float(r[5] or 0.0), 2),
                    "IVA ($ MXN)": round(float(r[6] or 0.0), 2),
                    "Recargo ($ MXN)": round(float(r[7] or 0.0), 2),
                    "Total ($ MXN)": round(float(r[8] or 0.0), 2),
                    "Canal / Método": f"🌐 Online ({r[9] or 'Tarjeta/SPEI/OXXO'})",
                    "Estatus": est_norm,
                    "Socio Afiliado": str(r[11] or "Directo"),
                    "Comisión Afiliado ($ MXN)": round(float(r[12] or 0.0), 2),
                    "Huella SHA-256": str(r[13] or "")[:16] + "...",
                })

            refs_ya_cargadas = {m["Referencia"] for m in movimientos}

            # 2. Escanear todas las tablas de PostgreSQL que contengan registros financieros, historiales JSON o recibos
            cur.execute("""
                SELECT DISTINCT table_name
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name <> 'cei_transacciones_online'
                  AND (
                      column_name ILIKE '%historial_pago%'
                      OR column_name ILIKE '%monto%'
                      OR column_name ILIKE '%mensualidad%'
                      OR column_name ILIKE '%comision%'
                      OR column_name ILIKE '%folio_recibo%'
                      OR column_name ILIKE '%comprobante%'
                  );
            """)
            tablas_fin = [rt[0] for rt in cur.fetchall()]

            for tbl_f in tablas_fin:
                cur.execute(f'SELECT * FROM "{tbl_f}" ORDER BY 1 DESC LIMIT 1000;')
                cols_f = [d.name.lower() for d in (cur.description or [])]
                for rf in cur.fetchall():
                    rd = dict(zip(cols_f, rf))
                    usr_f = str(
                        rd.get("usuario")
                        or rd.get("student_user")
                        or rd.get("usuario_estudiante")
                        or rd.get("alumno")
                        or rd.get("estudiante")
                        or ""
                    ).strip()
                    mat_f = str(rd.get("matricula") or "S/M").strip()
                    soc_f = str(rd.get("socio_afiliado") or rd.get("afiliado") or "Directo").strip() or "Directo"

                    # Caso A: La fila tiene un arreglo JSON en historial_pagos
                    hist_raw = rd.get("historial_pagos")
                    if hist_raw:
                        try:
                            hist_list = json.loads(hist_raw) if isinstance(hist_raw, str) else hist_raw
                            if isinstance(hist_list, list):
                                for idx_h, item_h in enumerate(hist_list):
                                    if not isinstance(item_h, dict):
                                        continue
                                    ref_h = str(
                                        item_h.get("folio")
                                        or item_h.get("referencia")
                                        or f"REC-{usr_f.upper()}-B{item_h.get('ciclo', idx_h + 1)}-{idx_h + 1}"
                                    ).strip()
                                    if ref_h in refs_ya_cargadas:
                                        continue
                                    refs_ya_cargadas.add(ref_h)

                                    f_h_str = str(item_h.get("fecha") or item_h.get("fecha_pago") or hoy_dt).strip()
                                    d_h = None
                                    try:
                                        d_h = datetime.strptime(f_h_str[:10], "%Y-%m-%d").date()
                                    except Exception:
                                        pass
                                    if not ver_todo_historial and d_h and not (f_desde <= d_h <= f_hasta):
                                        continue

                                    tot_h = float(item_h.get("monto_total") or item_h.get("monto") or item_h.get("total") or 0.0)
                                    if tot_h <= 0:
                                        continue
                                    base_h = float(item_h.get("monto_base") or item_h.get("subtotal") or tot_h)
                                    iva_h = float(item_h.get("iva") or 0.0)
                                    rec_h = float(item_h.get("recargo") or 0.0)
                                    com_h = float(item_h.get("comision_afiliado") or item_h.get("comision") or 0.0)
                                    blq_h = item_h.get("ciclo") or item_h.get("bloque") or (idx_h + 1)

                                    movimientos.append({
                                        "Fecha y Hora (Sonora)": f_h_str[:19],
                                        "Referencia": ref_h,
                                        "Matrícula": mat_f,
                                        "Estudiante": usr_f or str(item_h.get("usuario") or "Estudiante"),
                                        "Bloque": f"Bloque {blq_h}/9",
                                        "Base ($ MXN)": round(base_h, 2),
                                        "IVA ($ MXN)": round(iva_h, 2),
                                        "Recargo ($ MXN)": round(rec_h, 2),
                                        "Total ($ MXN)": round(tot_h, 2),
                                        "Canal / Método": f"🏛️ Cobranza CEI ({item_h.get('metodo') or 'Acreditado'})",
                                        "Estatus": "Pagado / Conciliado",
                                        "Socio Afiliado": str(item_h.get("socio_afiliado") or soc_f),
                                        "Comisión Afiliado ($ MXN)": round(com_h, 2),
                                        "Huella SHA-256": hashlib.sha256(ref_h.encode("utf-8")).hexdigest()[:16] + "...",
                                    })
                        except Exception:
                            pass

                    # Caso B: Fila individual de pago / recibo / comisión (sin historial_pagos JSON)
                    if not usr_f:
                        continue
                    m_tot = 0.0
                    for k_m in ("monto_total", "monto_pagado", "total_pagado", "monto", "importe", "total"):
                        if rd.get(k_m) is not None:
                            try:
                                v_m = float(rd.get(k_m))
                                if v_m > 0:
                                    m_tot = v_m
                                    break
                            except Exception:
                                continue
                    if m_tot <= 0:
                        continue

                    ref_p = str(
                        rd.get("folio")
                        or rd.get("folio_recibo")
                        or rd.get("referencia")
                        or f"FIN-{tbl_f.upper()}-{rd.get('id', '')}"
                    ).strip()
                    if ref_p in refs_ya_cargadas:
                        continue
                    refs_ya_cargadas.add(ref_p)

                    f_raw = (
                        rd.get("fecha_pago")
                        or rd.get("fecha_registro")
                        or rd.get("fecha")
                        or rd.get("paid_at")
                        or rd.get("created_at")
                    )
                    d_mov = None
                    if isinstance(f_raw, datetime):
                        d_mov = f_raw.astimezone(ZoneInfo("America/Hermosillo")).date()
                        f_str_disp = f_raw.astimezone(ZoneInfo("America/Hermosillo")).strftime("%Y-%m-%d %H:%M:%S")
                    elif f_raw:
                        s_f = str(f_raw).strip()[:10]
                        try:
                            d_mov = datetime.strptime(s_f, "%Y-%m-%d").date()
                            f_str_disp = str(f_raw)[:19]
                        except Exception:
                            d_mov = None
                            f_str_disp = str(f_raw)
                    else:
                        f_str_disp = str(hoy_dt)

                    if not ver_todo_historial and d_mov and not (f_desde <= d_mov <= f_hasta):
                        continue

                    m_base = float(rd.get("monto_base") or rd.get("subtotal") or m_tot)
                    m_iva = float(rd.get("iva") or rd.get("monto_iva") or 0.0)
                    m_rec = float(rd.get("recargo") or rd.get("monto_recargo") or 0.0)
                    m_com = float(rd.get("comision_afiliado") or rd.get("monto_comision") or rd.get("comision") or 0.0)

                    est_raw_inst = str(rd.get("estatus") or rd.get("estado") or "Pagado").strip().lower()
                    est_final_inst = (
                        "Pendiente / Iniciada"
                        if any(x in est_raw_inst for x in ("pend", "revis", "espera"))
                        else "Pagado / Conciliado"
                    )

                    movimientos.append({
                        "Fecha y Hora (Sonora)": f_str_disp,
                        "Referencia": ref_p,
                        "Matrícula": mat_f,
                        "Estudiante": usr_f,
                        "Bloque": f"Bloque {rd.get('bloque') or rd.get('bloque_num') or rd.get('ciclo') or 1}/9",
                        "Base ($ MXN)": round(m_base, 2),
                        "IVA ($ MXN)": round(m_iva, 2),
                        "Recargo ($ MXN)": round(m_rec, 2),
                        "Total ($ MXN)": round(m_tot, 2),
                        "Canal / Método": f"🏛️ Institucional ({rd.get('metodo_pago') or rd.get('metodo') or 'Acreditado'})",
                        "Estatus": est_final_inst,
                        "Socio Afiliado": soc_f,
                        "Comisión Afiliado ($ MXN)": round(m_com, 2),
                        "Huella SHA-256": hashlib.sha256(ref_p.encode("utf-8")).hexdigest()[:16] + "...",
                    })
    except Exception as e_tr:
        st.error(f"Error al consultar movimientos de tesorería: {e_tr}")
    finally:
        try:
            conn.close()
        except Exception:
            pass

    df_mov = pd.DataFrame(movimientos)
    if not df_mov.empty and fil_est != "Todos":
        df_mov = df_mov[df_mov["Estatus"] == fil_est]

    df_pagados = df_mov[df_mov["Estatus"] == "Pagado / Conciliado"] if not df_mov.empty else pd.DataFrame()
    ingresos_cobrados = float(df_pagados["Total ($ MXN)"].sum()) if not df_pagados.empty else 0.0
    iva_recaudado = float(df_pagados["IVA ($ MXN)"].sum()) if not df_pagados.empty else 0.0
    comisiones_tot = float(df_pagados["Comisión Afiliado ($ MXN)"].sum()) if not df_pagados.empty else 0.0
    flujo_neto_cei = round(ingresos_cobrados - iva_recaudado - comisiones_tot, 2)
    hoy_iso = str(hoy_dt)
    cobrado_hoy = (
        float(df_pagados[df_pagados["Fecha y Hora (Sonora)"].str.startswith(hoy_iso)]["Total ($ MXN)"].sum())
        if not df_pagados.empty
        else 0.0
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("💵 Ingresos Cobrados (Rango)", f"${ingresos_cobrados:,.2f} MXN", f"Hoy: ${cobrado_hoy:,.2f} MXN")
    k2.metric("🏦 Flujo Neto Instituto", f"${flujo_neto_cei:,.2f} MXN", f"Ops. conciliadas: {len(df_pagados)}")
    k3.metric("🧾 IVA Trasladado (16%)", f"${iva_recaudado:,.2f} MXN", "Desglose fiscal")
    k4.metric("🤝 Comisiones Afiliados", f"${comisiones_tot:,.2f} MXN", "Devengadas en rango")

    st.divider()
    st.markdown("#### 📜 Libro Mayor de Pagos y Transacciones Conciliadas")
    if df_mov.empty:
        st.info("ℹ️ No se registran pagos o transacciones en el rango de fechas y estatus seleccionados.")
    else:
        st.dataframe(df_mov, width="stretch", hide_index=True)
        csv_tes = df_mov.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 Exportar Reporte Contable de Tesorería (CSV / Excel)",
            data=csv_tes,
            file_name=f"Tesoreria_Pagos_CEI_{f_desde}_{f_hasta}.csv",
            mime="text/csv",
            type="primary",
            width="stretch",
            key="btn_dl_treasury_csv",
        )


   
