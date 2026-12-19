# FD21C RevC4.6 / E2 独立机械复核

结论：**PASS_NOMINAL_GEOMETRY；189/189项通过**。直接导入实际STEP/STL，未导入建模生成器，未修改CAD。

实体尺寸核对：主体86×56×15.6mm，含提起状态按杆最大高17mm；底座打印体86×56×12mm，上盖打印体86×56×8.8mm，按杆7.8×7.8×8.4mm。三种STL均封闭、法线一致、单连通，正确打印姿态底面Z0，逆变换后采样表面与装配STEP一致。可选试配片32×16×4mm。

按冻结PCB另建80×50×1.6mm、R2、四Ø2.7孔名义板验证。底面支撑Z5，上限捕获Z6.8，保留0.2mm名义间隙。上下壳没有体积重叠；下压0.01mm时外周产生干涉，确认壳周存在实际闭合止口。PCB、器件最大包络及SW含引脚7.1×5.5×1.75包络与壳体均不干涉。

四处紧固件均检查：M2.5螺杆、Ø4.5×2.5头及顶部插入路径、普通AF5/厚2螺母及底部插入路径均无干涉；最小AF4.82螺母旋转30°受到槽壁阻挡。实际头承面Z12.6、螺母槽顶Z3.2已用几何探针核实。最长/最短12.35/11.65mm螺钉仍避开PCB/壳体；尖端Z0.25–0.95未计打印误差。

USB两侧14×7.4mm插头外皮路径通过；两按杆上提、重力接触及0.1/0.2/0.25/0.3mm名义开关行程通过，细端避开固定金属盖，随动按头单独处理。挡肩阻止向外脱出，Ø6导孔可通过Ø5.98且阻挡Ø6.02；Ø4灯孔可通过Ø3.98且阻挡Ø4.02。

## 必须保留的边界

- No physical first print or assembled-board sample has been tested; hole size, shrinkage, tolerances, nut seating and free button return require actual fit.
- Floating buttons have no independent inward overtravel or overload stop. Only nominal actuator states0.1/0.2/0.25/0.3mm were checked; XKB drawing height+/-0.05 and FDM lateral/vertical tolerances are not certified by these tests.
- M2.5x12 length11.65-12.35mm gives tipZ0.25-0.95 before FDM error. Complete male-profile thread overlap is conservatively1.70mm nominal and1.35mm shortest screw before nut chamfers; no full-nut-engagement or load rating is claimed.
- PCB nominal upper capture gap0.2mm; perimeter closure, not PCB crushing, should take clamping load.
- USB overmold qualification is only the declared14x7.4mm envelope up to receptacle front, not every cable.
- No-plungerD6hole is7.5mm deep to actuator and requires a blunt nonconductive service tool, not fingertip access.
- Electrical behavior, actual firmware flashing, heat rise, drop/impact, screw torque and switch lifetime are outside this CAD review.

逐项结果、测量和源STEP/STL/JSON的SHA256保存在同目录`independent-mechanical-review.json`；复现脚本为`build/enclosure-c46/audit_c46.py`。本文件是数字装配复核，不是实物试装通过证明。
