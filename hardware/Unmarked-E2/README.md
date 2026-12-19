# 无字上盖参考件

依据原 E2 参数和按杆坐标重建，省略全部顶面文字切削。上盖外廓 86 × 56 mm。STEP 是装配坐标，STL 已按外顶面贴床转换成打印方向。打印方向的上盖高度 8.8 mm，包含内柱。它是供结构核对和试装的参考件，未经实物打印或到货比对。

仅需要无字上盖时选 lid-blank-print.stl 1 件。下壳和按杆沿用 ../Enclosure/stl/base.stl 1 件、button_print_2.stl 2 件。不要同时打印原带字上盖。其余紧固件和装配见 ../Enclosure/README.md。出货客户正常使用无需拆机。

复现方法：复制 ../Enclosure/source/build_enclosure_c46.py，在副本 make_parts() 内省略上盖文字切削循环，然后照原始坐标导出。请将输出另存，不要覆盖随包核验过的原始 E2 资料。
