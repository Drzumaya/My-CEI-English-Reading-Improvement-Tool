import streamlit as st


def es_workspace_zumi_activo() -> bool:
    if st.session_state.get("active_stage_5") != "PORTAL":
        return False
    adm_ws = str(st.session_state.get("active_admin_workspace") or "")
    est_ws = str(st.session_state.get("active_student_workspace") or "")
    return ("ZUMI" in adm_ws) or ("ZUMI" in est_ws)


def debe_renderizar_zumi_arriba() -> bool:
    return es_workspace_zumi_activo() and bool(
        st.session_state.get("zumi_panel_central_activo", False)
    )


def despachar_zumi_si_aplica(
    usuario_actual: str,
    rol_actual: str,
    is_owner: bool,
    es_docente_o_admin: bool,
    forzar_sin_stop: bool = False,
) -> bool:
    """Renderiza ZUMI y detiene el resto del portal salvo que el panel central esté abierto."""
    import zumi_videollamadas_cei

    zumi_videollamadas_cei.render_centro_zumi_cei(
        usuario_actual=usuario_actual,
        rol_actual=rol_actual,
        is_owner=is_owner,
        es_docente_o_admin=es_docente_o_admin,
    )
    if not forzar_sin_stop and not st.session_state.get("zumi_panel_central_activo", False):
        st.stop()
    return True
