"""Original vector illustration. It is decorative and has no pinout meaning."""


def chip():
    out = ['''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 440" fill="none" role="presentation">
<defs>
<linearGradient id="side" x2=".85" y2="1"><stop stop-color="#8db6ff"/><stop offset=".5" stop-color="#2852a8"/><stop offset="1" stop-color="#395ed1"/></linearGradient>
<linearGradient id="cover" x2="1" y2=".6"><stop stop-color="#95e6ff"/><stop offset=".45" stop-color="#508cff"/><stop offset="1" stop-color="#245dfe"/></linearGradient>
<linearGradient id="edge" x2=".3" y2="1"><stop stop-color="#e8faff"/><stop offset=".85" stop-color="#6bbdff"/></linearGradient>
<radialGradient id="face" cx=".17" cy=".04" r="1.2"><stop stop-color="#224da1"/><stop offset="1" stop-color="#061947"/></radialGradient>
<radialGradient id="blue"><stop stop-color="#36f2fa" stop-opacity=".8"/><stop offset=".46" stop-color="#245dfe" stop-opacity=".6"/><stop offset="1" stop-color="#215ff8" stop-opacity="0"/></radialGradient>
<pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse"><path d="M32 0H0V32" stroke="#bde8ff" opacity=".15"/><circle r="1.8" fill="#c6e9ff" opacity=".48"/></pattern>
<filter id="haze" x="-75%" y="-75%" width="250%" height="250%"><feGaussianBlur stdDeviation="7"/></filter>
<g id="plane">''']
    for i in range(-8, 9):
        x = i * 16
        end = 208 + abs(i) * 6 + (i * i % 5) * 25
        dx = -1 if i < 0 else 1
        wire = f"M{x} 132v{30 + abs(i * 2)}l{dx * 30} 30V{end + 25}"
        color = "#9af4ff" if i % 5 == 0 else "#709dff"
        out.append(f'<path d="{wire}" stroke="{color}" stroke-width="1.3" opacity=".72"/>'
                   f'<circle cx="{x+dx*30}" cy="{end+29}" r="3.4" stroke="{color}" opacity=".85" stroke-width="1.6"/>')
    out += ['</g>', '<g id="pads">']
    for i in range(-9, 10):
        x = i * 12
        out.append(f'<rect x="{x-3}" y="115" width="7" height="27" rx="2" fill="url(#side)" stroke="#a5cfff" stroke-width="1"/>'
                   f'<path d="M{x-2} 116v23" stroke="#cff5ff" stroke-width="1.5"/>')
    out += ['</g></defs>', '<ellipse cx="320" cy="241" rx="287" ry="180" fill="url(#blue)"/>']
    transform = "matrix(.95 .53 -.95 .53 320 {})"
    out.append(f'<g transform="{transform.format(247)}"><rect x="-500" y="-500" width="1000" height="1000" fill="url(#grid)"/>')
    for i in range(4):
        out.append(f'<use href="#plane" transform="rotate({i*90})"/>')
    out.append('</g>')
    for y, fill, border in [(251, "#15358b", "#4f85ec"), (244, "#1b4098", "#88ceff"),
                            (226, "#1d5cee", "#5bcfff"), (218, "#193fa6", "#7ddfff")]:
        out.append(f'<rect transform="{transform.format(y)}" x="-141" y="-141" width="282" height="282" rx="18"'
                   f' fill="{fill}" fill-opacity=".68" stroke="{border}" stroke-width="1.75"/>')
    out.append(f'<g transform="{transform.format(213)}">')
    for i in range(4):
        out.append(f'<use href="#pads" transform="rotate({i*90})"/>')
    out.append('</g>')
    for y in range(222, 194, -2):
        out.append(f'<rect transform="{transform.format(y)}" x="-122" y="-122" width="244" height="244" rx="16"'
                   ' fill="url(#side)" stroke="#19469e"/>')
    out.append(f'<g transform="{transform.format(190)}">')
    out.append('''<rect x="-122" y="-122" width="244" height="244" rx="16" fill="url(#face)" stroke="url(#edge)" stroke-width="3"/>
<rect x="-115" y="-115" width="230" height="230" rx="12" stroke="#5685e6" stroke-width="1.5"/>
<path d="M-94 80V-88H94V80z" fill="#2e65de" opacity=".08"/>
<circle cx="-98" cy="98" r="4" fill="#8deaff"/>
<g transform="rotate(-90)">
<rect x="-28" y="-77" width="56" height="56" rx="13" fill="url(#cover)" stroke="url(#edge)" stroke-width="2"/>
<path d="M-17-52h13l7-11h14M-17-35h13l7-11h14" stroke="white" stroke-width="6" stroke-linejoin="round"/>
<path d="M-17-44h7m19-11h7" stroke="white" stroke-width="3"/>
<text x="0" y="19" text-anchor="middle" font-family="Arial,sans-serif" font-size="38" letter-spacing="-.5" fill="#f4fbff" font-weight="700">SSRTOS</text>
<text x="0" y="51" text-anchor="middle" font-family="monospace" font-size="15" letter-spacing="3.5" fill="#9fd7ff">CORTEX-M</text>
<path d="M-46 72h92" stroke="#618aff" stroke-width="2"/>
</g></g>''')
    for x, y in [(57, 150), (151, 91), (490, 82), (594, 180), (540, 341), (102, 339)]:
        out.append(f'<g transform="translate({x} {y})"><circle r="10" fill="#37f2ff" filter="url(#haze)"/>'
                   f'<circle r="3.4" fill="#d7ffff"/><circle r="7" stroke="#86ffff" opacity=".6"/></g>')
    return "".join(out) + "</svg>\n"
