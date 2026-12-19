#!/usr/bin/env python3
"""Draw RevC4.6 E2 nominal dimensions exclusively from the final builder JSON."""
import argparse
import hashlib
import html
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "deliverables/FD21C-RevC4.6-Enclosure-E2"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fmt(value):
    return f"{value:g}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    out = args.out.resolve()
    source = out / "parameters-and-validation.json"
    data = json.loads(source.read_text())
    p = data["parameters"]
    assert p["revision"] == "E2"
    assert p["pcb_revision"] == "C4.6"
    assert abs(p["pcb_top"] - p["pcb_bottom"] - p["board"][2]) < 1e-7
    bw, bh, bt = p["board"]
    ow, oh, oz = p["outer"]
    mx, my = (ow - bw) / 2, (oh - bh) / 2
    holes, buttons = data["mounting_holes_xy_mm"], data["button_xy_mm"]
    leds, vents = data["led_xy_mm"], data["vent_centers_xy_mm"]
    assert len(holes) == 4 and len(buttons) == len(leds) == 2
    assert abs(data["metrics"]["lid"]["assembly_bounds"]["max"][2] - oz) < 0.0001
    assert abs(data["metrics"]["button_local"]["assembly_bounds"]["max"][2] - p["plunger_top_z"]) < 0.0001
    f = []

    def put(s):
        f.append(s)

    def text(x, y, value, size=15, anchor="start", cls="", rotate=None):
        transform = f' transform="rotate({rotate} {x} {y})"' if rotate is not None else ""
        put(f'<text x="{x:.3f}" y="{y:.3f}" font-size="{size}" text-anchor="{anchor}" class="{cls}"{transform}>{html.escape(str(value))}</text>')

    def line(x1, y1, x2, y2, cls="edge", extra=""):
        put(f'<line x1="{x1:.3f}" y1="{y1:.3f}" x2="{x2:.3f}" y2="{y2:.3f}" class="{cls}" {extra}/>')

    def rect(x, y, w, h, rx=0, cls="body"):
        put(f'<rect x="{x:.3f}" y="{y:.3f}" width="{w:.3f}" height="{h:.3f}" rx="{rx:.3f}" class="{cls}"/>')

    def circle(x, y, r, cls="hole"):
        put(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{r:.3f}" class="{cls}"/>')

    def center(x, y, r=7):
        line(x - r, y, x + r, y, "center")
        line(x, y - r, x, y + r, "center")

    def dh(x1, x2, y, title, ext1=None, ext2=None):
        for x, ext in [(x1, ext1), (x2, ext2)]:
            if ext is not None:
                line(x, ext, x, y + 7 if y > ext else y - 7, "extension")
        line(x1, y, x2, y, "dimension", 'marker-start="url(#arrow)" marker-end="url(#arrow)"')
        text((x1 + x2) / 2, y - 8, title, 16, "middle")

    def dv(y1, y2, x, title, ext1=None, ext2=None):
        for y, ext in [(y1, ext1), (y2, ext2)]:
            if ext is not None:
                line(ext, y, x + 7 if x > ext else x - 7, y, "extension")
        line(x, y1, x, y2, "dimension", 'marker-start="url(#arrow)" marker-end="url(#arrow)"')
        text(x - 10, (y1 + y2) / 2, title, 16, "middle", rotate=-90)

    def table(x, y, w, title, rows, row_h=28):
        rect(x, y, w, 32, 4, "tablehead")
        text(x + 13, y + 22, title, 17, cls="white bold")
        for i, (a, b) in enumerate(rows):
            yy = y + 32 + i * row_h
            rect(x, yy, w, row_h, 0, "tablerow" if i % 2 == 0 else "tablealt")
            text(x + 13, yy + 19, a, 14)
            text(x + w - 13, yy + 19, b, 14, "end", cls="bold")

    put('<?xml version="1.0" encoding="UTF-8"?>')
    put('<svg xmlns="http://www.w3.org/2000/svg" width="1400" height="1200" viewBox="0 0 1400 1200" role="img" aria-labelledby="title desc">')
    put('<title id="title">FD21C Rev C4.6 enclosure E2 nominal mechanical dimensions</title>')
    put(f'<desc id="desc">Body {ow:g} by {oh:g} by {oz:g} millimeters; button maximum {p["plunger_top_z"]:g}. Nominal CAD; not test printed.</desc>')
    metadata = {"source": str(source), "source_sha256": sha(source), "parameters": p,
                "holes": holes, "buttons": buttons, "leds": leds, "vents": vents,
                "status": "NOMINAL DESIGN; NOT TEST PRINTED", "XY_origin": "PCB lower-left", "Z_origin": "enclosure bottom"}
    put('<metadata>' + html.escape(json.dumps(metadata)) + '</metadata>')
    put('''<defs>
<marker id="arrow" viewBox="0 -4 8 8" refX="7" refY="0" markerWidth="7" markerHeight="7" orient="auto-start-reverse" markerUnits="userSpaceOnUse"><path d="M0,-3.2 L7,0 L0,3.2 Z" fill="#263645"/></marker>
<style>
text{font-family:Arial,Helvetica,"Noto Sans CJK SC",sans-serif;fill:#243746}.bold{font-weight:700}.white{fill:white}
.edge{stroke:#243746;stroke-width:1.7;fill:none}.body{stroke:#243746;stroke-width:2;fill:#f6f8fa}
.pcb{stroke:#398368;stroke-width:1.4;stroke-dasharray:8 5;fill:none}
.hole{stroke:#243746;stroke-width:1.3;fill:white}.pocket{stroke:#7e8b96;stroke-width:1.2;fill:#e7edf2}
.button{stroke:#9c5b1d;stroke-width:1.4;fill:#e5a05c}.vent{stroke:#748491;stroke-width:1;fill:white}
.usb{stroke:#2279a5;stroke-width:1.7;fill:#e7f5fc}.hiddenusb{stroke:#2279a5;stroke-width:1.2;stroke-dasharray:5 4;fill:none}
.center{stroke:#7a8c9b;stroke-width:.8;stroke-dasharray:6 3 1 3}.dimension{stroke:#263645;stroke-width:1;fill:none}.extension{stroke:#8694a0;stroke-width:.8}
.tablehead{fill:#263c4e;stroke:none}.tablerow{fill:#f1f5f8;stroke:white;stroke-width:1}.tablealt{fill:#fafcfd;stroke:white;stroke-width:1}
.note{fill:#566875}.warning{fill:#994e25;font-weight:700}.notice{fill:#fff7ed;stroke:#d7a67a;stroke-width:1}
</style></defs>''')
    rect(0, 0, 1400, 1200, cls="white")
    text(55, 49, 'FD21C Rev C4.6 / ENCLOSURE E2', 29, cls="bold")
    text(55, 76, 'NOMINAL MECHANICAL DIMENSIONS / mm（毫米）', 15, cls="note")
    rect(1030, 29, 315, 35, 5, "notice")
    text(1187, 52, 'NOT TEST PRINTED / 未实物试打', 16, "middle", "warning")
    line(55, 93, 1345, 93, "extension")

    s, ox, oy = 7.0, 115.0, 550.0

    def top(x, y):
        return ox + x * s, oy - y * s

    x0, y0 = top(-mx, bh + my)
    text(x0, 119, 'TOP VIEW', 18, cls="bold")
    rect(x0, y0, ow * s, oh * s, p["outer_radius"] * s)
    px, py = top(0, bh)
    rect(px, py, bw * s, bh * s, 2 * s, "pcb")
    # Hidden apertures are below the roof; their widths come from the JSON.
    uw, uh = p["usb_cutout"]
    uy = p["usb_center_y"]
    for x in [-mx, bw]:
        qx, qy = top(x, uy + uw / 2)
        rect(qx, qy, mx * s, uw * s, cls="hiddenusb")
    for x, y in holes:
        cx, cy = top(x, y)
        circle(cx, cy, p["head_pocket_d"] * s / 2, "pocket")
        circle(cx, cy, p["screw_clearance"] * s / 2)
        center(cx, cy, 23)
    vl, vw = p["vent_slot"]
    for x, y in vents:
        cx, cy = top(x, y)
        rect(cx - vl * s / 2, cy - vw * s / 2, vl * s, vw * s, vw * s / 2, "vent")
    for (x, y), name in zip(buttons, ["BOOT", "RESET"]):
        cx, cy = top(x, y)
        circle(cx, cy, p["plunger_guide_d"] * s / 2)
        circle(cx, cy, p["plunger_stem_d"] * s / 2, "button")
        center(cx, cy)
        text(cx, cy - 29, name, 15, "middle", "bold")
    for (x, y), name in zip(leds, ["PWR", "ACT"]):
        cx, cy = top(x, y)
        circle(cx, cy, p["led_aperture_d"] * s / 2)
        center(cx, cy)
        text(cx, cy - 21, name, 14, "middle", "bold")
    text(*top(mx, uy), "CONTROL", 13, "middle", rotate=-90)
    text(*top(bw - mx, uy), "TARGET", 13, "middle", rotate=90)
    text(*top(bw / 2, bh * 0.48), "PCB REFERENCE", 17, "middle", "note")
    text(*top(bw / 2, bh * 0.41), " x ".join(fmt(x) for x in p["board"]), 16, "middle", "note")
    dh(x0, x0 + ow * s, 151, fmt(ow), y0, y0)
    dv(y0, y0 + oh * s, 61, fmt(oh), x0, x0)
    hx = sorted({x for x, y in holes})
    hy = sorted({y for x, y in holes})
    h1, h2, h3 = top(hx[0], hy[0]), top(hx[-1], hy[0]), top(hx[-1], hy[-1])
    dh(h1[0], h2[0], 615, fmt(hx[-1] - hx[0]), h1[1] + 22, h2[1] + 22)
    dv(h3[1], h2[1], 737, fmt(hy[-1] - hy[0]), h3[0] + 22, h2[0] + 22)
    text(176, 176, f'R{p["outer_radius"]:g} BODY', 13, cls="note")
    line(170, 180, x0 + 12, y0 + 12, "extension", 'marker-end="url(#arrow)"')
    line(ox, oy, ox + 35, oy, "dimension", 'marker-end="url(#arrow)"')
    line(ox, oy, ox, oy - 35, "dimension", 'marker-end="url(#arrow)"')
    text(ox + 42, oy + 5, "X", 13)
    text(ox - 7, oy - 42, "Y", 13)
    text(225, 588, "PCB XY origin (0,0)", 13, cls="note")
    text(115, 648, "Dashed green: PCB; blue: USB apertures below lid.", 13, cls="note")

    ex, ez = 850.0, 414.0

    def end(y, z):
        return ex + (y + my) * s, ez - z * s

    text(ex, 119, "USB END VIEW", 18, cls="bold")
    text(ex, 140, "Both ends; PCB heights shown dashed", 13, cls="note")
    qx, qy = end(-my, oz)
    rect(qx, qy, oh * s, oz * s)
    bx, by = end(buttons[0][1], p["plunger_top_z"])
    stem = p["plunger_stem_d"]
    rect(bx - stem * s / 2, by, stem * s, (p["plunger_top_z"] - oz) * s, cls="button")
    bx0, by0 = end(0, p["pcb_top"])
    rect(bx0, by0, bh * s, bt * s, cls="pcb")
    ucx, ucy = end(uy, p["usb_center_z"])
    rect(ucx - uw * s / 2, ucy - uh * s / 2, uw * s, uh * s, p["usb_corner_radius"] * s, "usb")
    center(ucx, ucy, 38)
    text(ucx, ucy + 5, "USB", 14, "middle", "bold")
    dh(qx, qx + oh * s, 456, fmt(oh), ez, ez)
    dv(qy, ez, 1282, f"{oz:g} BODY", qx + oh * s, qx + oh * s)
    dv(by, ez, 1343, f'{p["plunger_top_z"]:g} MAX', bx + stem * s / 2, qx + oh * s)
    dh(ucx - uw * s / 2, ucx + uw * s / 2, 266, fmt(uw), ucy - uh * s / 2, ucy - uh * s / 2)
    dv(ucy - uh * s / 2, ucy + uh * s / 2, 1124, fmt(uh), ucx + uw * s / 2, ucx + uw * s / 2)
    line(821, ez, 821, ez - 35, "dimension", 'marker-end="url(#arrow)"')
    text(810, ez - 42, "Z", 13)
    text(797, ez + 19, "Z0", 13)
    line(ucx + uw * s / 2 + 8, ucy, 1182, ucy, "extension")
    text(1191, ucy + 4, f'Z{p["usb_center_z"]:g}', 14)
    text(ex, 487, f'USB corner R{p["usb_corner_radius"]:g}; centre Y{uy:g} on each end.', 13, cls="note")

    hole_text = ", ".join(f"({fmt(x)},{fmt(y)})" for x, y in holes)
    coord_text = lambda xs, names: "; ".join(f"{n} ({fmt(x)},{fmt(y)})" for (x, y), n in zip(xs, names))
    table(75, 684, 660, "PLAN / FASTENERS", [
        ("PCB holes; case through holes", f'4X DIA {p["pcb_hole_d"]:g}; 4X DIA {p["screw_clearance"]:g}'),
        ("Hole centres, PCB XY", hole_text),
        ("Button centres, PCB XY", coord_text(buttons, ["BOOT", "RESET"])),
        ("LED centres, PCB XY", coord_text(leds, ["PWR", "ACT"])),
        ("LED apertures; button guides", f'DIA {p["led_aperture_d"]:g}; DIA {p["plunger_guide_d"]:g}'),
        ("Fasteners", f'4X M2.5 x {p["screw_length"]:g} DIN912 + 4X M2.5 nuts'),
        ("Head pocket diameter / depth", f'{p["head_pocket_d"]:g} / {oz-p["head_bearing_z"]:g}'),
        ("Nut pocket across flats / depth", f'{p["nut_af"]:g} AF / {p["nut_depth"]:g}'),
        ("Vent centres X,Y", "; ".join(f"({x:g},{y:g})" for x, y in vents)),
        ("Vent slot length x width", f"{vl:g} x {vw:g}"),
    ])
    table(850, 520, 485, "Z HEIGHTS / ENCLOSURE BOTTOM = 0", [
        ("PCB bottom / top", f'{p["pcb_bottom"]:.2f} / {p["pcb_top"]:.2f}'),
        ("USB opening centre", f'{p["usb_center_z"]:.2f}'),
        ("Base / lid split", f'{p["split_z"]:.2f}'),
        ("Lid underside", f'{p["roof_bottom"]:.2f}'),
        ("Head bearing plane", f'{p["head_bearing_z"]:.2f}'),
        ("Body top", f'{oz:.2f}'),
        ("Button tip / maximum top", f'{p["plunger_tip_z"]:.2f} / {p["plunger_top_z"]:.2f}'),
        ("Nominal screw tip", f'{p["head_bearing_z"]-p["screw_length"]:.2f}'),
    ])
    text(850, 810, f"Body bounds: X {-mx:g}..{bw+mx:g}; Y {-my:g}..{bh+my:g}.", 14)
    text(850, 836, f"PCB bounds: X 0..{bw:g}; Y 0..{bh:g}.", 14)
    text(850, 862, "XY origin: PCB lower-left; Z0: case bottom.", 13, cls="note")
    text(850, 888, "Buttons drawn at maximum floating height.", 13, cls="note")
    text(850, 914, "Maximum button height is not a fixed rest.", 13, cls="note")
    text(850, 940, "Fastener length measured below its head.", 13, cls="note")

    rect(55, 1047, 1290, 85, 5, "notice")
    text(74, 1074, "NOMINAL DESIGN ONLY / NOT TEST PRINTED / 未实物试打", 17, cls="warning")
    text(74, 1100, "Dimensions do not establish a tested fit. Allowance depends on printer, material, PCB and USB cable overmould.", 14)
    text(55, 1170, "Source: parameters-and-validation.json | Rev C4.6 / E2 | mm | NOT TO SCALE | No PCB changes", 13, cls="note")
    put('</svg>')
    output = out / "FD21C-RevC4.6-E2-dimensions.svg"
    output.write_text("\n".join(f) + "\n")
    report = {"status": "PASS_DIMENSIONS_FROM_FINAL_JSON", "parameter_sha256": sha(source),
              "body_mm": p["outer"], "pcb_mm": p["board"], "button_maximum_mm": p["plunger_top_z"],
              "screw_tip_z_mm": p["head_bearing_z"] - p["screw_length"], "svg_sha256": sha(output),
              "units": "mm", "test_printed": False}
    try:
        import cairosvg
        png = output.with_suffix(".png")
        cairosvg.svg2png(url=str(output), write_to=str(png), output_width=2100, output_height=1800)
        report["png_sha256"] = sha(png)
        print(png)
    except ImportError:
        converter = shutil.which("rsvg-convert")
        if converter:
            png = output.with_suffix(".png")
            subprocess.run([converter, "-w", "2100", "-h", "1800", "-o", str(png), str(output)], check=True)
            report["png_sha256"] = sha(png)
            report["png_renderer"] = "rsvg-convert"
            print(png)
        else:
            report["png_note"] = "No CairoSVG/rsvg-convert; SVG remains the source drawing."
    (out / "dimensions-validation.json").write_text(json.dumps(report, indent=2) + "\n")
    print(output)


if __name__ == "__main__":
    main()
