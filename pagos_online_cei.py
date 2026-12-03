# ==============================================================================
# pagos_online_cei.py — MOTOR FINANCIERO DE PAGOS EN LÍNEA Y CONCILIACIÓN CEI
# Career English Institute (CEI) • Agua Prieta, Sonora, México
# Stripe Checkout (Tarjeta / SPEI / OXXO) + Conciliación SHA-256 + Afiliados
# ==============================================================================
import hashlib
import json
import os
import re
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
    de acción inmediata '💳 PAGAR BLOQUE X EN LÍNEA' conectado a pasarela o transferencia.
    """
    if not isinstance(fin_estado, dict):
        return

    en_semana_pago = bool(fin_estado.get("en_semana_pago"))
    bloqueado_atraso = not bool(fin_estado.get("descarga_permitida", True))
    dias_retraso = int(fin_estado.get("dias_retraso") or 0)
    ciclo_cobrar = int(fin_estado.get("ciclo_a_cobrar") or 1)
    mensualidad_base = float(fin_estado.get("mensualidad_base") or fin_estado.get("mensualidad") or 1500.0)
    recargo_aplicable = (
        float(fin_estado.get("recargo_tardio") or 0.0)
        if (dias_retraso > 0 or bloqueado_atraso)
        else 0.0
    )
    aplicar_iva = bool(fin_estado.get("aplicar_iva", False))
    tasa_iva_pct = float(fin_estado.get("tasa_iva_pct") or 16.0) if aplicar_iva else 0.0
    iva_calc = round((mensualidad_base + recargo_aplicable) * (tasa_iva_pct / 100.0), 2) if aplicar_iva else 0.0
    total_pagar = round(
        float(fin_estado.get("total_a_pagar") or (mensualidad_base + recargo_aplicable + iva_calc)),
        2,
    )
    matricula_st = str(fin_estado.get("matricula") or "CEI-EST").strip()
    afiliado_st = str(fin_estado.get("afiliado_usuario") or fin_estado.get("socio_afiliado") or "").strip()
    pct_com_st = float(fin_estado.get("porcentaje_comision") or fin_estado.get("pct_comision") or 0.0)

    if not (en_semana_pago or bloqueado_atraso or dias_retraso > 0):
        return

    with st.container(border=True):
        if bloqueado_atraso or dias_retraso > 0:
            st.error(
                f"🚨 **AVISO DE PAGO VENCIDO — Bloque {ciclo_cobrar}/9 ({dias_retraso} días de retraso):** "
                f"Monto actualizado a liquidar: **`${total_pagar:,.2f} MXN`** "
                f"(Base `${mensualidad_base:,.2f}` + Recargo `${recargo_aplicable:,.2f}`"
                + (f" + IVA {tasa_iva_pct:.0f}% `${iva_calc:,.2f}`" if aplicar_iva else "")
                + ")."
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
                    st.rerun()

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
                    f"🏦 **Orden de Pago / Transferencia Bancaria CEI (`{chk_res['referencia']}`):**\n"
                    f"- **Monto exacto a liquidar:** `${chk_res['monto_total']:,.2f} MXN`\n"
                    f"- **Concepto / Referencia única:** `{chk_res['referencia']}`\n"
                    f"- Una vez realizada tu transferencia o depósito, adjunta tu comprobante en **💳 Mis Pagos (9 Bloques)** para validación inmediata."
                )

def render_visor_tesoreria_pagos_cei(usuario_actual: str, is_owner: bool = False):
    """
    Centro Ejecutivo de Tesorería, Conciliación Bancaria y Flujo de Pagos en Tiempo Real.
    Sincronizado con generar_estado_financiero_global_pg() y pasarela en línea (Stripe/SPEI/OXXO).
    """
    ensure_transacciones_online_schema()
    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    hoy_dt = ahora_son.date()
    iva_pct_sede = float(st.session_state.get("active_campus_iva", 16.0))

    c_hdr1, c_hdr2 = st.columns([3.0, 1.0])
    with c_hdr1:
        st.markdown("### 💰 Visor Ejecutivo de Pagos y Tesorería en Tiempo Real")
        st.caption(
            f"Monitoreo financiero y conciliación bancaria en vivo (`{ahora_son.strftime('%Y-%m-%d %H:%M hrs')}` Sonora UTC-7) • "
            f"Régimen IVA Sede: **{iva_pct_sede:.0f}%** • Trazabilidad fiscal, comisiones y sellado SHA-256."
        )
    with c_hdr2:
        st.write("")
        if st.button("🔄 Actualizar en Vivo", type="secondary", width="stretch", key="btn_refresh_treasury_live"):
            st.cache_data.clear()
            st.rerun()

    # 1. Obtener consolidado maestro oficial de CEI (generar_estado_financiero_global_pg)
    ef_global = {}
    try:
        for mod_name in ("ceigrammarly", "__main__"):
            mod_obj = sys.modules.get(mod_name)
            fn_ef = getattr(mod_obj, "generar_estado_financiero_global_pg", None) if mod_obj else None
            if callable(fn_ef):
                ef_global = fn_ef() or {}
                break
    except Exception:
        ef_global = {}

    c_f1, c_f2, c_f3 = st.columns([1.2, 1.2, 1.4])
    with c_f1:
        busq_tes = st.text_input(
            "🔍 Buscar Estudiante, Matrícula o Referencia:",
            placeholder="Ej. CEI-2026 o Carlos...",
            key="in_treasury_search_txt",
        ).strip().lower()
    with c_f2:
        fil_est = st.selectbox(
            "🎯 Estatus de Pago:",
            ["Todos", "Pagado / Conciliado", "Pendiente en Tiempo", "Moratorio / Vencido"],
            index=0,
            key="sb_treasury_status_fil",
        )
    with c_f3:
        fil_canal = st.selectbox(
            "💳 Canal de Cobro:",
            ["Todos los Canales", "Pasarela en Línea (Tarjeta/SPEI/OXXO)", "Cobranza Institucional CEI"],
            index=0,
            key="sb_treasury_channel_fil",
        )


    movimientos = []

    # 2. Cargar operaciones de pasarela en línea (cei_transacciones_online)
    conn = _open_fin_pg()
    if conn:
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT referencia_interna, stripe_session_id, usuario_estudiante, matricula,
                           bloque_numero, monto_base_mxn, iva_mxn, recargo_mxn, monto_total_mxn,
                           metodo_pago, estatus_pasarela, socio_afiliado, comision_afiliado_mxn,
                           huella_sha256, created_at
                    FROM cei_transacciones_online
                    ORDER BY id DESC;
                """)
                for r in cur.fetchall():
                    dt_cr = r[14].astimezone(ZoneInfo("America/Hermosillo")) if r[14] else ahora_son
                    est_raw = str(r[10] or "INICIADA").upper()
                    est_norm = "Pagado / Conciliado" if "PAGADO" in est_raw else "Pendiente en Tiempo"
                    tot_on = round(float(r[8] or 0.0), 2)
                    sub_on = round(tot_on / (1.0 + (iva_pct_sede / 100.0)), 2) if tot_on > 0 else 0.0
                    iva_on = round(tot_on - sub_on, 2)

                    movimientos.append({
                        "Fecha / Periodo": dt_cr.strftime("%Y-%m-%d %H:%M"),
                        "Referencia / Folio": str(r[0] or ""),
                        "Matrícula": str(r[3] or "S/M"),
                        "Estudiante": str(r[2] or ""),
                        "Total IVA Incluido ($ MXN)": tot_on,
                        "Subtotal ($ MXN)": sub_on,
                        f"IVA {iva_pct_sede:.0f}% ($ MXN)": iva_on,
                        "Canal": f"Pasarela en Línea (Bloque {int(r[4] or 1)}/9)",
                        "Estatus": est_norm,
                        "Socio Afiliado": str(r[11] or "Directo"),
                        "Comisión ($ MXN)": round(float(r[12] or 0.0), 2),
                        "Huella SHA-256": str(r[13] or "")[:16] + "...",
                    })
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    # 3. Incorporar movimientos de cartera y pagos acreditados desde generar_estado_financiero_global_pg()
    for idx_r, row_ef in enumerate(ef_global.get("rows") or []):
        if not isinstance(row_ef, dict):
            continue

        mat_r = "S/M"
        est_r = ""
        for k_c, v_c in row_ef.items():
            kl_c = str(k_c).lower().strip()
            sv_c = str(v_c or "").strip()
            if not sv_c:
                continue
            if "matr" in kl_c or kl_c in ("id", "id / matrícula"):
                mat_r = sv_c
            elif any(w in kl_c for w in ("estudiante", "alumno", "usuario", "nombre", "student")) and not est_r:
                est_r = sv_c

        if not est_r:
            est_r = f"Alumno #{idx_r + 1}"

        stat_ef = str(row_ef.get("Estatus Financiero") or row_ef.get("Estatus") or "").strip()
        if "Pagado" in stat_ef or "Corriente" in stat_ef:
            stat_norm = "Pagado / Conciliado"
        elif "Moratorio" in stat_ef or "Vencid" in stat_ef:
            stat_norm = "Moratorio / Vencido"
        else:
            stat_norm = "Pendiente en Tiempo"

        def _parse_money_col(keys_candidates: tuple) -> float:
            for kc in keys_candidates:
                if kc in row_ef and row_ef[kc] is not None:
                    c_num = re.sub(r"[^0-9.\-]", "", str(row_ef[kc]).replace(",", ""))
                    try:
                        v_n = float(c_num) if c_num else 0.0
                        if v_n != 0.0:
                            return v_n
                    except Exception:
                        pass
            for k_col, raw_v in row_ef.items():
                kl = str(k_col).lower().strip()
                if any(cand.lower() in kl for cand in keys_candidates) and raw_v is not None:
                    c_num = re.sub(r"[^0-9.\-]", "", str(raw_v).replace(",", ""))
                    try:
                        v_n = float(c_num) if c_num else 0.0
                        if v_n != 0.0:
                            return v_n
                    except Exception:
                        pass
            return 0.0

        tot_r = round(_parse_money_col(("Total Pagado", "Total ($)", "Pagado", "Monto Total", "Saldo", "Importe", "Mensualidad")), 2)
        sub_r = round(tot_r / (1.0 + (iva_pct_sede / 100.0)), 2) if tot_r > 0 else 0.0
        iva_r = round(tot_r - sub_r, 2)
        com_r = round(_parse_money_col(("Comisión", "Comision")), 2)

        blq_r = str(row_ef.get("Bloque Actual") or row_ef.get("Ciclo") or row_ef.get("Bloque") or "Ciclo Activo")
        aff_r = str(row_ef.get("Socio Afiliado") or row_ef.get("Afiliado") or "Directo").strip() or "Directo"
        f_r = str(row_ef.get("Último Pago") or row_ef.get("Fecha Pago") or row_ef.get("Fecha Inicio") or hoy_dt).strip()
        ref_r = f"CEI-CARTERA-{mat_r}-{idx_r + 1}"

        movimientos.append({
            "Fecha / Periodo": f_r,
            "Referencia / Folio": ref_r,
            "Matrícula": mat_r,
            "Estudiante": est_r,
            "Total IVA Incluido ($ MXN)": tot_r,
            "Subtotal ($ MXN)": sub_r,
            f"IVA {iva_pct_sede:.0f}% ($ MXN)": iva_r,
            "Canal": f"Cobranza Institucional CEI ({blq_r})",
            "Estatus": stat_norm,
            "Socio Afiliado": aff_r,
            "Comisión ($ MXN)": com_r,
            "Huella SHA-256": hashlib.sha256(f"{ref_r}|{est_r}|{tot_r:.2f}".encode("utf-8")).hexdigest()[:16] + "...",
        })    # 2. Cargar operaciones de pasarela en línea (cei_transacciones_online)
    conn = _open_fin_pg()
    if conn:
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT referencia_interna, stripe_session_id, usuario_estudiante, matricula,
                           bloque_numero, monto_base_mxn, iva_mxn, recargo_mxn, monto_total_mxn,
                           metodo_pago, estatus_pasarela, socio_afiliado, comision_afiliado_mxn,
                           huella_sha256, created_at
                    FROM cei_transacciones_online
                    ORDER BY id DESC;
                """)
                for r in cur.fetchall():
                    dt_cr = r[14].astimezone(ZoneInfo("America/Hermosillo")) if r[14] else ahora_son
                    est_raw = str(r[10] or "INICIADA").upper()
                    est_norm = "Pagado / Conciliado" if "PAGADO" in est_raw else "Pendiente en Tiempo"
                    base_on = round(float(r[5] or 0.0) + float(r[7] or 0.0), 2)
                    if base_on <= 0 and float(r[8] or 0.0) > 0:
                        base_on = round(float(r[8]) / (1.0 + (iva_pct_sede / 100.0)), 2)
                    iva_on = round(base_on * (iva_pct_sede / 100.0), 2)
                    tot_on = round(base_on + iva_on, 2)

                    movimientos.append({
                        "Fecha / Periodo": dt_cr.strftime("%Y-%m-%d %H:%M"),
                        "Referencia / Folio": str(r[0] or ""),
                        "Matrícula": str(r[3] or "S/M"),
                        "Estudiante": str(r[2] or ""),
                        "Base Ciclo ($ MXN)": base_on,
                        f"IVA {iva_pct_sede:.0f}% ($ MXN)": iva_on,
                        "Total IVA Incluido ($ MXN)": tot_on,
                        "Canal": f"Pasarela en Línea (Bloque {int(r[4] or 1)}/9)",
                        "Estatus": est_norm,
                        "Socio Afiliado": str(r[11] or "Directo"),
                        "Comisión ($ MXN)": round(float(r[12] or 0.0), 2),
                        "Huella SHA-256": str(r[13] or "")[:16] + "...",
                    })
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    # 3. Incorporar movimientos de cartera y pagos acreditados desde generar_estado_financiero_global_pg()
    for idx_r, row_ef in enumerate(ef_global.get("rows") or []):
        if not isinstance(row_ef, dict):
            continue
        mat_r = str(row_ef.get("ID / Matrícula") or row_ef.get("Matricula") or "S/M").strip()
        est_r = str(row_ef.get("Estudiante") or row_ef.get("Usuario") or "").strip()
        if not est_r:
            continue
        stat_ef = str(row_ef.get("Estatus Financiero") or row_ef.get("Estatus") or "").strip()
        if "Pagado" in stat_ef or "Corriente" in stat_ef:
            stat_norm = "Pagado / Conciliado"
        elif "Moratorio" in stat_ef or "Vencid" in stat_ef:
            stat_norm = "Moratorio / Vencido"
        else:
            stat_norm = "Pendiente en Tiempo"

        def _parse_money_col(keys_candidates: tuple) -> float:
            for kc in keys_candidates:
                if kc in row_ef and row_ef[kc] is not None:
                    c_num = re.sub(r"[^0-9.\-]", "", str(row_ef[kc]).replace(",", ""))
                    try:
                        v_n = float(c_num) if c_num else 0.0
                        if v_n != 0.0:
                            return v_n
                    except Exception:
                        pass
            for k_col, raw_v in row_ef.items():
                kl = str(k_col).lower().strip()
                if any(cand.lower() in kl for cand in keys_candidates) and raw_v is not None:
                    c_num = re.sub(r"[^0-9.\-]", "", str(raw_v).replace(",", ""))
                    try:
                        v_n = float(c_num) if c_num else 0.0
                        if v_n != 0.0:
                            return v_n
                    except Exception:
                        pass
            return 0.0

        # El monto del ciclo es la Base, y el Total es Base + IVA
        base_r = round(_parse_money_col(("Mensualidad", "Base", "Subtotal", "Monto", "Importe", "Total", "Pagado", "Saldo")), 2)
        iva_r = round(base_r * (iva_pct_sede / 100.0), 2)
        tot_r = round(base_r + iva_r, 2)
        com_r = round(_parse_money_col(("Comisión", "Comision")), 2)

        blq_r = str(row_ef.get("Bloque Actual") or row_ef.get("Ciclo") or row_ef.get("Bloque") or "Ciclo Activo")
        aff_r = str(row_ef.get("Socio Afiliado") or row_ef.get("Afiliado") or "Directo").strip() or "Directo"
        f_r = str(row_ef.get("Último Pago") or row_ef.get("Fecha Pago") or row_ef.get("Fecha Inicio") or hoy_dt).strip()
        ref_r = f"CEI-CARTERA-{mat_r}-{idx_r + 1}"

        movimientos.append({
            "Fecha / Periodo": f_r,
            "Referencia / Folio": ref_r,
            "Matrícula": mat_r,
            "Estudiante": est_r,
            "Base Ciclo ($ MXN)": base_r,
            f"IVA {iva_pct_sede:.0f}% ($ MXN)": iva_r,
            "Total IVA Incluido ($ MXN)": tot_r,
            "Canal": f"Cobranza Institucional CEI ({blq_r})",
            "Estatus": stat_norm,
            "Socio Afiliado": aff_r,
            "Comisión ($ MXN)": com_r,
            "Huella SHA-256": hashlib.sha256(f"{ref_r}|{est_r}|{tot_r:.2f}".encode("utf-8")).hexdigest()[:16] + "...",
        })

    # 4. KPIs Globales de Tesorería (combinando histórico auditado + online en vivo)
    ing_hist_ef = float(ef_global.get("ingresos_cobrados_hist") or 0.0)
    com_hist_ef = float(ef_global.get("comisiones_generadas_hist") or 0.0)
    ing_online_extra = sum(
        m["Total ($ MXN)"] for m in movimientos
        if m["Canal"].startswith("Pasarela") and m["Estatus"] == "Pagado / Conciliado"
    )
    ing_total_vivo = round(ing_hist_ef + ing_online_extra, 2)
    iva_total_vivo = round(ing_total_vivo - (ing_total_vivo / (1.0 + (iva_pct_sede / 100.0))), 2) if ing_total_vivo > 0 else 0.0
    neto_vivo = round(ing_total_vivo - com_hist_ef, 2)

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("💵 Ingreso Bruto Recaudado", f"${ing_total_vivo:,.2f} MXN", f"Online hoy: ${ing_online_extra:,.2f} MXN")
    k2.metric("🏦 Flujo Neto Operativo CEI", f"${neto_vivo:,.2f} MXN", f"Tasa cobranza: {ef_global.get('tasa_cobranza_pct', 0.0)}%")
    k3.metric(f"🧾 IVA Trasladado ({iva_pct_sede:.0f}%)", f"${iva_total_vivo:,.2f} MXN", "Desglose fiscal")
    k4.metric("🤝 Comisiones Afiliados", f"${com_hist_ef:,.2f} MXN", f"Al corriente: {int(ef_global.get('conteo_al_corriente') or 0)} alumnos")

    st.divider()
    st.markdown("#### 📜 Libro Mayor de Pagos, Cartera y Transacciones en Tiempo Real")

    # Si ef_global no cargó vía sys.modules, invocar importación directa como respaldo
    if not movimientos:
        try:
            import ceigrammarly as _cg_ef
            fn_ef_dir = getattr(_cg_ef, "generar_estado_financiero_global_pg", None)
            if callable(fn_ef_dir):
                ef_dir = fn_ef_dir() or {}
                for idx_r, row_ef in enumerate(ef_dir.get("rows") or []):
                    if not isinstance(row_ef, dict):
                        continue
                    mat_r = str(row_ef.get("ID / Matrícula") or row_ef.get("Matricula") or "S/M").strip()
                    est_r = str(row_ef.get("Estudiante") or row_ef.get("Usuario") or f"Alumno #{idx_r + 1}").strip()
                    stat_ef = str(row_ef.get("Estatus Financiero") or row_ef.get("Estatus") or "").strip()
                    stat_norm = (
                        "Pagado / Conciliado"
                        if ("Pagado" in stat_ef or "Corriente" in stat_ef)
                        else ("Moratorio / Vencido" if ("Moratorio" in stat_ef or "Vencid" in stat_ef) else "Pendiente en Tiempo")
                    )
                    base_r = 0.0
                    com_r = 0.0
                    for kc, rv in row_ef.items():
                        kl = str(kc).lower()
                        cn = re.sub(r"[^0-9.\-]", "", str(rv or "").replace(",", ""))
                        try:
                            vf = float(cn) if cn else 0.0
                            if "comisi" in kl:
                                com_r = max(com_r, vf)
                            elif any(w in kl for w in ("mensualidad", "base", "subtotal", "monto", "total", "pagado", "saldo")) and vf > 0 and base_r == 0.0:
                                base_r = vf
                        except Exception:
                            pass
                    iva_r = round(base_r * (iva_pct_sede / 100.0), 2)
                    tot_r = round(base_r + iva_r, 2)
                    ref_r = f"CEI-CARTERA-{mat_r}-{idx_r + 1}"
                    movimientos.append({
                        "Fecha / Periodo": str(row_ef.get("Último Pago") or hoy_dt),
                        "Referencia / Folio": ref_r,
                        "Matrícula": mat_r,
                        "Estudiante": est_r,
                        "Base Ciclo ($ MXN)": base_r,
                        f"IVA {iva_pct_sede:.0f}% ($ MXN)": iva_r,
                        "Total IVA Incluido ($ MXN)": tot_r,
                        "Canal": f"Cobranza Institucional CEI ({row_ef.get('Bloque Actual') or 'Ciclo Activo'})",
                        "Estatus": stat_norm,
                        "Socio Afiliado": str(row_ef.get("Socio Afiliado") or "Directo"),
                        "Comisión ($ MXN)": com_r,
                        "Huella SHA-256": hashlib.sha256(f"{ref_r}|{est_r}|{tot_r:.2f}".encode("utf-8")).hexdigest()[:16] + "...",
                    })
        except Exception:
            pass

    df_mov = pd.DataFrame(movimientos)
    if not df_mov.empty:
        if busq_tes:
            mask_t = (
                df_mov["Estudiante"].astype(str).str.lower().str.contains(busq_tes, na=False)
                | df_mov["Matrícula"].astype(str).str.lower().str.contains(busq_tes, na=False)
                | df_mov["Referencia / Folio"].astype(str).str.lower().str.contains(busq_tes, na=False)
            )
            df_mov = df_mov[mask_t]
        if fil_est != "Todos":
            df_mov = df_mov[df_mov["Estatus"] == fil_est]
        if fil_canal == "Pasarela en Línea (Tarjeta/SPEI/OXXO)":
            df_mov = df_mov[df_mov["Canal"].astype(str).str.contains("Pasarela", na=False)]
        elif fil_canal == "Cobranza Institucional CEI":
            df_mov = df_mov[df_mov["Canal"].astype(str).str.contains("Cobranza", na=False)]

    if df_mov.empty:
        if fil_canal == "Pasarela en Línea (Tarjeta/SPEI/OXXO)":
            st.info(
                "ℹ️ Aún no hay transacciones registradas por **Pasarela en Línea (Stripe / SPEI / OXXO)**. "
                "Selecciona **Todos los Canales** o **Cobranza Institucional CEI** para visualizar los pagos acreditados en el sistema."
            )
        else:
            st.info("ℹ️ No hay registros que coincidan con el filtro seleccionado.")
    else:
        st.dataframe(df_mov, width="stretch", hide_index=True)
        csv_tes = df_mov.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 Exportar Reporte Contable de Tesorería (CSV / Excel)",
            data=csv_tes,
            file_name=f"Tesoreria_Pagos_CEI_{hoy_dt}.csv",
            mime="text/csv",
            type="primary",
            width="stretch",
            key="btn_dl_treasury_csv",
        )



def ensure_dispersiones_comisiones_schema():
    """Crea la tabla inmutable cei_dispersiones_comisiones para auditoría fiscal y contable del Owner."""
    conn = _open_fin_pg()
    if not conn:
        return False
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cei_dispersiones_comisiones (
                        id SERIAL PRIMARY KEY,
                        folio_poliza TEXT UNIQUE NOT NULL,
                        socio_afiliado TEXT NOT NULL,
                        monto_dispersado_mxn NUMERIC(12, 2) NOT NULL,
                        metodo_dispersion TEXT DEFAULT 'Transferencia SPEI / Dispersión Directa Owner',
                        ejecutado_por TEXT NOT NULL,
                        notas_fiscales TEXT DEFAULT '',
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


def ejecutar_dispersion_comision_owner(
    socio_afiliado: str,
    monto_mxn: float,
    ejecutado_por: str,
    metodo_disp: str = "Transferencia SPEI / Dispersión Directa Owner",
) -> tuple[bool, str]:
    """Ejecuta y sella criptográficamente (SHA-256) una póliza de dispersión de comisiones para el Owner."""
    ensure_dispersiones_comisiones_schema()
    soc_clean = str(socio_afiliado or "").strip()
    monto_val = round(float(monto_mxn or 0.0), 2)
    if not soc_clean or soc_clean.lower() in ("directo", "sin afiliado", "ninguno") or monto_val <= 0:
        return False, "No hay saldo pendiente válido para dispersar a este socio afiliado."

    ahora_son = datetime.now(ZoneInfo("America/Hermosillo"))
    folio_pol = f"DISP-CEI-{ahora_son.strftime('%Y%m%d%H%M%S')}-{abs(hash(soc_clean)) % 1000:03d}"
    huella = hashlib.sha256(
        f"{folio_pol}|{soc_clean}|{monto_val:.2f}|{ejecutado_por}|CEI-OWNER-DISP".encode("utf-8")
    ).hexdigest()

    conn = _open_fin_pg()
    if not conn:
        return False, "Sin conexión activa a PostgreSQL."

    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO cei_dispersiones_comisiones (
                        folio_poliza, socio_afiliado, monto_dispersado_mxn,
                        metodo_dispersion, ejecutado_por, notas_fiscales, huella_sha256
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s);
                """, (
                    folio_pol,
                    soc_clean,
                    monto_val,
                    metodo_disp,
                    ejecutado_por,
                    f"Liquidación de comisiones devengadas corte {ahora_son.strftime('%Y-%m-%d %H:%M')} Sonora",
                    huella,
                ))
        return True, f"✅ Póliza **{folio_pol}** ejecutada por **`${monto_val:,.2f} MXN`** para **{soc_clean}** (SHA-256: `{huella[:16]}...`)."
    except Exception as e_d:
        return False, f"Error al registrar póliza de dispersión: {e_d}"
    finally:
        try:
            conn.close()
        except Exception:
            pass


def render_panel_dispersion_owner_cei(
    movimientos: list[dict],
    usuario_actual: str,
    is_owner: bool = False,
):
    """
    Módulo Exclusivo del Owner: Estado de Cuenta por Socio Afiliado, Dispersión en 1 Clic
    con disminución inmediata del pasivo pendiente e Historial de Pólizas Selladas SHA-256.
    """
    ensure_dispersiones_comisiones_schema()
    st.divider()
    st.markdown("### 👑 Centro de Dispersión de Comisiones a Socios Afiliados (Control Exclusivo Owner)")

    if not is_owner:
        st.info("🔒 La ejecución de dispersiones de comisiones está reservada exclusivamente al perfil **Owner**.")
        return

    # 1. Agrupar comisiones devengadas por Socio Afiliado desde los movimientos conciliados
    devengado_por_socio: dict[str, float] = {}
    alumnos_por_socio: dict[str, set] = {}
    for m in movimientos:
        soc = str(m.get("Socio Afiliado") or "Directo").strip()
        if not soc or soc.lower() in ("directo", "sin afiliado", "ninguno"):
            continue
        com_m = float(m.get("Comisión ($ MXN)") or 0.0)
        devengado_por_socio[soc] = round(devengado_por_socio.get(soc, 0.0) + com_m, 2)
        alumnos_por_socio.setdefault(soc, set()).add(str(m.get("Estudiante") or ""))

    # 2. Consultar dispersiones ya ejecutadas en PostgreSQL
    dispersado_por_socio: dict[str, float] = {}
    historial_polizas = []
    conn = _open_fin_pg()
    if conn:
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT folio_poliza, socio_afiliado, monto_dispersado_mxn,
                           metodo_dispersion, ejecutado_por, huella_sha256, created_at
                    FROM cei_dispersiones_comisiones
                    ORDER BY id DESC;
                """)
                for r in cur.fetchall():
                    soc_db = str(r[1] or "").strip()
                    m_db = round(float(r[2] or 0.0), 2)
                    dispersado_por_socio[soc_db] = round(dispersado_por_socio.get(soc_db, 0.0) + m_db, 2)
                    dt_p = r[6].astimezone(ZoneInfo("America/Hermosillo")) if r[6] else datetime.now(ZoneInfo("America/Hermosillo"))
                    historial_polizas.append({
                        "Fecha y Hora": dt_p.strftime("%Y-%m-%d %H:%M:%S"),
                        "Folio Póliza": str(r[0] or ""),
                        "Socio Afiliado": soc_db,
                        "Monto Dispersado ($ MXN)": m_db,
                        "Método": str(r[3] or ""),
                        "Autorizado Por": str(r[4] or ""),
                        "Sello SHA-256": str(r[5] or "")[:16] + "...",
                    })
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    todos_socios = sorted(set(devengado_por_socio.keys()) | set(dispersado_por_socio.keys()))
    if not todos_socios:
        st.info("ℹ️ Aún no hay socios afiliados con comisiones generadas.")
        return

    filas_estado_socios = []
    total_devengado_global = 0.0
    total_dispersado_global = 0.0
    total_pendiente_global = 0.0

    for soc in todos_socios:
        dev = round(devengado_por_socio.get(soc, 0.0), 2)
        disp = round(dispersado_por_socio.get(soc, 0.0), 2)
        pend = round(max(0.0, dev - disp), 2)
        total_devengado_global += dev
        total_dispersado_global += disp
        total_pendiente_global += pend
        filas_estado_socios.append({
            "Socio Afiliado": soc,
            "Alumnos Referidos": len(alumnos_por_socio.get(soc, set())),
            "Devengado Total ($ MXN)": dev,
            "Ya Dispersado ($ MXN)": disp,
            "Saldo Pendiente por Pagar ($ MXN)": pend,
            "Estatus": "✅ Liquidado ($0.00)" if pend <= 0.0 else "🟡 Pendiente de Dispersión",
        })

    c_d1, c_d2, c_d3 = st.columns(3)
    c_d1.metric("📈 Comisiones Devengadas Totales", f"${total_devengado_global:,.2f} MXN")
    c_d2.metric("✅ Comisiones Ya Dispersadas", f"${total_dispersado_global:,.2f} MXN")
    c_d3.metric(
        "⏳ Pasivo Pendiente por Dispersar",
        f"${total_pendiente_global:,.2f} MXN",
        "Disminuye al instante al dispersar",
    )

    st.dataframe(pd.DataFrame(filas_estado_socios), width="stretch", hide_index=True)

    # 3. Panel de Dispersión en Un Solo Clic
    socios_con_saldo = [f for f in filas_estado_socios if f["Saldo Pendiente por Pagar ($ MXN)"] > 0]
    if socios_con_saldo:
        st.markdown("#### ⚡ Ejecutar Dispersión en Un Solo Clic")
        for idx_s, item_s in enumerate(socios_con_saldo):
            soc_nom = item_s["Socio Afiliado"]
            saldo_p = item_s["Saldo Pendiente por Pagar ($ MXN)"]
            col_s1, col_s2, col_s3 = st.columns([1.8, 1.2, 1.4])
            with col_s1:
                st.write(f"🤝 **{soc_nom}** — Saldo pendiente: **`${saldo_p:,.2f} MXN`**")
            with col_s2:
                metodo_sel = st.selectbox(
                    "Canal:",
                    ["SPEI Bancario", "Transferencia Directa", "Efectivo / Caja"],
                    index=0,
                    label_visibility="collapsed",
                    key=f"sb_disp_met_{idx_s}_{soc_nom}",
                )
            with col_s3:
                if st.button(
                    f"💸 Dispersar ${saldo_p:,.2f} MXN",
                    type="primary",
                    width="stretch",
                    key=f"btn_disp_1click_{idx_s}_{soc_nom}",
                ):
                    ok_d, msg_d = ejecutar_dispersion_comision_owner(
                        socio_afiliado=soc_nom,
                        monto_mxn=saldo_p,
                        ejecutado_por=usuario_actual,
                        metodo_disp=metodo_sel,
                    )
                    if ok_d:
                        st.cache_data.clear()
                        st.success(msg_d)
                        st.rerun()
                    else:
                        st.error(msg_d)
    else:
        st.success("🏆 Todos los socios afiliados están liquidados al 100% (`$0.00 MXN` de pasivo pendiente).")

    if historial_polizas:
        with st.expander(f"📜 Historial de Pólizas de Dispersión Ejecutadas ({len(historial_polizas)})", expanded=False):
            df_pol = pd.DataFrame(historial_polizas)
            st.dataframe(df_pol, width="stretch", hide_index=True)
            fecha_hoy_str = str(datetime.now(ZoneInfo("America/Hermosillo")).date())
            st.download_button(
                label="📥 Descargar Pólizas de Dispersión Fiscal (CSV)",
                data=df_pol.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"Polizas_Dispersion_CEI_{fecha_hoy_str}.csv",
                mime="text/csv",
                key="btn_dl_polizas_disp_csv",
            )

