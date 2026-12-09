"""Version-specific guarded edits; no upstream bundles are stored here."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
VERSION = '26.1111.21308'
LEGACY_VERSION = '26.1021.22027'
PROFILES = {
    LEGACY_VERSION: {
        'context_glob': 'thread-context-inputs-*.js',
        'context_anchors': ('W as d', '$ as s'),
        'watchdog': 'K2', 'message': 'u', 'vscode': 'Be',
        'read_content': 'await this.getWebviewContent(e)',
        'command_anchor': 'e.push(Ot.commands.registerCommand("chatgpt.openSidebar",ru)),',
        'command_code': 'e.push(Ot.commands.registerCommand("chatgpt.localReloadUI",async()=>{await ru();await $e.localReloadUI()})),',
    },
    VERSION: {
        'context_glob': 'app-initial-4f253310bfcc.js',
        'context_anchors': ('Ay as byn', 'Py as gyn',
                            'Ay=Sa(Q,()=>({queryKey:fy({hostId:vg})'),
        'watchdog': 'E2', 'message': 'l', 'vscode': 'ze',
        'read_content': 'await R2(this.extensionUri,e,this.webviewMetaTags(e))',
        'command_anchor': 'e.push(Et.commands.registerCommand("chatgpt.openSidebar",vi)),',
        'command_code': 'e.push(Et.commands.registerCommand("chatgpt.localReloadUI",async()=>{await vi();await Ct.localReloadUI()})),',
    },
}
HISTORY_MARKER = '/* codex-workspace-history-v1 */'
RECOVERY_MARKER = '/* codex-local-recovery-v1'
COMMAND = 'chatgpt.localReloadUI'


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError('Unsupported bundle: expected one anchor: ' + old[:90])
    return source.replace(old, new, 1)


def history(source, context_filename, version=VERSION, profile=None):
    if profile is not None and profile.get('inferred'):
        if HISTORY_MARKER in source:
            return source
        for old, new in profile['history_changes']:
            source = replace_once(source, old, new)
        if profile['probe'].get('chunked'):
            return (ROOT / 'history_filter.js').read_text() + source
        return (f'import{{{profile["root_export"]} as __codexHistoryRoots,'
                f'{profile["init_export"]} as __codexHistoryRootsInit}}'
                f'from"./{context_filename}";\n' + (ROOT / 'history_filter.js').read_text() + source)
    if version not in PROFILES:
        raise ValueError('Unsupported version: ' + version)
    if version == LEGACY_VERSION:
        return _history_legacy(source, context_filename)
    if HISTORY_MARKER in source:
        return source
    changes = [
        ('function Pt(e){let t=Je()',
         'function Pt(e){let __historyRoots=g(__codexHistoryRoots).data?.roots;let t=Je()'),
        ('let r=It(Ft({localConversations:e,pendingWorktrees:t,pendingThreadStarts:n,threadSortKey:Ae,isBackgroundSubagentsEnabled:a,clientThreadIdsByConversationId:i}),o.current)',
         'let r=It(__codexHistoryFilter(Ft({localConversations:e,pendingWorktrees:t,pendingThreadStarts:n,threadSortKey:Ae,isBackgroundSubagentsEnabled:a,clientThreadIdsByConversationId:i}),__historyRoots,true),o.current)'),
        ('},[i,a,e,t,n])}function Ft(',
         '},[i,a,e,t,n,__historyRoots])}function Ft('),
        ('Lt=t(s(),1),D(),Y=c(),it()',
         'Lt=t(s(),1),__codexHistoryRootsInit(),D(),Y=c(),it()'),
    ]
    for old, new in changes:
        source = replace_once(source, old, new)
    return ('import{byn as __codexHistoryRoots,gyn as __codexHistoryRootsInit}'
            f'from"./{context_filename}";\n' + (ROOT / 'history_filter.js').read_text() + source)


def _history_legacy(source, context_filename):
    if HISTORY_MARKER in source:
        return source
    changes = [
        ('function _n(e,t,n){let r=Ae()',
         'function _n(e,t,n){let __historyRoots=te(__codexHistoryRoots).data?.roots;let r=Ae()'),
        ('let a=yn(vn({tasks:e,localConversations:t,pendingWorktrees:r,pendingThreadStarts:i,envForFilter:n,threadSortKey:le,isBackgroundSubagentsEnabled:s,clientThreadIdsByConversationId:o}),c.current)',
         'let a=yn(__codexHistoryFilter(vn({tasks:e,localConversations:t,pendingWorktrees:r,pendingThreadStarts:i,envForFilter:n,threadSortKey:le,isBackgroundSubagentsEnabled:s,clientThreadIdsByConversationId:o}),__historyRoots,true),c.current)'),
        ('},[e,n,o,s,t,r,i])}function vn(',
         '},[e,n,o,s,t,r,i,__historyRoots])}function vn('),
        ('let D=r.filter(ne),O=_n(n.data,r,w)',
         'let D=__codexHistoryFilter(r,te(__codexHistoryRoots).data?.roots,false).filter(ne),O=_n(n.data,r,w)'),
        ('bn=t(h(),1),w(),xn=u(),L()',
         'bn=t(h(),1),__codexHistoryRootsInit(),w(),xn=u(),L()'),
    ]
    for old, new in changes:
        source = replace_once(source, old, new)
    return ('import{d as __codexHistoryRoots,s as __codexHistoryRootsInit}'
            f'from"./{context_filename}";\n' + (ROOT / 'history_filter.js').read_text() + source)


def recovery(source, version=VERSION, profile=None):
    if RECOVERY_MARKER in source:
        return source
    profile = profile or PROFILES[version]
    watchdog, message, vscode = (profile[key] for key in ('watchdog', 'message', 'vscode'))
    webview = profile.get('webview', 'e')
    view = profile.get('view')
    initializer = profile.get('initializer', f'async initializeWebview({webview},r,n,o){{')
    coordination = f'{view},s' if view else f'{webview},n,s'
    role = 'o?"sidebar":"panel"' if view else 'r'
    start_anchor = f'let s=new {watchdog}({message}=>{{this.logger.error("Webview renderer did not become ready"'
    if source.count(start_anchor) != 1:
        raise ValueError('Unsupported watchdog initializer')
    start = source.index(start_anchor)
    end = source.index(f'this.registerClientCoordinationForWebview({coordination})', start)
    replacement = '''let __localRecovery;
let s=new __WATCHDOG__(u=>{void __localRecovery.timeout(u)});
__localRecovery=__codexCreateRecovery({
  log:(event,fields)=>this.logger.warning("Local webview recovery",{safe:{event,role:__ROLE__,extensionVersion:this.extensionVersion,...fields},sensitive:{}}),
  cancelTimer:()=>{if(s.timeout!=null)clearTimeout(s.timeout);s.timeout=void 0},
  failed:()=>{__WEBVIEW__.html=__codexRecoveryFallback(__WEBVIEW__.asWebviewUri(__VSCODE__.Uri.joinPath(i,"assets","codex-local-bootstrap.js")).toString(),__WEBVIEW__.cspSource)},
  render:async(generation,isCurrent)=>{
    const content=__READ_CONTENT__;
    if(!isCurrent())return;
    this.disposeClientCoordinationForWebview(__WEBVIEW__);
    this.registerClientCoordinationForWebview(__COORDINATION__);
    const sidebar=Array.from(this.sidebarViews).find(view=>view.webview===__WEBVIEW__);
    if(sidebar){this.readySidebarViews.delete(sidebar);if(this.sidebarView===sidebar)this.sidebarWebviewReady=false;}
    const panel=this.findPanelByWebview(__WEBVIEW__),panelState=this.editorPanels.get(panel);
    if(panelState)panelState.ready=false;
    s.disposed=false;s.receivedWebviewMessage=false;
    __WEBVIEW__.html=content+"<!-- codex-local-reload:"+generation+":"+Date.now()+" -->";
    s.start();
  }
});
__codexLocalRecoveryByWebview.set(__WEBVIEW__,__localRecovery);
'''
    replacement = (replacement.replace('__WEBVIEW__', webview)
                   .replace('__WATCHDOG__', watchdog)
                   .replace('__VSCODE__', vscode)
                   .replace('__COORDINATION__', coordination)
                   .replace('__ROLE__', role)
                   .replace('__READ_CONTENT__', profile['read_content']))
    source = source[:start] + replacement + source[end:]
    diagnostics = '''
if(u.type==="codex-local-diagnostic"){
 const diagnostic=__codexLocalDiagnostic(u);
 if(diagnostic)this.logger.info("Local webview bootstrap",{safe:{role:__ROLE__,...diagnostic},sensitive:{}});
 return;
}
if(u.type==="codex-local-recovery-action"){
 if(u.action==="retry")void __localRecovery.reload();
 else if(u.action==="window")void __VSCODE__.commands.executeCommand("workbench.action.reloadWindow");
 return;
}
if(s.markMessageReceived(),u.type==="chunked-message-ack")'''
    # The injected callback shares the existing callback's parameter name.
    diagnostics = (re.sub(r'\bu\b', message, diagnostics).replace('__VSCODE__', vscode)
                   .replace('__ROLE__', role))
    source = replace_once(source, f'if(s.markMessageReceived(),{message}.type==="chunked-message-ack")', diagnostics)
    sidebar_condition = 'o' if view else 'r==="sidebar"'
    ready = f'if({message}.type==="ready"){{'
    source = replace_once(source, f'{ready}if({sidebar_condition})',
                          f'{ready}s.handleStartupPhase("renderer_ready");__localRecovery.markReady();if({sidebar_condition})')
    source = replace_once(source, f's.dispose(),this.chunkedMessageSender.dispose({webview})',
                          f'__localRecovery.dispose(),__codexLocalRecoveryByWebview.delete({webview}),s.dispose(),this.chunkedMessageSender.dispose({webview})')
    panel_lookup = 'getFocusedChat' if view else 'getActivePanelFocusedView'
    reload_method = '''
async localReloadUI(){
 const panel=this.__PANEL_LOOKUP__()?.panel;
 const webview=this.focusedView?.kind==="panel"?this.getWebviewForPanel(panel):this.sidebarView?.webview??this.getWebviewForPanel(panel);
 if(webview)await __codexLocalRecoveryByWebview.get(webview)?.reload();
}
'''.replace('__PANEL_LOOKUP__', panel_lookup)
    source = replace_once(source, initializer, reload_method + initializer)
    source = replace_once(source, profile['command_anchor'],
                          profile['command_anchor'] + profile['command_code'])
    return source + '\n' + (ROOT / 'recovery_host.js').read_text()


def bootstrap_html(source):
    script = '<script src="./assets/codex-local-bootstrap.js"></script>'
    if script in source:
        return source
    return replace_once(source, '<!-- PROD_CSP_TAG_HERE -->', '<!-- PROD_CSP_TAG_HERE -->\n    ' + script)
