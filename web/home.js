'use strict';
// 中英文词条。zh 为原始文案，务必与界面契约一致；en 为英文初稿，待人工审校。
// 带 {name} 的是占位符，由 t(key,{name:...}) 填充。
FD21C_I18N.register({
  zh: {
    'doc.title': 'FD21C · 开箱自检',
    'header.sub': '本机工具台　·　量产配套 8f2aa03c',
    'hero.step': '01　/　接线',
    'hero.h1': '第一次，只接左口。',
    'hero.p': '顶面朝上，把两颗按键摆在右上角。<b>左口 CONTROL</b> 接电脑。右口 TARGET 先留空，两颗键都不用按。',
    'hero.tip': '<b>刚才误进了 ISP？</b> 还没擦写就松开 BOOT，轻按一次最右边的 RESET。等 3 秒，再做下方自检。写入中请保持连接。',
    'hero.imgAlt': '左口 CONTROL，右口 TARGET，左键 BOOT，右键 RESET。点开大图',
    's2.step': '02　/　CONTROL',
    's2.h2': '检查这块板',
    's2.p': '选择插入左口后新增的 CH341 串口。只接一块板，先关闭其他串口工具。',
    'ports.ariaLabel': 'CONTROL 串口',
    'ports.placeholder': '请选择串口',
    'ports.selectPrompt': '请选择 CONTROL 串口',
    'btn.refresh': '刷新串口',
    'btn.check': '开箱自检',
    'btn.blink': '闪灯找板',
    'btn.recover': '恢复链路',
    's2.muted': '“恢复链路”会静默等待 5.25 秒，不写固件。闪灯会让右下角 ACT 闪三次。',
    'result.waiting': '等待检查',
    'btn.save': '导出脱敏结果',
    'note.default': '自检会读取板型、版本、时钟、UID 末四位，并执行三次回环检查。',
    's3.step': '03　/　TARGET',
    's3.h2': '让测试电脑发现设备',
    's3.p': '先通过自检，再把右口接到授权测试电脑。按下方按钮后，板子将用 20 秒演示 USB 枚举。请看系统的 USB 设备列表，结束后回看结果。',
    's3.allow': '我已确认接的是授权测试主机。',
    'btn.demo': '启动枚举演示',
    'btn.stop': '提前停止',
    's3.muted': '只响应基本设备识别。无键盘输入，不挂载磁盘。完成后自动断开模拟设备。',
    's4.step': '04　/　排查',
    's4.h2': '暂时没有响应？',
    's4.d1.sum': '列表为空或端口打不开',
    's4.d1.body': '换可传数据的 USB 线、直连电脑。若没有串口，按需安装 <a href="https://www.wch-ic.com/downloads/CH341SER_EXE.html" target="_blank" rel="noopener">Windows 驱动</a> 或 <a href="https://www.wch-ic.com/downloads/CH341SER_MAC_ZIP.html" target="_blank" rel="noopener">macOS 驱动</a>。有串口仍超时，再试恢复链路。',
    's4.d2.sum': '升级中断或确认需要重装',
    's4.d2.body': '应用损坏可先选 CONTROL 单线升级。引导程序损坏才需要双线救援。两线接同一电脑，再按图操作。切勿在写入中复位。',
    's4.keysAlt': '按住 BOOT，再按下 RESET，先松 RESET，再松 BOOT。',
    's4.flashLink': '打开固件工具 →',
    'footer': 'FD21C　/　USB Full Speed　　·　　点击设备操作才会打开串口。请勿同时打开多个工具。',
    'suffix.ch341': '  ·  CH341',
    'suffix.verify': '  ·  请核对',
    'api.errDefault': '请刷新工具台再试。',
    'busy.title': '正在处理',
    'busy.recover': '请保持串口空闲，等待 5.25 秒。',
    'busy.connect': '请保持连接。',
    'demo.counting': '正在枚举 · {sec} 秒',
    'demo.countingNote': '在测试主机的 USB 列表中找 FD21C Enumeration 或 1209:0001。结束后会自动释放串口。',
    'ports.pick': '请选择 CONTROL',
    'ports.none': '没有找到 CONTROL',
    'ports.pickNote': '核对插拔前后的串口变化，选好端口后点“开箱自检”。',
    'ports.noneNote': '保持左口连接，换一根能传数据的线，检查 CH341 驱动后再刷新。请勿因此重刷。',
    'check.fail': '检查未通过',
    'check.review': '已读取，请复核',
    'check.pass': 'CONTROL 自检通过',
    'check.failNote': '时钟或状态异常。导出结果并联系售后。',
    'check.reviewNote': '检查版本和异常计数，先导出结果。请勿直接重刷。',
    'check.passNote': '三次 PING 均正确。要检查右口，请继续第 03 步。',
    'metric.id': '{pcb}  /  v{fw}  /  UID ****{tail}',
    'metric.clock': '时钟    {sys} / {usb} MHz',
    'metric.vbusYes': '检测到 VBUS，尚未验证枚举',
    'metric.vbusNo': '未检测到 VBUS，单线时正常',
    'metric.target': 'TARGET  {vbus}',
    'metric.errors': '接收错误 {rx}    事件溢出 {ov}',
    'blink.title': '已发送三次闪灯指令',
    'blink.note': '观察右下角 ACT 窗口。指令完成不代表已验证发光。',
    'recover.ok': '链路已恢复',
    'recover.review': '状态需要复核',
    'recover.okNote': '请重新做一次开箱自检。',
    'recover.reviewNote': '请导出结果并联系售后。',
    'demo.configSeen': '主机已选择配置 1',
    'demo.noConfig': '未观察到配置完成',
    'demo.stopped': '演示已停止。',
    'demo.ended': '演示已结束。',
    'demo.pass': '若系统也显示设备，则本次枚举通过。',
    'demo.fail': '请检查右侧数据线与主机状态。部分系统无匹配驱动，不需要为演示安装驱动。',
    'err.title': '操作未完成',
    'err.note': '先关其他串口工具，检查左口和端口号。没有正在烧录时，可松开 BOOT 后点按 RESET，再试恢复链路。',
    'port.selected': '已选择串口',
    'port.selectFirst': '请先选择串口',
    'stop.failTitle': '停止请求未送达',
    'stop.failNote': '等待本次演示自动结束。',
    'file.title': '请从启动脚本进入',
    'file.note': 'Windows 双击 start-windows.cmd，macOS 用 bash start-mac.command。'
  },
  en: {
    'doc.title': 'FD21C · Out-of-box Self-test',
    'header.sub': 'Local toolbench　·　Factory build 8f2aa03c',
    'hero.step': '01　/　CABLING',
    'hero.h1': 'First time? Connect the left port only.',
    'hero.p': 'Top side up, both buttons at the top-right corner. Plug <b>the left CONTROL port</b> into the computer. Leave the right TARGET port empty and press neither button.',
    'hero.tip': '<b>Entered ISP by mistake?</b> If nothing was erased yet, release BOOT and tap the rightmost RESET once. Wait about 3 seconds, then run the self-test below. Stay connected during any write.',
    'hero.imgAlt': 'Left CONTROL port, right TARGET port, left BOOT button, right RESET button. Click to enlarge.',
    's2.step': '02　/　CONTROL',
    's2.h2': 'Check this board',
    's2.p': 'Select the CH341 serial port that appears after plugging the left port in. Connect only one board, and close other serial tools first.',
    'ports.ariaLabel': 'CONTROL serial port',
    'ports.placeholder': 'Select a serial port',
    'ports.selectPrompt': 'Select the CONTROL serial port',
    'btn.refresh': 'Refresh ports',
    'btn.check': 'Run self-test',
    'btn.blink': 'Blink to locate',
    'btn.recover': 'Recover link',
    's2.muted': '“Recover link” waits 5.25 s silently and writes no firmware. Blinking makes the ACT light at the bottom-right flash three times.',
    'result.waiting': 'Waiting for a check',
    'btn.save': 'Export redacted result',
    'note.default': 'The self-test reads board type, version, clock and the last four digits of the UID, then runs three loopback checks.',
    's3.step': '03　/　TARGET',
    's3.h2': 'Let a test computer discover the device',
    's3.p': 'Pass the self-test first, then connect the right port to an authorized test computer. After the button below, the board demonstrates USB enumeration for 20 seconds. Watch the system USB device list, then review the result.',
    's3.allow': 'I confirm this is an authorized test host.',
    'btn.demo': 'Start enumeration demo',
    'btn.stop': 'Stop early',
    's3.muted': 'Responds to basic device identification only. No keyboard input, no disk mounting. The emulated device detaches automatically when done.',
    's4.step': '04　/　TROUBLESHOOTING',
    's4.h2': 'No response yet?',
    's4.d1.sum': 'List is empty or the port won’t open',
    's4.d1.body': 'Use a data-capable USB cable, directly to the computer. With no serial port, install the <a href="https://www.wch-ic.com/downloads/CH341SER_EXE.html" target="_blank" rel="noopener">Windows driver</a> or <a href="https://www.wch-ic.com/downloads/CH341SER_MAC_ZIP.html" target="_blank" rel="noopener">macOS driver</a> as needed. If a port exists but still times out, try Recover link.',
    's4.d2.sum': 'Upgrade interrupted, or a reinstall is needed',
    's4.d2.body': 'For a corrupted application, choose CONTROL single-cable upgrade first. Two-cable rescue is only for a corrupted bootloader. Connect both cables to the same computer, then follow the diagram. Never reset during a write.',
    's4.keysAlt': 'Hold BOOT, then press RESET; release RESET first, then BOOT.',
    's4.flashLink': 'Open firmware tool →',
    'footer': 'FD21C　/　USB Full Speed　　·　　The serial port opens only when you act on the device. Do not open several tools at once.',
    'suffix.ch341': '  ·  CH341',
    'suffix.verify': '  ·  please verify',
    'api.errDefault': 'Please refresh the toolbench and try again.',
    'busy.title': 'Working',
    'busy.recover': 'Keep the serial port idle and wait 5.25 s.',
    'busy.connect': 'Stay connected.',
    'demo.counting': 'Enumerating · {sec} s',
    'demo.countingNote': 'Look for FD21C Enumeration or 1209:0001 in the test host’s USB list. The port is released automatically when done.',
    'ports.pick': 'Select CONTROL',
    'ports.none': 'CONTROL not found',
    'ports.pickNote': 'Compare the ports before and after plugging in, pick one, then click Run self-test.',
    'ports.noneNote': 'Keep the left port connected, swap in a data-capable cable, check the CH341 driver, then refresh. Do not reflash because of this.',
    'check.fail': 'Check did not pass',
    'check.review': 'Read; please review',
    'check.pass': 'CONTROL self-test passed',
    'check.failNote': 'Clock or state is abnormal. Export the result and contact support.',
    'check.reviewNote': 'Check the version and error counts; export the result first. Do not reflash directly.',
    'check.passNote': 'All three PINGs were correct. To check the right port, continue to step 03.',
    'metric.id': '{pcb}  /  v{fw}  /  UID ****{tail}',
    'metric.clock': 'Clock    {sys} / {usb} MHz',
    'metric.vbusYes': 'VBUS detected; enumeration not yet verified',
    'metric.vbusNo': 'No VBUS; normal for a single-cable setup',
    'metric.target': 'TARGET  {vbus}',
    'metric.errors': 'RX errors {rx}    Event overflows {ov}',
    'blink.title': 'Sent three blink commands',
    'blink.note': 'Watch the ACT window at the bottom-right. A completed command does not confirm the light actually lit.',
    'recover.ok': 'Link recovered',
    'recover.review': 'State needs review',
    'recover.okNote': 'Please run the self-test once more.',
    'recover.reviewNote': 'Please export the result and contact support.',
    'demo.configSeen': 'Host selected configuration 1',
    'demo.noConfig': 'Configuration completion not observed',
    'demo.stopped': 'Demo stopped.',
    'demo.ended': 'Demo finished.',
    'demo.pass': 'If the system also shows the device, this enumeration passed.',
    'demo.fail': 'Check the right-side data cable and host state. Some systems have no matching driver; no driver needs installing for the demo.',
    'err.title': 'Operation incomplete',
    'err.note': 'Close other serial tools first, and check the left port and port number. When nothing is being flashed, you may release BOOT, tap RESET, then try Recover link.',
    'port.selected': 'Port selected',
    'port.selectFirst': 'Select a serial port first',
    'stop.failTitle': 'Stop request not delivered',
    'stop.failNote': 'Wait for this demo to end on its own.',
    'file.title': 'Please enter via the launcher',
    'file.note': 'On Windows double-click start-windows.cmd; on macOS use bash start-mac.command.'
  }
});

const el=id=>document.getElementById(id), port=el('ports');
let busy='', verified='', latest=null, view=null;
async function api(action) {
  const r=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json','X-Session':document.querySelector('meta[name=session]').content},body:JSON.stringify({action,port:port.value,authorized:el('allow').checked,lang:FD21C_I18N.lang})});
  const obj=await r.json();
  if(!r.ok) throw Error(obj.error||t('api.errDefault'));
  return obj;
}
function render(){
  for(const id of ['check','blink','recover']) el(id).disabled=!!busy||!port.value;
  el('refresh').disabled=port.disabled=el('allow').disabled=!!busy;
  el('stop').disabled=busy!=='demo';
  el('demo').disabled=!!busy||!port.value||verified!==port.value||!el('allow').checked;
  el('save').disabled=!!busy||!latest;
  document.querySelector('.link').classList.toggle('locked',!!busy);
}
function show(title,msg='',stats=''){
  el('result').textContent=title;el('note').textContent=msg;el('metrics').textContent=stats;
}
// 根据最近一次动作的数据，用当前语言重绘结果区（供语言切换时复用）。
function paintResult(){
  if(!view)return;
  const d=view.d;
  if(view.kind==='ports'){
    const sel=port.value;
    port.replaceChildren(new Option(t('ports.selectPrompt'),''));
    for(const i of d)port.add(new Option(i.port+(i.known?t('suffix.ch341'):t('suffix.verify')),i.port));
    if(port.options&&[...port.options].some(o=>o.value===sel))port.value=sel;
    show(d.length?t('ports.pick'):t('ports.none'),d.length?t('ports.pickNote'):t('ports.noneNote'));
  }else if(view.kind==='check'){
    const i=d.info, st=d.state, ok=d.passed&&!d.review;
    const vbus=(st.flags&1)?t('metric.vbusYes'):t('metric.vbusNo');
    show(!d.passed?t('check.fail'):d.review?t('check.review'):t('check.pass'),
      !d.passed?t('check.failNote'):d.review?t('check.reviewNote'):t('check.passNote'),
      [t('metric.id',{pcb:i.pcb,fw:i.firmware,tail:d.uid_tail}),
       t('metric.clock',{sys:i.sysclk_hz/1e6,usb:i.usbclk_hz/1e6}),
       t('metric.target',{vbus}),
       t('metric.errors',{rx:st.rx_errors,ov:st.event_overflows})].join('\n'));
  }else if(view.kind==='blink'){
    show(t('blink.title'),t('blink.note'));
  }else if(view.kind==='recover'){
    show(d.ready?t('recover.ok'):t('recover.review'),d.ready?t('recover.okNote'):t('recover.reviewNote'));
  }else if(view.kind==='demo'){
    show(d.configuration_seen?t('demo.configSeen'):t('demo.noConfig'),
      (d.stopped?t('demo.stopped'):t('demo.ended'))+(d.configuration_seen?t('demo.pass'):t('demo.fail')),d.events.join(' → '));
  }else if(view.kind==='error'){
    show(t('err.title'),t('err.note'),view.msg);
  }
}
async function act(a){
  if(busy)return;
  busy=a;latest=null;view=null;
  if(a==='check'||a==='ports'||a==='recover')verified='';
  if(a==='ports')el('allow').checked=false;
  if(a==='ports')port.replaceChildren(new Option(t('ports.selectPrompt'),''));
  let timer;
  show(t('busy.title'),a==='recover'?t('busy.recover'):t('busy.connect'));
  if(a==='demo'){
    let left=20;
    const label=()=>show(t('demo.counting',{sec:left}),t('demo.countingNote'));
    label();timer=setInterval(()=>{left=Math.max(0,left-1);label()},1000);
  }
  render();
  try{
    const d=await api(a);
    if(a==='ports'){
      view={kind:'ports',d};paintResult();
    }else if(a==='check'){
      if(d.passed&&!d.review)verified=port.value;
      view={kind:'check',d};paintResult();
    }else if(a==='blink'){
      view={kind:'blink',d};paintResult();
    }else if(a==='recover'){
      view={kind:'recover',d};paintResult();
    }else{
      view={kind:'demo',d};paintResult();
    }
    if(a!=='ports')latest={action:a,time:new Date().toISOString(),data:d};
  }catch(e){
    verified='';view={kind:'error',msg:String(e.message)};paintResult();
  }finally{
    clearInterval(timer);busy='';render();
  }
}
for(const id of ['check','blink','demo','recover'])el(id).onclick=()=>act(id);
el('refresh').onclick=()=>act('ports');
port.onchange=()=>{verified='';latest=null;view=null;el('allow').checked=false;show(t('port.selected'),port.value||t('port.selectFirst'));render()};
el('allow').onchange=render;
el('stop').onclick=()=>api('stop').catch(()=>{view=null;show(t('stop.failTitle'),t('stop.failNote'))});
el('save').onclick=()=>{
 if(!latest)return;
 const a=document.createElement('a');a.download='FD21C-'+latest.action+'-'+Date.now()+'.json';
 a.href=URL.createObjectURL(new Blob([JSON.stringify(latest,null,2)],{type:'application/json'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
};
document.querySelector('.link').onclick=e=>{if(busy)e.preventDefault()};
FD21C_I18N.applyStatic();
FD21C_I18N.wireToggles();
FD21C_I18N.onChange(()=>{paintResult();render()});
if(location.protocol==='file:'){view=null;show(t('file.title'),t('file.note'));render()}
else act('ports');
