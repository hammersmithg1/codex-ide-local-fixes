const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const preview=process.env.CODEX_TEST_EXTENSION_PREVIEW;
if(!preview){console.log('Set CODEX_TEST_EXTENSION_PREVIEW for actual bundle integration checks.');process.exit(0)}
const source=fs.readFileSync(preview,'utf8');
const method=/async initializeWebview\((?:([et]),r,n,o|(t))\)\{/.exec(source);
assert.ok(method,'known webview initializer');
const viewBased=Boolean(method[2]);
const start=method.index;
const reloadStart=source.lastIndexOf('async localReloadUI(){',start);
assert.ok(reloadStart>=0,'manual reload method');
const end=source.indexOf('onPanelReady('+(method[2]||method[1])+'){',start);
assert.ok(end>start,'known webview initializer boundaries');
const initializer=source.slice(start,end);
const watchdogName=initializer.match(/let s=new ([\w$]+)\(/)?.[1];
assert.ok(watchdogName,'known watchdog creation');
const watchdogStart=source.indexOf(watchdogName+'=class{');
const watchdogEnd=source.indexOf('};',watchdogStart)+1;
assert.ok(watchdogStart>=0 && watchdogEnd>watchdogStart,'known watchdog class boundaries');
const vscodeName=initializer.match(/(?:let |,)i=([\w$]+)\.Uri\.joinPath/)?.[1];
const schemaName=initializer.match(/let [\w$]+=([\w$]+)\.safeParse/)?.[1];
const snapshotName=initializer.match(/\.\.\.([\w$]+)\("local","stdio"/)?.[1];
const htmlReader=initializer.match(/[ert]\.html=await ([\w$]+)\(this\.extensionUri,[ert],this\.webviewMetaTags\([ert]\)\)/)?.[1];
const helpers=fs.readFileSync(require('node:path').join(__dirname,'..','recovery_host.js'),'utf8');
const timers=new Map(),events=[];
let timerId=0;
const context={
  setTimeout:fn=>{const id=++timerId;timers.set(id,fn);return id},clearTimeout:id=>timers.delete(id),
  Date,Be:{Uri:{joinPath:(...args)=>args.join('/')},commands:{executeCommand:(...args)=>events.push(args)}},
  g4t:{safeParse:()=>({success:false})},Bx:()=>({type:'snapshot'}),
};
context[vscodeName]=context.Be;
context[schemaName]=context.g4t;
context[snapshotName]=context.Bx;
if(htmlReader)context[htmlReader]=async()=>'<head></head><body>healthy-ui</body>';
vm.createContext(context);
vm.runInContext(helpers+';var '+source.slice(watchdogStart,watchdogEnd)+';class Provider{'+source.slice(reloadStart,end)+'};globalThis.Provider=Provider;',context);
async function exercise(role){
  const logs=[],disposers=[];
  const provider=new context.Provider();
  let html='',listener,sessions=0,sessionDisposals=0;
  const webview={
    asWebviewUri:value=>({toString:()=>String(value)}),cspSource:'https://local',
    onDidReceiveMessage:fn=>{listener=fn;return{dispose(){}}},
    get html(){return html},set html(value){html=value},
  };
  const view={webview,onDidDispose:fn=>{disposers.push(fn);return{dispose(){}}}};
  if(role==='sidebar')view.onDidChangeVisibility=()=>{};
  const panelState={ready:true};
  Object.assign(provider,{
    extensionUri:'extension',extensionVersion:'test',subscriptions:[],logger:{warning:(...args)=>logs.push(args),info:(...args)=>logs.push(args)},
    registerClientCoordinationForWebview:(target,dispose,watchdog)=>{
      assert.equal(target,viewBased?view:webview);
      if(viewBased)assert.equal(typeof dispose.start,'function');
      else {
        assert.equal(dispose,view.onDidDispose);
        assert.equal(typeof watchdog.start,'function');
      }
      sessions++;
    },
    disposeClientCoordinationForWebview:target=>{assert.equal(target,webview);sessionDisposals++},
    workerBusMessageHandler:{registerWebview(){}},chunkedMessageSender:{dispose(){}},
    getWebviewContent:async()=>'<head></head><body>healthy-ui</body>',
    webviewMetaTags:()=>'',
    sidebarViews:new Set(role==='sidebar'?[view]:[]),readySidebarViews:new Set(),
    sidebarView:role==='sidebar'?view:undefined,
    editorPanels:new Map(role==='panel'?[[view,panelState]]:[]),
    focusedView:{kind:role},
    getFocusedChat:()=>role==='panel'?{kind:'panel',panel:view}:undefined,
    getActivePanelFocusedView:()=>undefined,
    getWebviewForPanel:panel=>panel?.webview,
    findPanelByWebview:()=>role==='panel'?view:undefined,
    onPanelReady:target=>{assert.equal(target,view);panelState.ready=true},
    pendingContextFiles:[],pendingNavigationRoutes:[],pendingSidebarMessages:[],
    getChatFontSettings:()=>({}),sendChatFontSettings(){},postMessageToWebview(){},
    sendCustomPrompts(){},sendPersistedAtomState(){},handleMessage(){},
    codexMcpConnection:{getAppServerVersion:()=>null,getRequestUserInputAutoResolutionSnapshot:()=>[]},
  });
  async function flush(){for(let i=0;i<8;i++)await Promise.resolve()}
  async function timeout(){const [id,fn]=timers.entries().next().value;timers.delete(id);fn();await flush()}
  if(viewBased)await provider.initializeWebview(view);
  else await provider.initializeWebview(webview,role,view.onDidDispose);
  assert.equal(sessions,1);
  assert.equal(timers.size,1);
  listener({type:'codex-local-diagnostic',stage:'bootstrap',elapsedMs:1,
    content:'private chat',token:'secret',url:'https://private.example',stack:'private stack'});
  const bootstrap=logs.find(([title])=>title==='Local webview bootstrap');
  assert.equal(bootstrap?.[1].safe.role,role);
  assert.doesNotMatch(JSON.stringify(bootstrap),/private|secret/);
  await timeout();
  assert.equal(sessions,2);
  assert.equal(sessionDisposals,1);
  assert.ok(html.includes('codex-local-reload:1:'));
  assert.equal(timers.size,1);
  if(role==='panel')assert.equal(panelState.ready,false);
  await timeout();
  assert.ok(html.includes('data-codex-recovery="retry"'));
  listener({type:'codex-local-recovery-action',action:'retry'});
  await flush();
  assert.ok(html.includes('healthy-ui'));
  listener({type:'ready'});
  assert.equal(timers.size,0);
  assert.equal(role==='sidebar'?provider.sidebarWebviewReady:panelState.ready,true);
  assert.ok(logs.some(([title,entry])=>title==='Local webview recovery'&&entry.safe.event==='ready'&&entry.safe.role===role));
  await provider.localReloadUI();
  assert.equal(sessions,4);
  assert.equal(timers.size,1);
  for(const dispose of disposers.splice(0))dispose();
  assert.equal(timers.size,0);
  console.log(`Actual patched ${role} initializer passed timeout, reload, fallback, manual retry, ready and disposal.`);
}
async function main(){
  await exercise('sidebar');
  if(viewBased)await exercise('panel');
}
main().catch(error=>{console.error(error);process.exitCode=1});
