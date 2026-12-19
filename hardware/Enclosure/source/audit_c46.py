#!/usr/bin/env python3
"""Independent read-only geometry audit of actual E2 STEP/STL exports; no builder import."""
from pathlib import Path
import argparse,hashlib,json,math
import numpy as np
import cadquery as cq
import trimesh
B=Path(__file__).resolve().parents[2]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--out',type=Path,default=B/'deliverables/FD21C-RevC4.6-Enclosure-E2',help='Existing E2 artifact directory to audit and write reports into')
parser.add_argument('--pcb',type=Path,default=B/'deliverables/FD21C-RevC4.6/KiCad/FD21C-RevC4.kicad_pcb',help='Frozen final RevC4.6 KiCad PCB to verify')
args=parser.parse_args()
D=args.out.expanduser().resolve()
checks=[];m={}
def ck(name,ok,detail=None):checks.append({'name':name,'pass':bool(ok),'detail':detail})
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load(name):return cq.importers.importStep(str(D/name)).val()
def box(x,y,z,w,h,t):return cq.Workplane('XY').box(w,h,t,centered=(False,False,False)).translate((x,y,z)).val()
def cyl(x,y,z,d,h):return cq.Solid.makeCylinder(d/2,h,cq.Vector(x,y,z))
def hexn(x,y,z,af,h):return cq.Workplane('XY').polygon(6,af/math.cos(math.pi/6)).extrude(h).translate((x,y,z)).val()
def vol(a,b):return abs(a.intersect(b).Volume())
def bounds(s):
 b=s.BoundingBox();return [b.xmin,b.ymin,b.zmin,b.xmax,b.ymax,b.zmax]
def clear(name,a,b):
 v=vol(a,b);ck(name,v<1e-5,{'intersection_mm3':v});return v
inputfiles=[*sorted((D/'step').glob('*.step')),*sorted((D/'stl').glob('*.stl')),*sorted((D/'reference').glob('*.step')),*sorted((D/'optional').glob('*.stl')),D/'parameters-and-validation.json']
initialhash={str(p.relative_to(D)):sha(p)for p in inputfiles}
base=load('step/base_assembly_coordinates.step');lid=load('step/lid_assembly_coordinates.step');button=load('step/button_local_assembly_coordinates.step')
board=load('reference/PCB_assembly_coordinates_NOT_FOR_PRINT.step');missing=load('reference/omitted_component_envelopes.step');switchmax=load('reference/switch_maximum_envelopes.step');hardware=load('reference/M2p5_hardware_envelopes_NOT_FOR_PRINT.step')
parts={'base':base,'lid':lid,'button':button}
paths={'base':'base.stl','lid':'lid.stl','button':'button_print_2.stl'}
expected={'base':[86,56,12],'lid':[86,56,8.8],'button':[7.8,7.8,8.4]}
print('Imported all STEP parts',flush=True)
for name,s in parts.items():
 ck(name+' STEP is one valid solid',s.isValid() and len(s.Solids())==1,{'solids':len(s.Solids()),'volume_mm3':s.Volume()})
 mesh=trimesh.load_mesh(D/'stl'/paths[name],process=True)
 ck(name+' mesh closed oriented single component',mesh.is_watertight and mesh.is_winding_consistent and len(mesh.split(only_watertight=False))==1 and mesh.volume>0,{'watertight':bool(mesh.is_watertight),'winding_consistent':bool(mesh.is_winding_consistent),'components':len(mesh.split(only_watertight=False)),'volume_mm3':float(mesh.volume)})
 ck(name+' mesh finite and without degenerate triangles',np.isfinite(mesh.vertices).all() and np.all(mesh.area_faces>1e-12))
 ck(name+' print bounds match dimensions and touch Z0',np.allclose(mesh.extents,expected[name],atol=.03) and abs(mesh.bounds[0,2])<1e-5,mesh.bounds.tolist())
 delta=abs(mesh.volume-s.Volume())/s.Volume();ck(name+' STL STEP volume agrees within0.5percent',delta<.005,{'relative_error':float(delta)})
 v=mesh.copy()
 if name=='base':v.apply_translation([-3,-3,0])
 elif name=='lid':v.apply_transform(np.diag([1,-1,-1,1]));v.apply_translation([-3,53,15.6])
 else:v.apply_translation([-3.9,-3.9,8.6])
 b=bounds(s);ck(name+' restored print pose matches assembly bounds',np.allclose(v.bounds,[b[:3],b[3:]],atol=.03),v.bounds.tolist())
 sample=v.triangles_center[np.linspace(0,len(v.faces)-1,64,dtype=int)]
 distances=[cq.Vertex.makeVertex(*pt).distance(s)for pt in sample]
 ck(name+' restored STL surfaces coincide with assembly STEP',max(distances)<.05,{'sampled_faces':len(sample),'max_distance_mm':max(distances)})
 m[name]={'step_volume_mm3':s.Volume(),'mesh_volume_mm3':float(mesh.volume),'mesh_faces':len(mesh.faces),'assembly_bounds':b}
mesh=trimesh.load_mesh(D/'optional/fit_coupon_NOT_AN_ASSEMBLY_PART.stl',process=True)
ck('fit coupon STL is closed oriented single printable solid',mesh.is_watertight and mesh.is_winding_consistent and len(mesh.split(only_watertight=False))==1 and np.allclose(mesh.extents,[32,16,4],atol=.03) and abs(mesh.bounds[0,2])<1e-5,{'bounds':mesh.bounds.tolist(),'volume':float(mesh.volume)})
print('STEP/STL shapes and print poses checked',flush=True)
boardpath=args.pcb.expanduser().resolve()
ck('frozen final electrical PCB hash unchanged',sha(boardpath)=='67b7a477dea88115087dde0e5a1e0b3d23e6d8579b8551e075d82268bbda7e75',sha(boardpath))
nom=cq.Workplane('XY').box(80,50,1.6,centered=(False,False,False)).edges('|Z').fillet(2).translate((0,0,5)).val()
holes=[(4,4),(76,4),(4,46),(76,46)]
for x,y in holes:nom=nom.cut(cyl(x,y,4.9,2.7,1.8))
clear('base and lid have no volumetric interference',base,lid)
case=base.fuse(lid)
ck('assembled case actual envelope86x56x15.6',np.allclose(bounds(case),[-3,-3,0,83,53,15.6],atol=1e-5),bounds(case))
for n,s in [('base',base),('lid',lid)]:
 clear(n+' clears independently recreated nominal1.6mm PCB',s,nom)
 clear(n+' clears exported assembled PCB components',s,board)
 clear(n+' clears missing-component conservative envelopes',s,missing)
 clear(n+' clears switch maximum body-and-lead envelopes',s,switchmax)
for i,s in enumerate(switchmax.Solids(),1):
 bb=bounds(s);size=[bb[j+3]-bb[j]for j in range(3)];ck('switch maximum envelope'+str(i)+' includes7.1x5.5x1.75',np.allclose(size,[7.1,5.5,1.75],atol=1e-5),size)
# Physical independent fastener envelopes for nominal and manufacturer length limits.
fastener_records=[]
for index,(x,y)in enumerate(holes,1):
 for L in [11.65,12,12.35]:
  tip=12.6-L;shank=cyl(x,y,tip,2.5,L)
  for n,s in [('base',base),('lid',lid),('nominalPCB',nom)]:clear(f'H{index} length{L} M2.5 shank clears '+n,s,shank)
  fastener_records.append({'hole':index,'underhead_length_mm':L,'tip_z_mm':round(tip,4)})
 head=cyl(x,y,12.6,4.5,2.5)
 clear(f'H{index} DIN912 head fits pocket',lid,head)
 clear(f'H{index} screw head can enter from top',lid,cyl(x,y,12.6,4.5,15))
 ck(f'H{index} head bearing surface atZ12.6',all(lid.isInside((x+2*math.cos(a),y+2*math.sin(a),12.59),1e-6) and not lid.isInside((x+2*math.cos(a),y+2*math.sin(a),12.61),1e-6)for a in np.linspace(0,2*math.pi,8,endpoint=False)))
 nut=hexn(x,y,1.2,5,2)
 clear(f'H{index} max-size ordinary nut fits',base,nut)
 clear(f'H{index} nut can enter through open bottom',base,hexn(x,y,-3,5,6.2))
 turned=hexn(x,y,1.45,4.82,1.75).rotate((x,y,0),(x,y,1),30)
 ck(f'H{index} min-size nut cannot freely rotate30deg',vol(base,turned)>1e-3,{'interference_mm3':vol(base,turned)})
 ck(f'H{index} nut bears on real roofZ3.2',all(base.isInside((x+1.8*math.cos(a),y+1.8*math.sin(a),3.21),1e-6) and not base.isInside((x+1.8*math.cos(a),y+1.8*math.sin(a),3.19),1e-6)for a in np.linspace(0,2*math.pi,6,endpoint=False)))
 support=[];capture=[]
 for angle in np.arange(0,360,45):
  px=x+2*math.cos(math.radians(angle));py=y+2*math.sin(math.radians(angle))
  support.append(base.isInside((px,py,4.99),1e-6)and not base.isInside((px,py,5.01),1e-6))
  capture.append(lid.isInside((px,py,6.81),1e-6)and not lid.isInside((px,py,6.79),1e-6))
 ck(f'H{index} bottom support actualZ5',all(support))
 ck(f'H{index} upper capture actualZ6.8 nominalgap0.2',all(capture))
clear('exported hardware reference clears case',case,hardware)
clear('exported hardware reference clears nominalPCB',nom,hardware)
ck('exported hardware nominal boundsZ0.6to15.1',abs(bounds(hardware)[2]-.6)<1e-5 and abs(bounds(hardware)[5]-15.1)<1e-5,bounds(hardware))
ck('perimeter provides actual closing hard stop',vol(base,lid.translate((0,0,-.01)))>.1,{'intersection_after0.01_closure_mm3':vol(base,lid.translate((0,0,-.01)))})
m['fastener_tip_ranges']=fastener_records
print('Case, fasteners and nominal board fit checked',flush=True)
ports=[]
for x,label in [(-10,'CONTROL'),(80.475,'TARGET')]:
 plug=box(x,18,4.63,9.525,14,7.4)
 clear(label+'14x7.4 overmold swept insertion path clears case',case,plug)
 ports.append({'port':label,'design_overmold_mm':[14,7.4],'minimum_case_distance_mm':plug.distance(case),'recess_mm':2.525})
m['USB_insertions']=ports
# Switch0.1/0.2/0.25/0.3mm nominal travel; no overstress/production tolerance certification.
button_states=[]
for i,(x,y)in enumerate([(53,40),(64,40)],1):
 for state,dz,stroke in [('lifted',0,0),('gravity_contact',-.5,0),('pressed_min',-.6,.1),('pressed_typ',-.7,.2),('pressed_specification',-.75,.25),('pressed_max_nominal',-.8,.3)]:
  cap=button.translate((x,y,dz));clear(f'button{i} {state} clears lid',lid,cap);clear(f'button{i} {state} clears actual PCB STEP',board,cap)
  body=box(x-2.575,y-2.575,6.6,5.15,5.15,1.2)
  clear(f'button{i} {state} clears nominal fixed switch metal body',body,cap)
  if stroke<.3:clear(f'button{i} {state} clears moving actuator volume',cyl(x,y,7.8,2,.3-stroke),cap)
  bb=bounds(cap);button_states.append({'button':i,'state':state,'tip_z_mm':bb[2],'top_z_mm':bb[5],'exposure_above_lid_mm':bb[5]-15.6})
  ck(f'button{i} {state} stays reachable above lid',bb[5]-15.6>=.59)
 stem_path=cyl(x,y,6,5.4,12)
 clear(f'button{i} stem insertion from below clears guide',lid,stem_path)
 ck(f'button{i} flange prevents outward escape',vol(lid,button.translate((x,y,.05)))>.01,{'upward0.05_interference_mm3':vol(lid,button.translate((x,y,.05)))})
 clear(f'button{i} no-plunger service tool accessD1.5',lid,cyl(x,y,8.1,1.5,10))
 # Actual guide diameter bounded with circular probes rather than trustingJSON.
 clear(f'button{i} actual guide passesD5.98',lid,cyl(x,y,12.6,5.98,3.1))
 ck(f'button{i} actual guide blocksD6.02',vol(lid,cyl(x,y,12.6,6.02,3.1))>.01)
m['button_states']=button_states
for x,y,label in [(11.5,10,'PWR'),(73.5,10,'ACT')]:
 clear(label+'D3.98 LED sightline passes',lid,cyl(x,y,7,3.98,10))
 ck(label+' actualD4 opening blocksD4.02',vol(lid,cyl(x,y,12.6,4.02,3.1))>.01)
print('USB, button and light-opening checks complete',flush=True)
foot=button.intersect(box(-5,-5,8.6,10,10,.01));fb=bounds(foot)
ck('exported button tip isD1.2flat with45degree cone',1.19<=fb[3]-fb[0]<=1.23,fb)
ck('exported plunger top isZ17',abs(bounds(button)[5]-17)<1e-6)
# Record generator manifest as secondary metadata only, after physical tests.
manifest=json.loads((D/'parameters-and-validation.json').read_text())
ck('manifest revision agrees with physically audited E2',manifest['parameters']['revision']=='E2'and manifest['parameters']['pcb_revision']=='C4.6')
ck('all audited input STEP/STL/manifest bytes unchanged',initialhash=={str(p.relative_to(D)):sha(p)for p in inputfiles})
fail=[c for c in checks if not c['pass']]
report={'status':'PASS_NOMINAL_GEOMETRY'if not fail else'FAIL','checks':len(checks),'passed':len(checks)-len(fail),'failures':fail,'scope':'Independent read-only imports of actual exported STEP/STL; no builder import or CAD modification. Numeric measurements and boolean/probe tests are performed on export geometry.','measurements':m,'results':checks,'file_sha256':initialhash,'audit_script_sha256':sha(Path(__file__)),
'limitations':['No physical first print or assembled-board sample has been tested; hole size, shrinkage, tolerances, nut seating and free button return require actual fit.','Floating buttons have no independent inward overtravel or overload stop. Only nominal actuator states0.1/0.2/0.25/0.3mm were checked; XKB drawing height+/-0.05 and FDM lateral/vertical tolerances are not certified by these tests.','M2.5x12 length11.65-12.35mm gives tipZ0.25-0.95 before FDM error. Complete male-profile thread overlap is conservatively1.70mm nominal and1.35mm shortest screw before nut chamfers; no full-nut-engagement or load rating is claimed.','PCB nominal upper capture gap0.2mm; perimeter closure, not PCB crushing, should take clamping load.','USB overmold qualification is only the declared14x7.4mm envelope up to receptacle front, not every cable.','No-plungerD6hole is7.5mm deep to actuator and requires a blunt nonconductive service tool, not fingertip access.','Electrical behavior, actual firmware flashing, heat rise, drop/impact, screw torque and switch lifetime are outside this CAD review.'],
'sources':{'fastener_button_review':str(B/'build/enclosure-c46/fastener-button-review.md'),'geometry_contract':str(B/'build/enclosure-c46/geometry-contract.json'),'screw_tolerances':'https://www.westfieldfasteners.co.uk/Standards/ScrewBolt-SHCap-M.html','nut':'https://eshop.boellhoff.de/out/media/pdf/DIN_934_Stahl_8_gv___en.pdf','switch_manufacturer':'https://www.lcsc.com/datasheet/lcsc_datasheet_2304140030_XKB-Connection-TS-1187A-B-A-B_C318884.pdf'}}
(D/'independent-mechanical-review.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
lines=['# FD21C RevC4.6 / E2 独立机械复核','',f"结论：**{report['status']}；{report['passed']}/{report['checks']}项通过**。直接导入实际STEP/STL，未导入建模生成器，未修改CAD。",'',
'实体尺寸核对：主体86×56×15.6mm，含提起状态按杆最大高17mm；底座打印体86×56×12mm，上盖打印体86×56×8.8mm，按杆7.8×7.8×8.4mm。三种STL均封闭、法线一致、单连通，正确打印姿态底面Z0，逆变换后采样表面与装配STEP一致。可选试配片32×16×4mm。','',
' independently generated '.strip() if False else '按冻结PCB另建80×50×1.6mm、R2、四Ø2.7孔名义板验证。底面支撑Z5，上限捕获Z6.8，保留0.2mm名义间隙。上下壳没有体积重叠；下压0.01mm时外周产生干涉，确认壳周存在实际闭合止口。PCB、器件最大包络及SW含引脚7.1×5.5×1.75包络与壳体均不干涉。','',
'四处紧固件均检查：M2.5螺杆、Ø4.5×2.5头及顶部插入路径、普通AF5/厚2螺母及底部插入路径均无干涉；最小AF4.82螺母旋转30°受到槽壁阻挡。实际头承面Z12.6、螺母槽顶Z3.2已用几何探针核实。最长/最短12.35/11.65mm螺钉仍避开PCB/壳体；尖端Z0.25–0.95未计打印误差。','',
'USB两侧14×7.4mm插头外皮路径通过；两按杆上提、重力接触及0.1/0.2/0.25/0.3mm名义开关行程通过，细端避开固定金属盖，随动按头单独处理。挡肩阻止向外脱出，Ø6导孔可通过Ø5.98且阻挡Ø6.02；Ø4灯孔可通过Ø3.98且阻挡Ø4.02。','',
'## 必须保留的边界','']
for x in report['limitations']:lines.append('- '+x)
if fail:
 lines+=['','## 未通过项','']
 for f in fail:lines.append('- '+f['name']+': '+json.dumps(f['detail'],ensure_ascii=False))
lines+=['','逐项结果、测量和源STEP/STL/JSON的SHA256保存在同目录`independent-mechanical-review.json`；复现脚本为`build/enclosure-c46/audit_c46.py`。本文件是数字装配复核，不是实物试装通过证明。']
(D/'independent-mechanical-review.md').write_text('\n'.join(lines)+'\n')
print(json.dumps({'status':report['status'],'checks':report['checks'],'passed':report['passed'],'failures':fail},ensure_ascii=False,indent=2),flush=True)
raise SystemExit(bool(fail))
