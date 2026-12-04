/* Linux/mock only: these tests do not claim Windows/Photoshop execution. */
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const {EngineConnection, waitForEngine} = require('../Retouch_Studio/local_engine/engine_connection.js');
const dir = 'Retouch_Studio/local_engine/';
const main = fs.readFileSync(dir+'main.js', 'utf8');
const read = name => fs.readFileSync(dir+name, 'utf8');

async function scenario(mode) {
  let time=0, active=0, maxActive=0;
  const ticks=[];
  const c=new EngineConnection(()=>time);
  c.observe(null,false);
  await c.launch(async()=> '');
  const result = await waitForEngine({connection:c,now:()=>time,
    sleep:async ms=>{assert(ms>0 && ms<=750);time+=ms;},
    probe:async ms=>{
      assert(ms>0 && ms<=750);ticks.push(time);active++;maxActive=Math.max(active,maxActive);
      if(mode==='slow') time+=ms;
      else time+=50;
      if(mode==='ready' && time>=97500) c.observe({ready:true},true);
      else if(mode==='error') c.observe({ready:false,startupError:'missing numpy'},true);
      else if(mode==='mismatch') c.observe({ready:true},false);
      else if(mode==='initializing') c.observe({ready:false},true);
      else c.observe(null,false);
      active--;
    }});
  assert.strictEqual(maxActive,1,'Never overlap launch health requests');
  assert(time<=150000,'Absolute 150-second deadline');
  if(mode==='ready') {
    assert(result);assert.strictEqual(c.view().state,'ready');assert(time>45000,'Old 45s cutoff is gone');
  } else {
    assert(!result);
    if(mode==='offline'||mode==='slow') {
      assert.strictEqual(time,150000);assert(c.view().canStart);assert(c.view().error.includes('150'));
    }
    if(mode==='initializing') {assert.strictEqual(time,150000);assert.strictEqual(c.view().state,'stalled');assert(!c.view().showStart);}
    if(mode==='error'||mode==='mismatch') assert(ticks.length===1,'Stop early on explicit startup/version errors');
  }
  if(!['error','mismatch'].includes(mode)) for(let i=1;i<ticks.length;i++) assert.strictEqual(ticks[i]-ticks[i-1],750);
}
(async()=>{
  for(const mode of ['offline','slow','ready','initializing','error','mismatch']) await scenario(mode);
  // A terminated engine never becomes a phantom initialization after one ready reply.
  let time=0;const c=new EngineConnection(()=>time);c.observe(null,false);await c.launch(async()=> '');
  c.observe({ready:true},true);c.observe(null,false);assert(c.view().canStart);assert(!c.view().launching);
  // Initialization without an explicit launch still has a bounded 60s stalled label.
  c.observe({ready:false},true);time=60000;assert.strictEqual(c.view().state,'stalled');

  // Real tryEngineUrl refuses a different HTTP service with ok:true on the same port.
  for(const [data,ok] of [
    [{ok:true,ready:true,service:'another-app'},false],
    [{ok:true,ready:true},false],
    [{ok:true,ready:true,service:'retouch-studio-local-engine',engine_build:'2.0.20'},true],
    [{ok:false,service:'retouch-studio-local-engine'},false]
  ]) {
    const ctx={AbortController:undefined,setTimeout,clearTimeout,
      fetch:async()=>({ok:true,status:200,text:async()=>JSON.stringify(data)})};
    vm.createContext(ctx);
    vm.runInContext(main.slice(main.indexOf('function withTimeout('),main.indexOf('function smartWaitImage(')),ctx);
    vm.runInContext(main.slice(main.indexOf('async function tryEngineUrl('),main.indexOf('function updateEngineUi()')),ctx);
    assert.strictEqual((await ctx.tryEngineUrl('engine',50)).ok,ok);
  }
  const manifest=JSON.parse(read('manifest.json'));
  assert.strictEqual(manifest.manifestVersion,5);
  for(const url of ['http://localhost:8765','http://127.0.0.1:8765']) assert(manifest.requiredPermissions.network.domains.includes(url));
  const register=read('register_engine.ps1');
  assert(register.includes('CurrentUser.CreateSubKey'));
  assert(register.includes('Software\\Classes\\retouchstudio\\shell\\open\\command'));
  assert(!register.includes('%1'));assert(!register.includes('WScript.Arguments'));
  assert(register.includes('-Encoding Unicode'));
  assert(register.includes("$here.Contains('%')"));
  assert(register.includes("$run.DeleteValue('RetouchStudioEngine', $false)"));
  assert(!register.includes("$run.SetValue"),'No new login autostart');
  assert(!/HKEY_LOCAL_MACHINE|RunAs|schtasks|Register-ScheduledTask/i.test(register));
  // Decode actual VBS Run literal as generated, exercising spaces, &, ! and Ukrainian.
  const folder='D:\\Плагіни & фото! (Pro)\\local_engine';
  const line=register.split('\n').find(line=>line.startsWith('shell.Run '))
    .replace('$cmd','C:\\Windows\\System32\\cmd.exe').replace('$vbsBat',folder+'\\START_LOCAL_ENGINE.bat');
  const literal=line.slice('shell.Run '.length).match(/^"((?:[^"]|"")*)", 0, False$/);
  assert(literal,'Valid VBS literal with hidden, nonblocking Run');
  assert.strictEqual(literal[1].replace(/""/g,'"'),
    '"C:\\Windows\\System32\\cmd.exe" /d /v:off /c ""'+folder+'\\START_LOCAL_ENGINE.bat" --quiet"');
  const bat=read('START_LOCAL_ENGINE.bat');
  assert(bat.includes('DisableDelayedExpansion'));assert(bat.includes('if /i "%~1"=="--quiet" goto quiet'));
  const quiet=bat.split(':quiet\n')[1];
  assert(quiet.includes('engine_launcher.log" 2>&1'));assert(!/\bpause\b/i.test(quiet.split('\n').filter(l=>!l.startsWith('rem')).join('\n')));
  const start=read('engine_start.ps1');
  assert(start.includes('System.Threading.Mutex'));assert(start.includes('$mutex.WaitOne(0)'));
  assert(start.indexOf('$mutex.WaitOne(0)')<start.indexOf('-Action Prepare'));
  assert(start.includes('$mutex.ReleaseMutex()'));assert(start.includes('$child.WaitForExit(250)'));
  assert(start.includes('$attempt -le 3'),'Bound unattended crash retries');
  assert(!/RunAs|schtasks|Register-ScheduledTask/i.test(start+bat));
  const stop=read('engine_control.ps1');
  assert(stop.includes("$health.service -ne 'retouch-studio-local-engine'"));
  assert(stop.includes('Listener is not a verified Python server.py'));
  assert(stop.includes('No process was stopped'));
  for(const name of ['START_LOCAL_ENGINE.bat','REGISTER_START_BUTTON.bat','STOP_LOCAL_ENGINE.bat']) {
    const root=fs.readFileSync('Retouch_Studio/'+name,'utf8');
    assert(root.includes('call "%~dp0local_engine\\'+name+'"'),'Root wrapper delegates to safe current script');
  }
  console.log('2.0.20: 750ms/150s real poll loop, service identity, fixed UTF-16 VBS/cmd quoting, quiet logging, watchdog dedup/stop safety source contracts OK');
})().catch(error=>{console.error(error);process.exitCode=1;});
