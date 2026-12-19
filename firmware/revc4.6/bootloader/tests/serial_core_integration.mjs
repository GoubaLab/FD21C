import {test} from 'node:test';
import assert from 'node:assert/strict';
import {spawn, spawnSync} from 'node:child_process';
import {readFileSync, writeFileSync, mkdtempSync, rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {SerialUpdater} from '../../../../web/flash/serial.js';

const root=fileURLToPath(new URL('../../',import.meta.url));
const bridge=resolve(root,'build/control-boot-tests/bridge');
const appPath=resolve(root,'../../web/flash/firmware/fd21c-revc4.6-v0.8.0-factory-app.bin');
const installPath=resolve(root,'../../web/flash/firmware/fd21c-revc4.6-v0.8.0-factory-install.bin');
const app=new Uint8Array(readFileSync(appPath));

function portFor(initial, fragment) {
  const args=[appPath,...(initial?[initial]:[])];
  const child=spawn(bridge,args,{stdio:['pipe','pipe','pipe']});
  let errorText='';
  child.stderr.on('data',chunk=>{errorText+=chunk.toString();});
  const exited=new Promise((resolve,reject)=>{
    child.once('error',reject);
    child.once('exit',(code,signal)=>resolve({code,signal}));
  });
  let controller, cancelled=false;
  const readable=new ReadableStream({
    start(c){controller=c;},
    cancel(){cancelled=true;},
  });
  child.stdout.on('data',chunk=>{
    if(cancelled) return;
    if(fragment) for(let i=0;i<chunk.length;i+=3) controller.enqueue(new Uint8Array(chunk.subarray(i,i+3)));
    else controller.enqueue(new Uint8Array(chunk));
  });
  const writable=new WritableStream({
    write(chunk){
      return new Promise((resolve,reject)=>{
        const data=fragment?Buffer.concat([Buffer.from([0xde,0xad,0xbe,0xef]),Buffer.from(chunk)]):Buffer.from(chunk);
        child.stdin.write(data,error=>error?reject(error):resolve());
      });
    },
    abort(){child.stdin.end();},
    close(){child.stdin.end();},
  });
  return {
    readable,writable,signals:[],options:null,
    async open(options){this.options=options;},
    async setSignals(signals){this.signals.push(signals);},
    async close(){child.stdin.end();await exited;},
    async result(){const outcome=await exited;assert.equal(outcome.code,0,errorText);assert.equal(outcome.signal,null);return errorText.trim();},
    dispose(){child.kill();},
  };
}

for(const mode of ['blank','installed','fragmented']) {
  test(`production SerialUpdater + C parser/core: ${mode}`,async()=>{
    const port=portFor(mode==='blank'?null:installPath,mode==='fragmented');
    try {
      const updater=new SerialUpdater(port,{nonce:0x7f123456,sleep:async()=>{},timeoutMs:3000});
      const info=await updater.connect();
      assert.equal(info.appValid,mode!=='blank');
      const result=await updater.flash(app);
      assert.deepEqual(result,{verified:true,runAcknowledged:true});
      assert.equal(port.options.baudRate,115200);
      assert.equal(port.signals[0].dataTerminalReady,true);
      assert.equal(port.signals[1].dataTerminalReady,false);
      console.log(await port.result());
    } finally {port.dispose();}
  });
}

test('packaged metadata is accepted by C; torn marker and corrupt app are rejected',()=>{
  const temp=mkdtempSync(join(tmpdir(),'fd-control-bridge-'));
  try {
    const inspect=path=>{
      const result=spawnSync(bridge,['--inspect-install',path],{encoding:'utf8'});
      assert.equal(result.status,0,result.stderr);return result.stdout.trim();
    };
    assert.equal(inspect(installPath),'valid');
    const torn=readFileSync(installPath);torn[0x1f01f]=0xff;
    writeFileSync(join(temp,'torn.bin'),torn);assert.equal(inspect(join(temp,'torn.bin')),'invalid');
    const corrupt=readFileSync(installPath);corrupt[0x4010]^=1;
    writeFileSync(join(temp,'corrupt.bin'),corrupt);assert.equal(inspect(join(temp,'corrupt.bin')),'invalid');
  } finally {rmSync(temp,{recursive:true,force:true});}
});
