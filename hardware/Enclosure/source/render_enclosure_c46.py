#!/usr/bin/env python3
"""Render RevC4.6 E2 STEP solids; dimensions come from the builder JSON."""
import argparse
import hashlib
import json
from pathlib import Path

import cadquery as cq
import vtk

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "deliverables/FD21C-RevC4.6-Enclosure-E2"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_data(out):
    path = out / "parameters-and-validation.json"
    data = json.loads(path.read_text())
    p = data["parameters"]
    assert p["revision"] == "E2", "Refusing to render a different enclosure revision"
    assert p["pcb_revision"] == "C4.6", "Refusing to label a different PCB revision as C4.6"
    assert abs(p["pcb_top"] - p["pcb_bottom"] - p["board"][2]) < 1e-7
    assert p["pcb_top"] < p["roof_bottom"] <= p["head_bearing_z"] < p["outer"][2]
    assert p["plunger_tip_z"] < p["plunger_top_z"]
    assert p["plunger_top_z"] > p["outer"][2]
    assert len(data["button_xy_mm"]) == 2
    return path, data, p


def actor(shape, color, translation=(0, 0, 0)):
    vertices, faces = shape.tessellate(0.07, 0.14)
    points = vtk.vtkPoints()
    for point in vertices:
        points.InsertNextPoint(point.x, point.y, point.z)
    cells = vtk.vtkCellArray()
    for triangle in faces:
        cells.InsertNextCell(3)
        for index in triangle:
            cells.InsertCellPoint(index)
    poly = vtk.vtkPolyData()
    poly.SetPoints(points)
    poly.SetPolys(cells)
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(poly)
    normals.SetFeatureAngle(35)
    normals.SplittingOn()
    normals.ConsistencyOn()
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(normals.GetOutputPort())
    result = vtk.vtkActor()
    result.SetMapper(mapper)
    result.SetPosition(*translation)
    prop = result.GetProperty()
    prop.SetColor(*color)
    prop.SetAmbient(0.25)
    prop.SetDiffuse(0.75)
    prop.SetSpecular(0.22)
    prop.SetSpecularPower(32)
    return result


def label(renderer, text, x, y, size=24, color=(0.13, 0.18, 0.24)):
    result = vtk.vtkTextActor()
    result.SetInput(text)
    result.SetPosition(x, y)
    prop = result.GetTextProperty()
    prop.SetFontFamilyToArial()
    prop.SetFontSize(size)
    prop.SetColor(*color)
    renderer.AddActor2D(result)


def bounds(shape):
    b = shape.BoundingBox()
    return {"min": [b.xmin, b.ymin, b.zmin], "max": [b.xmax, b.ymax, b.zmax]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    out = args.out.resolve()
    param_path, data, p = load_data(out)
    source_paths = {
        "base": out / "step/base_assembly_coordinates.step",
        "lid": out / "step/lid_assembly_coordinates.step",
        "button_local": out / "step/button_local_assembly_coordinates.step",
        "board": out / "reference/PCB_assembly_coordinates_NOT_FOR_PRINT.step",
        "missing": out / "reference/omitted_component_envelopes.step",
        "hardware": out / "reference/M2p5_hardware_envelopes_NOT_FOR_PRINT.step",
    }
    shapes = {name: cq.importers.importStep(str(path)).val() for name, path in source_paths.items()}
    checks = []
    for name in ["base", "lid", "button_local"]:
        measured = bounds(shapes[name])
        expected = data["metrics"][name]["assembly_bounds"]
        delta = max(abs(measured[k][i] - expected[k][i]) for k in ["min", "max"] for i in range(3))
        assert delta < 0.0001, (name, measured, expected)
        checks.append({"check": name + " STEP bounds agree with JSON", "max_error_mm": delta, "pass": True})
    body_bounds = bounds(shapes["lid"])
    assert abs(body_bounds["max"][2] - p["outer"][2]) < 0.0001
    assert abs(bounds(shapes["button_local"])["max"][2] - p["plunger_top_z"]) < 0.0001

    board_solids = shapes["board"].Solids()
    board_index = max(range(len(board_solids)), key=lambda i: board_solids[i].Volume())
    width, depth, body_z = p["outer"]
    board_w, board_h, _ = p["board"]
    cx, cy = board_w / 2, board_h / 2
    # Exploded offsets only affect presentation; CAD geometry remains unchanged.
    pcb_lift = body_z * 0.65
    lid_lift = body_z * 1.8
    button_lift = lid_lift + 5
    dim_text = " x ".join(f"{v:g}" for v in p["outer"])

    def scene(viewport, mode, pixel_width=1000, pixel_height=950):
        r = vtk.vtkRenderer()
        r.SetViewport(*viewport)
        r.SetBackground(0.946, 0.961, 0.978)
        r.SetBackground2(0.987, 0.99, 0.995)
        r.GradientBackgroundOn()
        exploded = mode == "exploded"
        r.AddActor(actor(shapes["base"], (0.19, 0.25, 0.31)))
        r.AddActor(actor(shapes["lid"], (0.34, 0.43, 0.51), (0, 0, lid_lift if exploded else 0)))
        for x, y in data["button_xy_mm"]:
            r.AddActor(actor(shapes["button_local"], (0.98, 0.43, 0.13),
                             (x, y, button_lift if exploded else 0)))
        for i, solid in enumerate(board_solids):
            b = solid.BoundingBox()
            if i == board_index:
                color = (0.08, 0.43, 0.28)
            elif b.xmax < 7 or b.xmin > board_w - 7:
                color = (0.69, 0.73, 0.77)
            elif b.xlen > 5 and b.ylen > 5:
                color = (0.10, 0.12, 0.15)
            else:
                color = (0.68, 0.64, 0.50)
            r.AddActor(actor(solid, color, (0, 0, pcb_lift if exploded else 0)))
        r.AddActor(actor(shapes["missing"], (0.40, 0.42, 0.43), (0, 0, pcb_lift if exploded else 0)))
        for solid in shapes["hardware"].Solids():
            is_screw = solid.BoundingBox().zmax > p["head_bearing_z"]
            dz = (lid_lift + 12 if is_screw else -8) if exploded else 0
            r.AddActor(actor(solid, (0.71, 0.75, 0.79), (0, 0, dz)))
        camera = r.GetActiveCamera()
        if mode == "target":
            camera.SetPosition(cx + width * 1.6, cy - depth * 1.9, body_z * 7)
        else:
            camera.SetPosition(cx - width * 1.6, cy - depth * 1.9, body_z * (8.4 if exploded else 7))
        camera.SetFocalPoint(cx, cy, body_z * (1.75 if exploded else 0.5))
        camera.SetViewUp(0, 0, 1)
        camera.ParallelProjectionOn()
        camera.SetParallelScale(max(width, depth) * (0.78 if exploded else 0.66))
        r.ResetCameraClippingRange()
        light = vtk.vtkLight()
        light.SetLightTypeToSceneLight()
        light.SetPosition(cx - width, cy - depth, body_z * 10)
        light.SetFocalPoint(cx, cy, body_z)
        light.SetIntensity(0.72)
        r.AddLight(light)
        titles = {
            "control": "FD21C REV C4.6 / ENCLOSURE E2",
            "target": "E2 / TARGET-SIDE VIEW",
            "exploded": "E2 / EXPLODED ASSEMBLY",
        }
        label(r, titles[mode], 32, pixel_height - 60, 25)
        sub = "Lid + 2 buttons / PCB / base / fastener envelopes" if exploded else f"{dim_text} mm body | 4 x M2.5 x {p['screw_length']:g}"
        label(r, sub, 32, pixel_height - 98, 20, (0.35, 0.40, 0.46))
        label(r, "Actual CAD geometry | mm | NOT TEST PRINTED", 32, 35, 18, (0.37, 0.42, 0.48))
        return r

    def render(path, modes):
        window = vtk.vtkRenderWindow()
        window.SetOffScreenRendering(1)
        window.SetSize(1000 * len(modes), 950)
        window.SetMultiSamples(8)
        for i, mode in enumerate(modes):
            window.AddRenderer(scene((i / len(modes), 0, (i + 1) / len(modes), 1), mode))
        window.Render()
        pixels = vtk.vtkWindowToImageFilter()
        pixels.SetInput(window)
        pixels.SetInputBufferTypeToRGB()
        pixels.ReadFrontBufferOff()
        pixels.Update()
        writer = vtk.vtkPNGWriter()
        writer.SetFileName(str(path))
        writer.SetInputConnection(pixels.GetOutputPort())
        writer.Write()
        window.Finalize()
        print(path)

    outputs = {
        "FD21C-RevC4.6-E2-preview.png": ["control", "target"],
        "FD21C-RevC4.6-E2-exploded.png": ["exploded"],
    }
    for filename, modes in outputs.items():
        render(out / filename, modes)
    report = {
        "status": "PASS_ACTUAL_STEP_RENDER_AND_JSON_DIMENSIONS",
        "revision": "FD21C RevC4.6 / E2",
        "source_parameters_sha256": sha(param_path),
        "source_step_sha256": {k: sha(v) for k, v in source_paths.items()},
        "outer_mm": p["outer"],
        "pcb_bottom_top_mm": [p["pcb_bottom"], p["pcb_top"]],
        "button_maximum_z_mm": p["plunger_top_z"],
        "button_display_position": "maximum floating height; not a fixed resting position",
        "exploded_display_offsets_mm": {"PCB": pcb_lift, "lid": lid_lift, "buttons": button_lift},
        "checks": checks,
        "outputs": {name: sha(out / name) for name in outputs},
        "notes": ["Actual STEP geometry; no AI-created geometry.",
                  "Silver fasteners are the builder's fit envelopes, without detailed thread/socket geometry.",
                  "Nominal CAD only; not test printed."]
    }
    (out / "preview-validation.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
