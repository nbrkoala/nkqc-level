"""Gera o ícone oficial do NKQC Level (SVG -> PNG 1024 -> ICO/ICNS).

Uso:
    python scripts/make_icon.py

Saídas em assets/:
    icon.svg   arte vetorial (fonte)
    icon.png   1024x1024 RGBA
    icon.ico   Windows (16..256)
    icon.icns  macOS
"""

from __future__ import annotations

import io
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)

W = H = 1024


def polar(cx: float, cy: float, r: float, deg: float) -> tuple[float, float]:
    rad = math.radians(deg)
    return cx + r * math.cos(rad), cy + r * math.sin(rad)


def arc(cx: float, cy: float, r: float, a0: float, a1: float) -> str:
    x0, y0 = polar(cx, cy, r, a0)
    x1, y1 = polar(cx, cy, r, a1)
    large = 1 if abs(a1 - a0) > 180 else 0
    sweep = 1 if a1 > a0 else 0
    return f"M {x0:.1f} {y0:.1f} A {r} {r} 0 {large} {sweep} {x1:.1f} {y1:.1f}"


def encoder(cx: float, cy: float, index: int) -> str:
    parts: list[str] = []
    # sombra de contato
    parts.append(
        f'<ellipse cx="{cx}" cy="{cy + 62}" rx="60" ry="10" fill="#000000" '
        f'opacity="0.55" filter="url(#blur4)"/>'
    )
    # arruela de LED (recorte escuro)
    parts.append(
        f'<circle cx="{cx}" cy="{cy}" r="66" fill="#0a0c10" stroke="#333944" stroke-width="2"/>'
    )
    parts.append(
        f'<circle cx="{cx}" cy="{cy}" r="63" fill="none" stroke="#000000" stroke-width="3" opacity="0.7"/>'
    )
    # LEDs ao redor (brancos acesos / apagados)
    on_count = (3, 5, 4, 6)[index % 4]
    for i in range(8):
        angle = -90 + i * 45
        lx, ly = polar(cx, cy, 58, angle)
        if i < on_count:
            parts.append(
                f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="3.4" fill="#F5F5F5" filter="url(#ledGlow)"/>'
            )
            parts.append(f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="2.4" fill="#FFFFFF"/>')
        else:
            parts.append(
                f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="3" fill="#3a404b" stroke="#20242b" stroke-width="1"/>'
            )
    # anel metálico recartilhado
    parts.append(
        f'<circle cx="{cx}" cy="{cy}" r="49" fill="#1b1e24" stroke="url(#silverRing)" stroke-width="10"/>'
    )
    parts.append(
        f'<circle cx="{cx}" cy="{cy}" r="49" fill="none" stroke="#1b1d22" stroke-width="11" '
        f'stroke-dasharray="4.6 4.1" opacity="0.55"/>'
    )
    parts.append(
        f'<circle cx="{cx}" cy="{cy}" r="54" fill="none" stroke="#ffffff" stroke-width="1" opacity="0.18"/>'
    )
    # bisel interno
    parts.append(
        f'<circle cx="{cx}" cy="{cy}" r="42" fill="#0e1014" stroke="#5b6470" stroke-width="2" opacity="0.9"/>'
    )
    # tampa escura do encoder
    parts.append(
        f'<circle cx="{cx}" cy="{cy}" r="38" fill="url(#knobCap)"/>'
    )
    parts.append(
        f'<circle cx="{cx}" cy="{cy}" r="37" fill="none" stroke="#000000" stroke-width="2" opacity="0.55"/>'
    )
    # brilho superior esquerdo
    parts.append(
        f'<path d="{arc(cx, cy, 30, 195, 265)}" fill="none" stroke="#ffffff" '
        f'stroke-width="3" stroke-linecap="round" opacity="0.35"/>'
    )
    # indicador
    parts.append(
        f'<line x1="{cx}" y1="{cy - 31}" x2="{cx}" y2="{cy - 15}" stroke="#E5E7EB" '
        f'stroke-width="4" stroke-linecap="round" opacity="0.9"/>'
    )
    parts.append(
        f'<circle cx="{cx}" cy="{cy}" r="5" fill="#3A3F47" stroke="#111827" stroke-width="2"/>'
    )
    return "\n".join(parts)


def screw(cx: float, cy: float, r: float = 7.5) -> str:
    return (
        f'<g>'
        f'<circle cx="{cx}" cy="{cy + 1.2}" r="{r}" fill="#000000" opacity="0.35"/>'
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#steel)" stroke="#4b5563" stroke-width="1"/>'
        f'<line x1="{cx - r * 0.55:.1f}" y1="{cy - r * 0.35:.1f}" x2="{cx + r * 0.55:.1f}" '
        f'y2="{cy + r * 0.35:.1f}" stroke="#1f2937" stroke-width="2" stroke-linecap="round"/>'
        f'<path d="{arc(cx, cy, r - 2.2, 200, 275)}" fill="none" stroke="#ffffff" '
        f'stroke-width="1.2" opacity="0.7" stroke-linecap="round"/>'
        f'</g>'
    )


def build_svg() -> str:
    # ------------------------------------------------------------ geometria
    body_x, body_y, body_w, body_h, body_r = 120.0, 236.0, 784.0, 212.0, 28.0
    vial_x, vial_y, vial_w, vial_h = 330.0, 286.0, 364.0, 80.0
    bubble_cx, bubble_cy = 512.0, vial_y + vial_h / 2

    # escala em dB (simétrica em torno de 512)
    scale = [
        ("-12 dB", 256.0),
        ("-6 dB", 360.0),
        ("0 dB", 512.0),
        ("+6 dB", 664.0),
        ("+12 dB", 768.0),
    ]

    # forma de onda estilizada no display
    wave_pts: list[tuple[float, float]] = []
    x0, x1, wy = 222.0, 604.0, 598.0
    steps = 64
    for i in range(steps + 1):
        t = i / steps
        x = x0 + (x1 - x0) * t
        envelope = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * math.pi * 2.0 - 0.6))
        y = wy - math.sin(t * math.pi * 2 * 3.1) * 30 * envelope - math.sin(t * math.pi * 2 * 7.3) * 9 * envelope
        wave_pts.append((x, y))
    wave_path = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in wave_pts)

    # barras do VU
    vu_heights = [30, 44, 58, 72, 64, 80, 92, 76, 88, 98, 86, 104]
    vu_bars: list[str] = []
    bar_w, bar_gap, bar_base = 10.0, 5.0, 644.0
    vu_x = 640.0
    for i, hgt in enumerate(vu_heights):
        x = vu_x + i * (bar_w + bar_gap)
        if i >= 11:
            fill = "#FACC15"
        elif i >= 8:
            fill = "#A3E635"
        elif i >= 5:
            fill = "#D1D5DB"
        else:
            fill = "#8b93a0"
        vu_bars.append(
            f'<rect x="{x:.1f}" y="{bar_base - hgt:.1f}" width="{bar_w}" height="{hgt}" rx="2" fill="{fill}" opacity="0.95"/>'
        )
        # segmentos apagados acima
        for seg in range(1, 3):
            sy = bar_base - hgt - seg * 13
            if sy > 548:
                vu_bars.append(
                    f'<rect x="{x:.1f}" y="{sy:.1f}" width="{bar_w}" height="7" rx="1.5" fill="#2a2f38"/>'
                )

    # encoders (4 footswitches giratórios)
    encoders = "\n".join(
        encoder(cx, 792.0, i) for i, cx in enumerate((262.0, 428.0, 596.0, 762.0))
    )

    # escala gravada
    scale_svg: list[str] = []
    for label, sx in scale:
        is_zero = label == "0 dB"
        scale_svg.append(
            f'<line x1="{sx}" y1="{384 if is_zero else 388}" x2="{sx}" y2="{398}" '
            f'stroke="#3b2f0b" stroke-width="{4 if is_zero else 3}" stroke-linecap="round" opacity="0.8"/>'
        )
        if is_zero:
            scale_svg.append(
                f'<path d="M {sx - 9} 372 L {sx + 9} 372 L {sx} 386 Z" fill="#3b2f0b" opacity="0.85"/>'
            )
        # texto em baixo-relevo: sombra clara deslocada + gravação escura
        scale_svg.append(
            f'<text x="{sx}" y="421.2" text-anchor="middle" font-family="Bahnschrift, \'Segoe UI\', Arial, sans-serif" '
            f'font-size="22" font-weight="700" letter-spacing="0.5" fill="#FEF08A" opacity="0.55">{label}</text>'
        )
        scale_svg.append(
            f'<text x="{sx}" y="419" text-anchor="middle" font-family="Bahnschrift, \'Segoe UI\', Arial, sans-serif" '
            f'font-size="22" font-weight="700" letter-spacing="0.5" fill="#3b2f0b" opacity="0.92">{label}</text>'
        )

    # jacks e XLR no painel superior
    jacks = []
    for jx in (318.0, 382.0):
        jacks.append(
            f'<circle cx="{jx}" cy="198" r="23" fill="#0a0c10" stroke="url(#silverRing)" stroke-width="6"/>'
        )
        jacks.append(
            f'<circle cx="{jx}" cy="198" r="15" fill="#05070a" stroke="#000000" stroke-width="2"/>'
        )
        jacks.append(
            f'<circle cx="{jx}" cy="198" r="6.5" fill="#000000" stroke="#5b6470" stroke-width="1.5"/>'
        )
        jacks.append(
            f'<path d="{arc(jx, 198, 19, 200, 260)}" fill="none" stroke="#ffffff" stroke-width="2" opacity="0.45" stroke-linecap="round"/>'
        )
    xlr_x, xlr_y = 708.0, 196.0
    xlr = [
        f'<circle cx="{xlr_x}" cy="{xlr_y}" r="27" fill="#0a0c10" stroke="url(#silverRing)" stroke-width="6"/>',
        f'<circle cx="{xlr_x}" cy="{xlr_y}" r="19" fill="#05070a" stroke="#000000" stroke-width="2"/>',
    ]
    for angle in (-90, 30, 150):
        px, py = polar(xlr_x, xlr_y, 8.5, angle)
        xlr.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.6" fill="#D1D5DB" stroke="#4b5563" stroke-width="1"/>')
    xlr.append(
        f'<path d="{arc(xlr_x, xlr_y, 23, 200, 260)}" fill="none" stroke="#ffffff" stroke-width="2" opacity="0.45" stroke-linecap="round"/>'
    )

    # parafusos do nível
    screws = "\n".join(
        screw(sx, sy) for sx, sy in ((238.0, 261.0), (786.0, 261.0), (158.0, 421.0), (866.0, 421.0))
    )

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
  <linearGradient id="bgGrad" x1="0" y1="0" x2="0.35" y2="1">
    <stop offset="0" stop-color="#262a31"/>
    <stop offset="0.45" stop-color="#15171c"/>
    <stop offset="1" stop-color="#0a0b0e"/>
  </linearGradient>
  <radialGradient id="bgGlow" cx="0.28" cy="0.16" r="0.85">
    <stop offset="0" stop-color="#4b5563" stop-opacity="0.55"/>
    <stop offset="0.5" stop-color="#2b3038" stop-opacity="0.18"/>
    <stop offset="1" stop-color="#000000" stop-opacity="0"/>
  </radialGradient>
  <linearGradient id="rimGrad" x1="0" y1="0" x2="0.7" y2="1">
    <stop offset="0" stop-color="#8b95a3"/>
    <stop offset="0.35" stop-color="#3a3f47"/>
    <stop offset="0.75" stop-color="#15171b"/>
    <stop offset="1" stop-color="#2a2f37"/>
  </linearGradient>
  <linearGradient id="topRim" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="#ffffff" stop-opacity="0"/>
    <stop offset="0.3" stop-color="#ffffff" stop-opacity="0.35"/>
    <stop offset="0.7" stop-color="#ffffff" stop-opacity="0.12"/>
    <stop offset="1" stop-color="#ffffff" stop-opacity="0"/>
  </linearGradient>

  <pattern id="baseHatch" width="14" height="14" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
    <line x1="0" y1="0" x2="0" y2="14" stroke="#ffffff" stroke-opacity="0.035" stroke-width="2"/>
  </pattern>
  <pattern id="brushed" width="6" height="6" patternUnits="userSpaceOnUse">
    <line x1="0" y1="0.5" x2="6" y2="0.5" stroke="#ffffff" stroke-opacity="0.05" stroke-width="1"/>
  </pattern>
  <pattern id="brushedYellow" width="7" height="7" patternUnits="userSpaceOnUse">
    <line x1="0" y1="0.5" x2="7" y2="0.5" stroke="#7c4a03" stroke-opacity="0.08" stroke-width="1"/>
  </pattern>

  <linearGradient id="chassisTop" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#565d68"/>
    <stop offset="0.35" stop-color="#3a3f47"/>
    <stop offset="1" stop-color="#262a31"/>
  </linearGradient>
  <linearGradient id="chassisFront" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#3d434c"/>
    <stop offset="0.12" stop-color="#2b3038"/>
    <stop offset="0.55" stop-color="#1e2127"/>
    <stop offset="0.9" stop-color="#15171b"/>
    <stop offset="1" stop-color="#0d0f12"/>
  </linearGradient>
  <radialGradient id="chassisSheen" cx="0.25" cy="0.2" r="0.9">
    <stop offset="0" stop-color="#ffffff" stop-opacity="0.14"/>
    <stop offset="0.55" stop-color="#ffffff" stop-opacity="0.03"/>
    <stop offset="1" stop-color="#000000" stop-opacity="0.25"/>
  </radialGradient>

  <linearGradient id="silverRing" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#F3F4F6"/>
    <stop offset="0.3" stop-color="#D1D5DB"/>
    <stop offset="0.6" stop-color="#9CA3AF"/>
    <stop offset="0.85" stop-color="#6b7280"/>
    <stop offset="1" stop-color="#D1D5DB"/>
  </linearGradient>
  <linearGradient id="steel" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#F3F4F6"/>
    <stop offset="0.5" stop-color="#9CA3AF"/>
    <stop offset="1" stop-color="#4b5563"/>
  </linearGradient>
  <radialGradient id="knobCap" cx="0.35" cy="0.28" r="0.85">
    <stop offset="0" stop-color="#59616d"/>
    <stop offset="0.45" stop-color="#333841"/>
    <stop offset="1" stop-color="#121418"/>
  </radialGradient>

  <linearGradient id="screenGrad" x1="0" y1="0" x2="0.4" y2="1">
    <stop offset="0" stop-color="#11161d"/>
    <stop offset="0.5" stop-color="#080b0f"/>
    <stop offset="1" stop-color="#04060a"/>
  </linearGradient>

  <linearGradient id="yellowBody" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#FEF08A"/>
    <stop offset="0.06" stop-color="#FDE047"/>
    <stop offset="0.16" stop-color="#FACC15"/>
    <stop offset="0.55" stop-color="#EAB308"/>
    <stop offset="0.88" stop-color="#CA8A04"/>
    <stop offset="1" stop-color="#9a6703"/>
  </linearGradient>
  <linearGradient id="yellowSide" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="#7c4a03" stop-opacity="0.55"/>
    <stop offset="0.06" stop-color="#7c4a03" stop-opacity="0"/>
    <stop offset="0.94" stop-color="#7c4a03" stop-opacity="0"/>
    <stop offset="1" stop-color="#7c4a03" stop-opacity="0.55"/>
  </linearGradient>
  <linearGradient id="rubberGrad" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#3b4350"/>
    <stop offset="0.25" stop-color="#222831"/>
    <stop offset="0.6" stop-color="#111827"/>
    <stop offset="1" stop-color="#080b10"/>
  </linearGradient>

  <linearGradient id="liquidGrad" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#D9F99D"/>
    <stop offset="0.22" stop-color="#A3E635"/>
    <stop offset="0.62" stop-color="#84CC16"/>
    <stop offset="1" stop-color="#4d7c0f"/>
  </linearGradient>
  <radialGradient id="liquidGlow" cx="0.5" cy="0.5" r="0.5">
    <stop offset="0" stop-color="#F7FEE7" stop-opacity="0.85"/>
    <stop offset="0.45" stop-color="#BEF264" stop-opacity="0.5"/>
    <stop offset="1" stop-color="#84CC16" stop-opacity="0"/>
  </radialGradient>
  <radialGradient id="bubbleGrad" cx="0.4" cy="0.35" r="0.75">
    <stop offset="0" stop-color="#ffffff" stop-opacity="0.98"/>
    <stop offset="0.55" stop-color="#F3F4F6" stop-opacity="0.88"/>
    <stop offset="0.85" stop-color="#D1D5DB" stop-opacity="0.62"/>
    <stop offset="1" stop-color="#9CA3AF" stop-opacity="0.35"/>
  </radialGradient>
  <linearGradient id="glassShine" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#ffffff" stop-opacity="0.75"/>
    <stop offset="0.5" stop-color="#ffffff" stop-opacity="0.08"/>
    <stop offset="1" stop-color="#ffffff" stop-opacity="0.35"/>
  </linearGradient>

  <filter id="blur4" x="-60%" y="-120%" width="220%" height="340%">
    <feGaussianBlur stdDeviation="4"/>
  </filter>
  <filter id="blur10" x="-40%" y="-80%" width="180%" height="260%">
    <feGaussianBlur stdDeviation="10"/>
  </filter>
  <filter id="blur18" x="-40%" y="-80%" width="180%" height="260%">
    <feGaussianBlur stdDeviation="18"/>
  </filter>
  <filter id="glow" x="-40%" y="-120%" width="180%" height="340%">
    <feGaussianBlur stdDeviation="5"/>
  </filter>
  <filter id="ledGlow" x="-250%" y="-250%" width="600%" height="600%">
    <feGaussianBlur stdDeviation="2.2" result="b"/>
    <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
  </filter>

  <clipPath id="clipBase">
    <rect x="36" y="32" width="952" height="952" rx="224"/>
  </clipPath>
  <clipPath id="clipChassisFront">
    <path d="M 162 258 H 862 Q 884 258 884 280 V 846 Q 884 892 838 892 H 186 Q 140 892 140 846 V 280 Q 140 258 162 258 Z"/>
  </clipPath>
  <clipPath id="clipYellow">
    <rect x="{body_x}" y="{body_y}" width="{body_w}" height="{body_h}" rx="{body_r}"/>
  </clipPath>
  <clipPath id="clipVial">
    <rect x="{vial_x}" y="{vial_y}" width="{vial_w}" height="{vial_h}" rx="40"/>
  </clipPath>
  <clipPath id="clipScreen">
    <rect x="186" y="486" width="652" height="176" rx="22"/>
  </clipPath>
</defs>

<!-- ============================== BASE SQUIRCLE ============================== -->
<rect x="50" y="58" width="924" height="924" rx="224" fill="#000000" opacity="0.6" filter="url(#blur18)"/>
<rect x="36" y="32" width="952" height="952" rx="224" fill="url(#bgGrad)"/>
<g clip-path="url(#clipBase)">
  <rect x="36" y="32" width="952" height="952" fill="url(#bgGlow)"/>
  <rect x="36" y="32" width="952" height="952" fill="url(#baseHatch)"/>
  <!-- vinheta inferior -->
  <rect x="36" y="700" width="952" height="284" fill="#000000" opacity="0.22"/>
</g>
<rect x="37.5" y="33.5" width="949" height="949" rx="222.5" fill="none" stroke="url(#rimGrad)" stroke-width="3"/>
<rect x="41" y="37" width="942" height="942" rx="219" fill="none" stroke="url(#topRim)" stroke-width="2"/>

<!-- ============================== QUAD CORTEX ============================== -->
<!-- sombra de contato na base -->
<ellipse cx="512" cy="906" rx="330" ry="30" fill="#000000" opacity="0.65" filter="url(#blur10)"/>

<!-- painel superior (traseira) com jacks e XLR -->
<path d="M 252 150 L 772 150 Q 788 150 791 166 L 884 260 L 140 260 L 233 166 Q 236 150 252 150 Z" fill="url(#chassisTop)"/>
<path d="M 252 150 L 772 150" fill="none" stroke="#ffffff" stroke-width="2.5" opacity="0.4" stroke-linecap="round"/>
<path d="M 244 158 L 158 254" fill="none" stroke="#ffffff" stroke-width="2" opacity="0.22" stroke-linecap="round"/>
{"".join(jacks)}
{"".join(xlr)}
{screw(262, 172, 5.5)}
{screw(760, 172, 5.5)}

<!-- corpo frontal -->
<path d="M 162 258 H 862 Q 884 258 884 280 V 846 Q 884 892 838 892 H 186 Q 140 892 140 846 V 280 Q 140 258 162 258 Z" fill="url(#chassisFront)"/>
<g clip-path="url(#clipChassisFront)">
  <rect x="140" y="258" width="744" height="634" fill="url(#chassisSheen)"/>
  <rect x="140" y="258" width="744" height="634" fill="url(#brushed)" opacity="0.7"/>
  <!-- faixa de reflexo diagonal -->
  <path d="M 140 430 L 420 258 L 560 258 L 140 560 Z" fill="#ffffff" opacity="0.035"/>
  <!-- friso inferior -->
  <rect x="140" y="862" width="744" height="30" fill="#000000" opacity="0.35"/>
  <line x1="140" y1="862" x2="884" y2="862" stroke="#ffffff" stroke-width="1.5" opacity="0.12"/>
</g>
<!-- chanfros do corpo -->
<path d="M 162 259.5 H 862" fill="none" stroke="#ffffff" stroke-width="2.5" opacity="0.32" stroke-linecap="round"/>
<path d="M 142 846 V 282" fill="none" stroke="#ffffff" stroke-width="2" opacity="0.14" stroke-linecap="round"/>
<path d="M 882 846 V 282" fill="none" stroke="#ffffff" stroke-width="1.5" opacity="0.10" stroke-linecap="round"/>

<!-- display de vidro -->
<rect x="182" y="482" width="660" height="184" rx="26" fill="#000000" opacity="0.55" filter="url(#blur4)"/>
<rect x="186" y="486" width="652" height="176" rx="22" fill="url(#screenGrad)" stroke="#4b5563" stroke-width="2"/>
<rect x="189" y="489" width="646" height="170" rx="19" fill="none" stroke="#000000" stroke-width="3"/>
<g clip-path="url(#clipScreen)">
  <path d="M 186 560 L 430 486 L 520 486 L 186 630 Z" fill="#ffffff" opacity="0.05"/>
  <path d="M 560 486 L 838 560 L 838 590 L 500 486 Z" fill="#ffffff" opacity="0.025"/>
  <line x1="216" y1="598" x2="610" y2="598" stroke="#3a3f47" stroke-width="1.5" opacity="0.7"/>
  <line x1="216" y1="598" x2="610" y2="598" stroke="#4b5563" stroke-width="1" stroke-dasharray="2 10" opacity="0.7"/>
  <path d="{wave_path}" fill="none" stroke="#A3E635" stroke-width="9" opacity="0.35" filter="url(#glow)"/>
  <path d="{wave_path}" fill="none" stroke="#BEF264" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
  {"".join(vu_bars)}
  <line x1="216" y1="540" x2="808" y2="540" stroke="#3a3f47" stroke-width="1.5" opacity="0.8"/>
  <text x="216" y="527" font-family="Bahnschrift, 'Segoe UI', Arial, sans-serif" font-size="27" font-weight="700" letter-spacing="4" fill="#E5E7EB">NKQC LEVEL</text>
  <text x="808" y="526" text-anchor="end" font-family="Consolas, 'Courier New', monospace" font-size="21" font-weight="700" fill="#A3E635">0.0 dB</text>
  <text x="216" y="651" font-family="Consolas, 'Courier New', monospace" font-size="15" fill="#9CA3AF" letter-spacing="1">SCENE A  ·  -0.6 dBFS</text>
</g>
<rect x="187.5" y="487.5" width="649" height="173" rx="21" fill="none" stroke="#ffffff" stroke-width="1.5" opacity="0.14"/>

<!-- footswitches / encoders -->
{encoders}

<!-- ============================== NÍVEL DE PEDREIRO ============================== -->
<!-- sombra projetada do nível sobre o corpo e a base -->
<rect x="62" y="252" width="900" height="220" rx="40" fill="#000000" opacity="0.6" filter="url(#blur10)"/>
<rect x="80" y="430" width="864" height="34" rx="17" fill="#000000" opacity="0.45" filter="url(#blur10)"/>

<!-- corpo amarelo -->
<rect x="{body_x}" y="{body_y}" width="{body_w}" height="{body_h}" rx="{body_r}" fill="url(#yellowBody)"/>
<g clip-path="url(#clipYellow)">
  <rect x="{body_x}" y="{body_y}" width="{body_w}" height="{body_h}" fill="url(#brushedYellow)"/>
  <rect x="{body_x}" y="{body_y}" width="{body_w}" height="{body_h}" fill="url(#yellowSide)"/>
  <!-- chanfro superior -->
  <rect x="{body_x}" y="{body_y}" width="{body_w}" height="12" fill="#FEF9C3" opacity="0.65"/>
  <line x1="{body_x}" y1="{body_y + 12.5}" x2="{body_x + body_w}" y2="{body_y + 12.5}" stroke="#ffffff" stroke-width="1.5" opacity="0.35"/>
  <!-- parte inferior mais escura -->
  <rect x="{body_x}" y="{body_y + body_h - 18}" width="{body_w}" height="18" fill="#7c4a03" opacity="0.45"/>
  <!-- friso interno -->
  <rect x="134" y="252" width="756" height="180" rx="18" fill="none" stroke="#a16207" stroke-width="2.5" opacity="0.65"/>
  <rect x="135" y="253" width="754" height="178" rx="17" fill="none" stroke="#FEF08A" stroke-width="1.5" opacity="0.35"/>
  <!-- reflexo de estúdio no canto superior esquerdo -->
  <ellipse cx="300" cy="250" rx="260" ry="46" fill="#ffffff" opacity="0.18" filter="url(#blur10)"/>
</g>

<!-- ampola vertical secundária (extremidade esquerda) -->
<rect x="154" y="258" width="54" height="102" rx="25" fill="#1F2937" stroke="#0b0f17" stroke-width="2.5"/>
<rect x="158" y="262" width="46" height="94" rx="21" fill="none" stroke="#4b5563" stroke-width="1.5" opacity="0.6"/>
<rect x="170" y="266" width="22" height="86" rx="11" fill="url(#liquidGrad)"/>
<ellipse cx="181" cy="300" rx="10" ry="16" fill="url(#liquidGlow)" opacity="0.75"/>
<line x1="171" y1="300" x2="191" y2="300" stroke="#111827" stroke-width="3.5" stroke-linecap="round" opacity="0.9"/>
<line x1="171" y1="320" x2="191" y2="320" stroke="#111827" stroke-width="3.5" stroke-linecap="round" opacity="0.9"/>
<circle cx="181" cy="310" r="9.5" fill="url(#bubbleGrad)" stroke="#65A30D" stroke-width="1.2" stroke-opacity="0.6"/>
<ellipse cx="178" cy="306.5" rx="3.2" ry="2.2" fill="#ffffff" opacity="0.95"/>
<rect x="172.5" y="268" width="4" height="82" rx="2" fill="#ffffff" opacity="0.45"/>

<!-- brilho do líquido sobre o corpo amarelo -->
<ellipse cx="512" cy="326" rx="250" ry="86" fill="#BEF264" opacity="0.16" filter="url(#blur18)"/>

<!-- ampola principal (vial) -->
<rect x="302" y="272" width="420" height="108" rx="54" fill="#1F2937" stroke="#0b0f17" stroke-width="3"/>
<rect x="307" y="277" width="410" height="98" rx="49" fill="none" stroke="#4b5563" stroke-width="2" opacity="0.55"/>
<rect x="{vial_x}" y="{vial_y}" width="{vial_w}" height="{vial_h}" rx="40" fill="#2f3a12"/>
<g clip-path="url(#clipVial)">
  <rect x="{vial_x}" y="{vial_y}" width="{vial_w}" height="{vial_h}" fill="url(#liquidGrad)"/>
  <!-- profundidade nas extremidades -->
  <rect x="{vial_x}" y="{vial_y}" width="46" height="{vial_h}" fill="#365314" opacity="0.55"/>
  <rect x="{vial_x + vial_w - 46}" y="{vial_y}" width="46" height="{vial_h}" fill="#365314" opacity="0.55"/>
  <!-- brilho do líquido ao redor da bolha -->
  <ellipse cx="{bubble_cx}" cy="{bubble_cy}" rx="150" ry="44" fill="url(#liquidGlow)"/>
  <!-- marcas de medição -->
  <rect x="{bubble_cx - 62}" y="{vial_y + 8}" width="6" height="{vial_h - 16}" rx="3" fill="#111827" opacity="0.92"/>
  <rect x="{bubble_cx + 56}" y="{vial_y + 8}" width="6" height="{vial_h - 16}" rx="3" fill="#111827" opacity="0.92"/>
  <!-- bolha de ar centralizada -->
  <ellipse cx="{bubble_cx}" cy="{bubble_cy}" rx="31" ry="30" fill="#F7FEE7" opacity="0.45" filter="url(#glow)"/>
  <ellipse cx="{bubble_cx}" cy="{bubble_cy}" rx="26" ry="25" fill="url(#bubbleGrad)" stroke="#4d7c0f" stroke-width="1.6" stroke-opacity="0.55"/>
  <ellipse cx="{bubble_cx - 8}" cy="{bubble_cy - 9}" rx="9" ry="5.5" fill="#ffffff" opacity="0.98" transform="rotate(-25 {bubble_cx - 8} {bubble_cy - 9})"/>
  <path d="{arc(bubble_cx, bubble_cy, 20, 35, 130)}" fill="none" stroke="#ffffff" stroke-width="2.2" opacity="0.55" stroke-linecap="round"/>
  <!-- reflexos do vidro -->
  <rect x="{vial_x + 10}" y="{vial_y + 5}" width="{vial_w - 20}" height="11" rx="5.5" fill="#ffffff" opacity="0.62"/>
  <rect x="{vial_x + 26}" y="{vial_y + 8}" width="140" height="4" rx="2" fill="#ffffff" opacity="0.9"/>
  <rect x="{vial_x + 12}" y="{vial_y + vial_h - 12}" width="{vial_w - 24}" height="6" rx="3" fill="#ffffff" opacity="0.3"/>
  <path d="M {vial_x + 60} {vial_y} L {vial_x + 92} {vial_y} L {vial_x + 46} {vial_y + vial_h} L {vial_x + 14} {vial_y + vial_h} Z" fill="#ffffff" opacity="0.13"/>
</g>
<rect x="{vial_x + 1.5}" y="{vial_y + 1.5}" width="{vial_w - 3}" height="{vial_h - 3}" rx="38.5" fill="none" stroke="#ffffff" stroke-width="2.5" opacity="0.4"/>
<rect x="{vial_x + 5}" y="{vial_y + 5}" width="{vial_w - 10}" height="{vial_h - 10}" rx="35" fill="none" stroke="#0b0f17" stroke-width="1.5" opacity="0.35"/>

<!-- escala em dB gravada -->
{"".join(scale_svg)}

<!-- parafusos industriais -->
{screws}

<!-- cantoneiras de borracha -->
<g>
  <rect x="56" y="226" width="94" height="244" rx="32" fill="url(#rubberGrad)" stroke="#05070a" stroke-width="2.5"/>
  <rect x="60" y="230" width="86" height="236" rx="29" fill="none" stroke="#ffffff" stroke-width="1.5" opacity="0.12"/>
  <path d="M 74 248 Q 78 236 92 234" fill="none" stroke="#ffffff" stroke-width="4" opacity="0.22" stroke-linecap="round"/>
  <line x1="66" y1="290" x2="140" y2="290" stroke="#000000" stroke-width="4" opacity="0.45"/>
  <line x1="66" y1="316" x2="140" y2="316" stroke="#000000" stroke-width="4" opacity="0.45"/>
  <line x1="66" y1="342" x2="140" y2="342" stroke="#000000" stroke-width="4" opacity="0.45"/>
  <line x1="66" y1="368" x2="140" y2="368" stroke="#000000" stroke-width="4" opacity="0.45"/>
  <line x1="68" y1="286" x2="140" y2="286" stroke="#ffffff" stroke-width="1.2" opacity="0.1"/>
  <line x1="68" y1="312" x2="140" y2="312" stroke="#ffffff" stroke-width="1.2" opacity="0.1"/>
  <line x1="68" y1="338" x2="140" y2="338" stroke="#ffffff" stroke-width="1.2" opacity="0.1"/>
  <line x1="68" y1="364" x2="140" y2="364" stroke="#ffffff" stroke-width="1.2" opacity="0.1"/>
</g>
<g>
  <rect x="874" y="226" width="94" height="244" rx="32" fill="url(#rubberGrad)" stroke="#05070a" stroke-width="2.5"/>
  <rect x="878" y="230" width="86" height="236" rx="29" fill="none" stroke="#ffffff" stroke-width="1.5" opacity="0.12"/>
  <path d="M 950 248 Q 946 236 932 234" fill="none" stroke="#ffffff" stroke-width="4" opacity="0.22" stroke-linecap="round"/>
  <line x1="884" y1="290" x2="958" y2="290" stroke="#000000" stroke-width="4" opacity="0.45"/>
  <line x1="884" y1="316" x2="958" y2="316" stroke="#000000" stroke-width="4" opacity="0.45"/>
  <line x1="884" y1="342" x2="958" y2="342" stroke="#000000" stroke-width="4" opacity="0.45"/>
  <line x1="884" y1="368" x2="958" y2="368" stroke="#000000" stroke-width="4" opacity="0.45"/>
  <line x1="884" y1="286" x2="956" y2="286" stroke="#ffffff" stroke-width="1.2" opacity="0.1"/>
  <line x1="884" y1="312" x2="956" y2="312" stroke="#ffffff" stroke-width="1.2" opacity="0.1"/>
  <line x1="884" y1="338" x2="956" y2="338" stroke="#ffffff" stroke-width="1.2" opacity="0.1"/>
  <line x1="884" y1="364" x2="956" y2="364" stroke="#ffffff" stroke-width="1.2" opacity="0.1"/>
</g>

<!-- luz de estúdio superior esquerda (realce global suave) -->
<ellipse cx="250" cy="120" rx="420" ry="200" fill="#ffffff" opacity="0.06" clip-path="url(#clipBase)"/>
</svg>'''
    return svg


def main() -> None:
    svg = build_svg()
    svg_path = ASSETS / "icon.svg"
    svg_path.write_text(svg, encoding="utf-8")

    import resvg_py
    from PIL import Image

    png_bytes = resvg_py.svg_to_bytes(svg_string=svg, width=W, height=H)
    png_path = ASSETS / "icon.png"
    png_path.write_bytes(png_bytes)

    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    if img.size != (W, H):
        img = img.resize((W, H), Image.LANCZOS)

    # Windows .ico (múltiplos tamanhos)
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.save(ASSETS / "icon.ico", format="ICO", sizes=ico_sizes)

    # macOS .icns
    try:
        img.save(ASSETS / "icon.icns", format="ICNS")
    except Exception as exc:  # noqa: BLE001
        print("ICNS não gerado:", exc)

    print("icon.svg / icon.png / icon.ico / icon.icns em", ASSETS)


if __name__ == "__main__":
    main()
