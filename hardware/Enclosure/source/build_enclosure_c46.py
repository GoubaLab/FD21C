#!/usr/bin/env python3
"""FD21C C4.6 enclosure E2, mm. CadQuery 2.7.0. No modification of PCB.
Assembly origin: PCB lower-left X/Y, enclosure bottom Z=0. PCB bottom Z=5.
Run: python build_enclosure.py --board PATH --output DIR
"""
from pathlib import Path
import argparse, hashlib, json, math
import cadquery as cq
import trimesh

P = dict(revision='E2', pcb_revision='C4.6', board=[80.,50.,1.6], outer=[86.,56.,15.6], outer_radius=5.,
         pcb_bottom=5., pcb_top=6.6, floor=2.8, split_z=10.6, roof_bottom=12.6,
         board_xy_clearance=.5, capture_z=6.8, screw_clearance=3., nut_af=5.35,
         nut_depth=3.2, head_pocket_d=5.3, head_bearing_z=12.6, screw_length=12.,
         usb_cutout=[14.8,8.4], usb_center_z=8.33, plunger_guide_d=6.,
         plunger_stem_d=5.4, plunger_flange_d=7.8, plunger_tip_d=1.2, plunger_tip_z=8.6,
         plunger_top_z=17., usb_center_y=25., usb_corner_radius=1., led_aperture_d=4.,
         vent_slot=[12.,1.6], pcb_hole_d=2.7, button_gravity_drop=.5)
HOLES=[(4,4),(76,4),(4,46),(76,46)]
BUTTONS=[(53,40),(64,40)]
LEDS=[(11.5,10),(73.5,10)]
VENTS=[(38,37),(38,40.5),(38,44)]
PCB_SHA256='67b7a477dea88115087dde0e5a1e0b3d23e6d8579b8551e075d82268bbda7e75'
# Conservative manufacturer-limit + assembly envelopes; board-local coordinates.
# Switch actuators are modeled separately to check their nominal movement.
ENVELOPES=[
    dict(ref='F1',xy=[11.5,44.3],size=[4.9,3.6,1.4]),
    dict(ref='U4',xy=[38,42],size=[3.3,3.3,1.0]),
    dict(ref='U7',xy=[64.6,24.5],size=[2.0,2.5,.8]),
    dict(ref='Y2',xy=[44,25.4],size=[5.35,3.55,1.55]),
]


def rounded(w,h,r,z,t,center=(40,25)):
    return (cq.Workplane('XY').box(w,h,t,centered=(True,True,False))
            .edges('|Z').fillet(r).translate((*center,z)).val())

def cyl(d,z,t,x,y):
    return cq.Solid.makeCylinder(d/2,t,cq.Vector(x,y,z))

def cone(d1,d2,z,t,x,y):
    return cq.Solid.makeCone(d1/2,d2/2,t,cq.Vector(x,y,z))

def hex_prism(af,z,t,x,y):
    return (cq.Workplane('XY').polygon(6,af/math.cos(math.pi/6)).extrude(t)
            .translate((x,y,z)).val())

def opening_x(x,depth,width=14.8,height=8.4):
    # Cross section XY -> YZ, extrusion +X; centered Y=25 Z=8.33.
    return rounded(width,height,1.,0,depth,(0,0)).rotate((0,0,0),(0,1,0),90).rotate((0,0,0),(1,0,0),90).translate((x,25,8.33))

def text_cut(s,txt,size,x,y,rotation=0):
    letters=cq.Workplane('XY').text(txt,size,.42,font='Arial',kind='bold',combine=False).val()
    if rotation: letters=letters.rotate((0,0,0),(0,0,1),rotation)
    return s.cut(letters.translate((x,y,P['outer'][2]-.4)))

def bbox(s):
    b=s.BoundingBox()
    return dict(min=[b.xmin,b.ymin,b.zmin],max=[b.xmax,b.ymax,b.zmax],size=[b.xlen,b.ylen,b.zlen])

def make_parts():
    base=rounded(86,56,5,0,10.6).cut(rounded(81,51,2.5,2.8,12))
    for x,y in HOLES:
        base=base.fuse(cyl(8,0,2.8,x,y),cone(8,6,2.8,1,x,y),cyl(6,3.8,1.2,x,y))
    lip=rounded(82.8,52.8,3.4,10.6,1.4).cut(rounded(80.4,50.4,2.2,10.5,1.7))
    base=base.fuse(lip)
    lid=rounded(86,56,5,10.6,P['outer'][2]-10.6)
    lid=lid.cut(rounded(83.4,53.4,3.7,10.5,1.7)).cut(rounded(81,51,2.5,12.19,.41))
    for x,y in HOLES:
        lid=lid.fuse(cyl(6,6.8,4.8,x,y),cone(6,8,11.6,1,x,y))
        base=base.cut(cyl(3,-.1,6,x,y)).cut(hex_prism(P['nut_af'],-.1,P['nut_depth']+.1,x,y))
        lid=lid.cut(cyl(3,6.7,10,x,y)).cut(cyl(5.3,P['head_bearing_z'],4,x,y))
    for x in (-6,78):
        op=opening_x(x,8)
        base=base.cut(op)
        lid=lid.cut(op)
    for x,y in BUTTONS:
        lid=lid.cut(cyl(6,12.5,4,x,y))
    for x,y in LEDS:
        lid=lid.cut(cyl(4,12.5,4,x,y))
    for x,y in VENTS:
        lid=lid.cut(rounded(12,1.6,.79,12.5,4,(x,y)))
    for txt,size,x,y,rot in [('FD21C',4.5,40,24,0),('REV C4.6 / E2',2.2,40,18,0),
                              ('BOOT',2.2,53,46,0),('RESET',2.2,64,46,0),
                              ('PWR',2.,11.5,14.5,0),('ACT',2.,73.5,14.5,0),
                              ('CONTROL',2.2,7,25,90),('TARGET',2.2,73,25,90)]:
        lid=text_cut(lid,txt,size,x,y,rot)
    # Continuous 45-degree cone: small contact tip clears the metal switch cover.
    # No narrow vertical pin; print the 1.2 mm flat tip with a brim.
    plunger=cone(1.2,7.8,8.6,3.3,0,0).fuse(cyl(7.8,11.9,.7,0,0),cyl(5.4,12.6,P['plunger_top_z']-12.6,0,0))
    return base.clean(),lid.clean(),plunger.clean()

def make_fit_coupon():
    # Optional one-piece gauge: same nut slot, shank hole and guide as enclosure.
    s=rounded(32,16,2,0,4,(16,8))
    s=s.cut(hex_prism(5.35,-.1,3.3,7,8)).cut(cyl(3,-.1,4.2,7,8))
    s=s.cut(cyl(6,-.1,4.2,23,8))
    return s.clean()

def export(s,path):
    if path.suffix=='.stl': cq.exporters.export(s,str(path),tolerance=.025,angularTolerance=.12)
    else: cq.exporters.export(s,str(path))

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--board',type=Path,required=True);ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--pcb',type=Path,help='Optional frozen PCB for hash check; never written')
    a=ap.parse_args(); out=a.output;out.mkdir(parents=True,exist_ok=True)
    for d in ('stl','step','reference'): (out/d).mkdir(exist_ok=True)
    if a.pcb: assert hashlib.sha256(a.pcb.read_bytes()).hexdigest()==PCB_SHA256,'Wrong PCB revision'
    base,lid,plunger=make_parts(); coupon=make_fit_coupon()
    print('parts constructed',flush=True)
    print_parts={'base':base.translate((3,3,0)),
                 'lid':lid.rotate((0,0,0),(1,0,0),180).translate((3,53,P['outer'][2])),
                 'button_print_2':plunger.translate((3.9,3.9,-8.6))}
    assembly_parts={'base':base,'lid':lid,'button_local':plunger}
    metrics={}
    for name,s in assembly_parts.items():
        assert s.isValid() and len(s.Solids())==1, (name,'invalid/disconnected')
        export(s,out/'step'/f'{name}_assembly_coordinates.step')
        metrics[name]={'valid':s.isValid(),'solids':len(s.Solids()),'volume_mm3':s.Volume(),'assembly_bounds':bbox(s)}
    for name,s in print_parts.items():
        target=out/'stl'/f'{name}.stl';export(s,target)
        mesh=trimesh.load_mesh(target)
        metrics.setdefault(name,{})['print_mesh']={'watertight':bool(mesh.is_watertight),'winding_consistent':bool(mesh.is_winding_consistent),'connected_components':len(mesh.split()),'volume_mm3':float(mesh.volume),'bounds_mm':mesh.bounds.tolist()}
        assert mesh.is_watertight and mesh.is_winding_consistent and len(mesh.split())==1,name
    (out/'optional').mkdir(exist_ok=True)
    export(coupon,out/'optional'/'fit_coupon_NOT_AN_ASSEMBLY_PART.stl')
    cm=trimesh.load_mesh(out/'optional'/'fit_coupon_NOT_AN_ASSEMBLY_PART.stl')
    assert coupon.isValid() and len(coupon.Solids())==1 and cm.is_watertight and cm.is_winding_consistent and len(cm.split())==1
    metrics['fit_coupon']={'valid':True,'solids':1,'watertight':True,'print_bounds_mm':cm.bounds.tolist()}
    board=cq.importers.importStep(str(a.board)).val().translate((0,0,5))
    # Four omitted VRML models and undersized generic STEP bodies are not empty space.
    envelopes=[cq.Workplane('XY').box(*e['size'],centered=(True,True,False)).translate((*e['xy'],6.6)).val() for e in ENVELOPES]
    switches=[]
    for x,y in BUTTONS:
        body=cq.Workplane('XY').box(5.15,5.15,1.2,centered=(True,True,False)).translate((x,y,6.6)).val()
        switches.append(body.fuse(cyl(2,7.8,.3,x,y)))
    missing=cq.Compound.makeCompound([*envelopes,*switches]);export(missing,out/'reference'/'omitted_component_envelopes.step')
    # Maximum switch-height envelope is used for case clearance, separate from
    # actuator nominal kinematics. It is not a certified motion/overload model.
    swmax=cq.Compound.makeCompound([cq.Workplane('XY').box(7.1,5.5,1.75,centered=(True,True,False)).translate((x,y,6.6)).val() for x,y in BUTTONS])
    export(swmax,out/'reference'/'switch_maximum_envelopes.step')
    export(board,out/'reference'/'PCB_assembly_coordinates_NOT_FOR_PRINT.step')
    nominalpcb=rounded(80,50,2,5,1.6)
    for x,y in HOLES: nominalpcb=nominalpcb.cut(cyl(2.7,4.9,1.8,x,y))
    checks={'base_lid_intersection_mm3':base.intersect(lid).Volume(),
            'base_nominal_PCB_intersection_mm3':base.intersect(nominalpcb).Volume(),
            'lid_nominal_PCB_intersection_mm3':lid.intersect(nominalpcb).Volume()}
    for n,s in [('base',base),('lid',lid)]:
        checks[f'{n}_actual_STEP_intersection_mm3']=s.intersect(board).Volume()
        checks[f'{n}_omitted_component_intersection_mm3']=s.intersect(missing).Volume()
        checks[f'{n}_switch_maximum_intersection_mm3']=s.intersect(swmax).Volume()
    for i,(x,y) in enumerate(BUTTONS):
        button=plunger.translate((x,y,0))
        checks[f'button_{i}_lid_intersection_mm3']=button.intersect(lid).Volume()
        checks[f'button_{i}_PCB_STEP_intersection_mm3']=button.intersect(board).Volume()
        checks[f'button_{i}_unpressed_envelope_intersection_mm3']=button.intersect(missing).Volume()
    for x in (-10,80.475):
        # Conservative rectangular overmold path up to receptacle face; 14 x 7.4.
        depth=9.525
        plug=cq.Workplane('XY').box(depth,14,7.4,centered=(False,True,True)).translate((x,25,8.33)).val()
        checks[f'plug_path_{x}_case_intersection_mm3']=plug.intersect(base.fuse(lid)).Volume()
    print(json.dumps(checks,indent=2),flush=True)
    assert max(abs(v) for v in checks.values())<1e-5,'interference found'
    # Fastener envelopes include full thread major diameter, not rendered threads.
    fasteners=[]
    for x,y in HOLES:
        screw=cyl(2.5,.6,12,x,y).fuse(cyl(4.5,12.6,2.5,x,y))
        nut=hex_prism(5,1.2,2,x,y).cut(cyl(2.5,1.1,2.2,x,y))
        fasteners.extend([screw,nut])
        for n,s in [('base',base),('lid',lid),('PCB',nominalpcb)]:
            checks[f'{n}_screw_{x}_{y}_intersection_mm3']=s.intersect(screw).Volume()
        checks[f'base_nut_{x}_{y}_intersection_mm3']=base.intersect(nut).Volume()
    hardware=cq.Compound.makeCompound(fasteners)
    export(hardware,out/'reference'/'M2p5_hardware_envelopes_NOT_FOR_PRINT.step')
    assert max(abs(v) for v in checks.values())<1e-5,'hardware interference found'
    assy=cq.Assembly(name='FD21C_RevC4_6_Enclosure_E2')
    assy.add(base,name='base',color=cq.Color(.15,.2,.25))
    assy.add(lid,name='lid',color=cq.Color(.25,.32,.38))
    assy.add(board,name='PCB_reference_NOT_FOR_PRINT',color=cq.Color(.12,.35,.2))
    assy.add(missing,name='missing_component_envelopes_NOT_FOR_PRINT',color=cq.Color(.4,.4,.4))
    assy.add(hardware,name='M2p5_hardware_NOT_FOR_PRINT',color=cq.Color(.65,.68,.70))
    for i,(x,y) in enumerate(BUTTONS): assy.add(plunger.translate((x,y,0)),name=f'button_{i+1}',color=cq.Color(.95,.46,.13))
    assy.export(str(out/'step'/'FD21C-C4.6-E2-assembly.step'))
    manifest={'parameters':P,'mounting_holes_xy_mm':HOLES,'button_xy_mm':BUTTONS,'led_xy_mm':LEDS,'vent_centers_xy_mm':VENTS,'component_envelopes':ENVELOPES,'metrics':metrics,'checks':checks,
              'print_to_assembly_transforms':{'base':'translate(-3,-3,0)','lid':'rotate X 180 degrees, then translate(-3,53,15.6)','button_print_2':'translate(x-3.9,y-3.9,8.6), centers (53,40), (64,40)'},
              'notes':['Nominal CAD checks only; no manufactured sample or test print.',
                       'Board STEP substrate thickness 1.51; nominal finished 1.6 used separately for fit.',
                       'Floating buttons: 0.5 lift from nominal gravity contact, max 1.4 exposure; no independent overtravel stop.',
                       'Printed base/lid perimeter carries fastener compression. PCB capture clearance 0.2 mm.',
                       'Screw tips recessed 0.60 nominal, 0.25 minimum for length +0.35 mm, before print errors.',
                       'Nut slot depth 3.2, screw head bearing Z12.6; standard M2.5x12 and nuts, no washers.',
                       'Hole sizes and clearances depend on printer calibration; use optional fit coupon before final print.'],
              'source_PCB_sha256':PCB_SHA256,
              'board_step_sha256':hashlib.sha256(a.board.read_bytes()).hexdigest()}
    (out/'parameters-and-validation.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print('SUCCESS',flush=True)

if __name__=='__main__': main()
