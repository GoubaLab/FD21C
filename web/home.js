'use strict';
const el=id=>document.getElementById(id), port=el('ports');
let busy='', verified='', latest=null;
async function api(action) {
  const r=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json','X-Session':document.querySelector('meta[name=session]').content},body:JSON.stringify({action,port:port.value,authorized:el('allow').checked})});
  const obj=await r.json();
  if(!r.ok) throw Error(obj.error||'请刷新工具台再试。');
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
async function act(a){
  if(busy)return;
  busy=a;latest=null;
  if(a==='check'||a==='ports'||a==='recover')verified='';
  if(a==='ports')el('allow').checked=false;
  if(a==='ports')port.replaceChildren(new Option('请选择 CONTROL 串口',''));
  let timer;
  show('正在处理',a==='recover'?'请保持串口空闲，等待 5.25 秒。':'请保持连接。');
  if(a==='demo'){
    let left=20;
    const label=()=>show('正在枚举 · '+left+' 秒','在测试主机的 USB 列表中找 FD21C Enumeration 或 1209:0001。结束后会自动释放串口。');
    label();timer=setInterval(()=>{left=Math.max(0,left-1);label()},1000);
  }
  render();
  try{
    const d=await api(a);
    if(a==='ports'){
      for(const i of d)port.add(new Option(i.port+(i.known?'  ·  CH341':'  ·  请核对'),i.port));
      show(d.length?'请选择 CONTROL':'没有找到 CONTROL',d.length?'核对插拔前后的串口变化，选好端口后点“开箱自检”。':'保持左口连接，换一根能传数据的线，检查 CH341 驱动后再刷新。请勿因此重刷。');
    }else if(a==='check'){
      const i=d.info, t=d.state, ok=d.passed&&!d.review;
      if(ok)verified=port.value;
      show(!d.passed?'检查未通过':d.review?'已读取，请复核':'CONTROL 自检通过',
        !d.passed?'时钟或状态异常。导出结果并联系售后。':d.review?'检查版本和异常计数，先导出结果。请勿直接重刷。':'三次 PING 均正确。要检查右口，请继续第 03 步。',
        [i.pcb+'  /  v'+i.firmware+'  /  UID ****'+d.uid_tail,
         '时钟    '+i.sysclk_hz/1e6+' / '+i.usbclk_hz/1e6+' MHz',
         'TARGET  '+((t.flags&1)?'检测到 VBUS，尚未验证枚举':'未检测到 VBUS，单线时正常'),
         '接收错误 '+t.rx_errors+'    事件溢出 '+t.event_overflows].join('\n'));
    }else if(a==='blink'){
      show('已发送三次闪灯指令','观察右下角 ACT 窗口。指令完成不代表已验证发光。');
    }else if(a==='recover'){
      show(d.ready?'链路已恢复':'状态需要复核',d.ready?'请重新做一次开箱自检。':'请导出结果并联系售后。');
    }else{
      show(d.configuration_seen?'主机已选择配置 1':'未观察到配置完成',
      (d.stopped?'演示已停止。':'演示已结束。')+(d.configuration_seen?'若系统也显示设备，则本次枚举通过。':'请检查右侧数据线与主机状态。部分系统无匹配驱动，不需要为演示安装驱动。'),d.events.join(' → '));
    }
    if(a!=='ports')latest={action:a,time:new Date().toISOString(),data:d};
  }catch(e){
    verified=''; show('操作未完成','先关其他串口工具，检查左口和端口号。没有正在烧录时，可松开 BOOT 后点按 RESET，再试恢复链路。',String(e.message));
  }finally{
    clearInterval(timer);busy='';render();
  }
}
for(const id of ['check','blink','demo','recover'])el(id).onclick=()=>act(id);
el('refresh').onclick=()=>act('ports');
port.onchange=()=>{verified='';latest=null;el('allow').checked=false;show('已选择串口',port.value||'请先选择串口');render()};
el('allow').onchange=render;
el('stop').onclick=()=>api('stop').catch(()=>show('停止请求未送达','等待本次演示自动结束。'));
el('save').onclick=()=>{
 if(!latest)return;
 const a=document.createElement('a');a.download='FD21C-'+latest.action+'-'+Date.now()+'.json';
 a.href=URL.createObjectURL(new Blob([JSON.stringify(latest,null,2)],{type:'application/json'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
};
document.querySelector('.link').onclick=e=>{if(busy)e.preventDefault()};
if(location.protocol==='file:'){show('请从启动脚本进入','Windows 双击 start-windows.cmd，macOS 用 bash start-mac.command。');render()}
else act('ports');
