# ==============================================================================
# pwa_zumi_manifest.py — GENERADOR AUTOMÁTICO DE ICONOS PNG Y MANIFEST PWA (ZUMI)
# Career English Institute (CEI) • Cumplimiento PWABuilder Android (.APK)
# ==============================================================================
import json
import os
import streamlit.components.v1 as components

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:
    Image = None


def asegurar_iconos_y_manifest_zumi(
    base_url: str = "https://videollamadaceizumi.streamlit.app",
):
    """
    Genera automáticamente en ./static/ los iconos PNG reales (192x192 y 512x512),
    capturas PWA y manifest.json completo para que PWABuilder valide con Content-Type: image/png.
    """
    base_clean = str(base_url or "https://videollamadaceizumi.streamlit.app").strip().rstrip("/")
    os.makedirs("static", exist_ok=True)
    os.makedirs(".streamlit", exist_ok=True)

    # 1. Asegurar .streamlit/config.toml con enableStaticServing = true
    cfg_path = os.path.join(".streamlit", "config.toml")
    if not os.path.exists(cfg_path):
        with open(cfg_path, "w", encoding="utf-8") as f_cfg:
            f_cfg.write("[server]\nenableStaticServing = true\nheadless = true\n")
    else:
        with open(cfg_path, "r", encoding="utf-8") as f_rd:
            txt_cfg = f_rd.read()
        if "enableStaticServing" not in txt_cfg:
            with open(cfg_path, "a", encoding="utf-8") as f_ap:
                f_ap.write("\n[server]\nenableStaticServing = true\n")

    # 2. Generar iconos PNG reales (192x192, 512x512 y maskable 512x512)
    logo_fuente = None
    for cand_logo in ("static/LOGO CEI APP.png", "LOGO CEI APP.png", "static/logo.png"):
        if os.path.exists(cand_logo):
            logo_fuente = cand_logo
            break

    icon_specs = [
        ("zumi-icon-192.png", 192, False),
        ("zumi-icon-512.png", 512, False),
        ("zumi-maskable-512.png", 512, True),
    ]

    if Image is not None:
        for fname, size_px, is_mask in icon_specs:
            out_path = os.path.join("static", fname)
            canvas = Image.new("RGBA", (size_px, size_px), (15, 23, 42, 255))
            draw = ImageDraw.Draw(canvas)

            # Fondo degradado institucional azul CEI/ZUMI
            for y in range(size_px):
                ratio = y / max(1, size_px - 1)
                r = int(15 + (29 - 15) * ratio)
                g = int(23 + (78 - 23) * ratio)
                b = int(42 + (216 - 42) * ratio)
                draw.line([(0, y), (size_px, y)], fill=(r, g, b, 255))

            pad = int(size_px * (0.18 if is_mask else 0.08))
            draw.rounded_rectangle(
                [pad, pad, size_px - pad, size_px - pad],
                radius=int(size_px * 0.18),
                outline=(56, 189, 248, 255),
                width=max(4, size_px // 48),
            )

            if logo_fuente:
                try:
                    im_logo = Image.open(logo_fuente).convert("RGBA")
                    inner_s = int(size_px * (0.58 if is_mask else 0.72))
                    im_logo = im_logo.resize((inner_s, inner_s), Image.Resampling.LANCZOS)
                    pos_xy = ((size_px - inner_s) // 2, (size_px - inner_s) // 2)
                    canvas.paste(im_logo, pos_xy, im_logo)
                except Exception:
                    pass
            else:
                # Emblema vectorial ZUMI HD si no existe imagen externa
                cx, cy = size_px // 2, int(size_px * 0.44)
                cam_w, cam_h = int(size_px * 0.42), int(size_px * 0.26)
                draw.rounded_rectangle(
                    [cx - cam_w // 2, cy - cam_h // 2, cx + cam_w // 2, cy + cam_h // 2],
                    radius=int(size_px * 0.05),
                    fill=(255, 255, 255, 255),
                )
                lens_pts = [
                    (cx + cam_w // 2 + int(size_px * 0.02), cy - int(cam_h * 0.22)),
                    (cx + cam_w // 2 + int(size_px * 0.14), cy - int(cam_h * 0.42)),
                    (cx + cam_w // 2 + int(size_px * 0.14), cy + int(cam_h * 0.42)),
                    (cx + cam_w // 2 + int(size_px * 0.02), cy + int(cam_h * 0.22)),
                ]
                draw.polygon(lens_pts, fill=(56, 189, 248, 255))
                try:
                    font_z = ImageFont.load_default()
                    draw.text((int(size_px * 0.36), int(size_px * 0.68)), "ZUMI CEI", fill=(255, 255, 255, 255), font=font_z)
                except Exception:
                    pass

            canvas.save(out_path, format="PNG")

        # 3. Generar capturas de pantalla requeridas por PWABuilder (Desktop y Móvil)
        for scr_name, w_s, h_s in (
            ("zumi-screenshot-wide.png", 1280, 720),
            ("zumi-screenshot-mobile.png", 720, 1280),
        ):
            scr_path = os.path.join("static", scr_name)
            im_s = Image.new("RGB", (w_s, h_s), (11, 17, 32))
            dr_s = ImageDraw.Draw(im_s)
            dr_s.rectangle([0, 0, w_s, 96], fill=(29, 78, 216))
            dr_s.rectangle([48, 140, w_s - 48, h_s - 120], outline=(56, 189, 248), width=4)
            im_s.save(scr_path, format="PNG")

    # 4. Escribir static/manifest.json completo (estándar W3C + PWABuilder)
    manifest_data = {
        "id": "/?source=pwa",
        "name": "ZUMI — Videollamadas Oficiales CEI",
        "short_name": "ZUMI CEI",
        "description": "Plataforma oficial de aulas virtuales HD en tiempo real de Career English Institute (CEI).",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#0f172a",
        "theme_color": "#1d4ed8",
        "lang": "es-MX",
        "dir": "ltr",
        "categories": ["education", "communication", "productivity"],
        "icons": [
            {
                "src": f"{base_clean}/app/static/zumi-icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": f"{base_clean}/app/static/zumi-icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": f"{base_clean}/app/static/zumi-maskable-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
        "screenshots": [
            {
                "src": f"{base_clean}/app/static/zumi-screenshot-wide.png",
                "sizes": "1280x720",
                "type": "image/png",
                "form_factor": "wide",
                "label": "Aula Virtual HD ZUMI — Vista Escritorio",
            },
            {
                "src": f"{base_clean}/app/static/zumi-screenshot-mobile.png",
                "sizes": "720x1280",
                "type": "image/png",
                "form_factor": "narrow",
                "label": "Aula Virtual HD ZUMI — Vista Móvil",
            },
        ],
    }

    manifest_path = os.path.join("static", "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f_man:
        json.dump(manifest_data, f_man, ensure_ascii=False, indent=2)

    # 5. Inyectar <link rel="manifest"> en el <head> del documento principal
    manifest_url = f"{base_clean}/app/static/manifest.json"
    icon_192_url = f"{base_clean}/app/static/zumi-icon-192.png"
    components.html(
        f"""
        <script>
        (function() {{
          try {{
            const doc = window.parent.document;
            let linkM = doc.querySelector('link[rel="manifest"]');
            if (!linkM) {{
              linkM = doc.createElement('link');
              linkM.rel = 'manifest';
              doc.head.appendChild(linkM);
            }}
            linkM.href = '{manifest_url}';

            let linkIcon = doc.querySelector('link[rel="apple-touch-icon"]');
            if (!linkIcon) {{
              linkIcon = doc.createElement('link');
              linkIcon.rel = 'apple-touch-icon';
              doc.head.appendChild(linkIcon);
            }}
            linkIcon.href = '{icon_192_url}';
          }} catch (e) {{}}
        }})();
        </script>
        """,
        height=0,
    )
