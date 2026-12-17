"""Recognize the known local-history architecture after a bundle rename.

This is deliberately structural: changing control flow or data shape requires a
new reviewed adapter. Identifier names, asset hashes and version numbers may vary.
"""
import json
from pathlib import Path
import re
import subprocess
import tempfile


IDENTIFIER = r'[A-Za-z_$][\w$]*'
HOOK = ('function @hook@(e){let t=@worktrees@(),n=@signal@(@pending@),'
        'r=(0,@react@.useMemo)(()=>e.map(e=>e.conversationId),[e]),'
        'i=@family@(@ids@,r),a=@feature@(),@ref@=(0,@react@.useRef)(new Map);'
        'return(0,@react@.useMemo)(()=>{let r=@reuse@(@merge@({'
        'localConversations:e,pendingWorktrees:t,pendingThreadStarts:n,'
        'threadSortKey:@sort@,isBackgroundSubagentsEnabled:a,'
        'clientThreadIdsByConversationId:i}),@ref@.current);'
        'return @ref@.current=new Map(r.map(e=>[e.key,e])),r},[i,a,e,t,n])}')


REORDERED_HOOK = (HOOK.replace('i=@family@(@ids@,r),a=@feature@(),@ref@=', 'a=@family@(@ids@,r),o=@feature@(),@ref@=')
                  .replace('isBackgroundSubagentsEnabled:a,', 'isBackgroundSubagentsEnabled:o,')
                  .replace('clientThreadIdsByConversationId:i', 'clientThreadIdsByConversationId:a')
                  .replace('[i,a,e,t,n]', '[a,o,e,t,n]'))


def template_pattern(template):
    seen = set()
    parts = []
    for index, part in enumerate(re.split(r'@([a-z]+)@', template)):
        if index % 2 == 0:
            parts.append(re.escape(part))
        elif part in seen:
            parts.append(f'(?P={part})')
        else:
            seen.add(part)
            parts.append(f'(?P<{part}>{IDENTIFIER})')
    return ''.join(parts)


def one(pattern, source, description):
    matches = list(re.finditer(pattern, source))
    if len(matches) != 1:
        raise ValueError(f'Compatibility check: expected one {description}, found {len(matches)}')
    return matches[0]


def one_template(shapes, source, description):
    matches = [match for shape in shapes for match in re.finditer(template_pattern(shape), source)]
    if len(matches) != 1:
        raise ValueError(f'Compatibility check: expected one {description}, found {len(matches)}')
    return matches[0]


def export_name(source, internal):
    exports = source[source.rfind('export{'):]
    return one(r'(?<![\w$])' + re.escape(internal) + r' as (' + IDENTIFIER + r')(?=[,}])',
               exports, 'export for ' + internal).group(1)


def infer_flat_history(assets):
    headers = [path for path in assets.glob('header-*.js')
               if 'header.recentTasks.seeAll' in path.read_text(encoding='utf-8')]
    if len(headers) != 1:
        raise ValueError('Compatibility check: history module is ambiguous')
    header = headers[0].read_text(encoding='utf-8')
    hook = one_template((HOOK, REORDERED_HOOK), header, 'local history hook')
    symbols = hook.groupdict()
    merge_start = header.index('function ' + symbols['merge'] + '(')
    reuse_start = header.index('function ' + symbols['reuse'] + '(', merge_start)
    merge = header[merge_start:reuse_start]
    symbols.update({
        'predicate': one(r'e\.filter\(e=>(' + IDENTIFIER + r')\(\{conversation:e,isBackgroundSubagentsEnabled:i\}\)\)', merge, 'conversation predicate').group(1),
        'key': one(r'key:(' + IDENTIFIER + r')\(a\.get\(e\.conversationId\)', merge, 'conversation key').group(1),
        'logger': one(r'(' + IDENTIFIER + r')\.error\(`local conversation has invalid createdAt or updatedAt`\)', merge, 'history logger').group(1),
        'uniq': one(r'return\(0,(' + IDENTIFIER + r')\.default\)\(\[\.\.\.c,\.\.\.o,\.\.\.s\],`key`\)', merge, 'local item collection').group(1),
    })
    # The result must be a local-only list with unchanged identity and cwd data.
    for anchor in ['conversation:e', 'pendingWorktree:e', 'pendingThreadStart:e',
                   'clientThreadId', 'conversationId', '.sort((e,t)=>t.at-e.at)']:
        if anchor not in merge:
            raise ValueError('Compatibility check: unexpected history data shape')

    context_candidates = []
    for path in list(assets.glob('app-initial-*.js')) + list(assets.glob('thread-context-inputs-*.js')):
        source = path.read_text(encoding='utf-8')
        if '`workspace-root-options`' in source and '?.workspaceRoots' in source:
            context_candidates.append((path, source))
    if len(context_candidates) != 1:
        raise ValueError('Compatibility check: workspace-root module is ambiguous')
    context_path, context = context_candidates[0]
    key_function = one(r'function (' + IDENTIFIER + r')\(e\)\{return e==null\?\[`vscode`,`workspace-root-options`\]',
                       context, 'workspace query key').group(1)
    query = one(r'(?<![\w$])(?P<root>' + IDENTIFIER + r')=' + IDENTIFIER + r'\(' + IDENTIFIER
                + r',\(\)=>\(\{queryKey:' + re.escape(key_function)
                + r'\(\{hostId:(?P<host>' + IDENTIFIER + r')\}\),queryFn:\(\{signal:e\}\)=>'
                + IDENTIFIER + r'\(\{hostId:(?P=host)\},e\),placeholderData:' + IDENTIFIER
                + r',staleTime:' + IDENTIFIER + r'\.INFINITE\}\)\)', context, 'fixed-host workspace query')
    initializers = list(re.finditer(r'function (?P<init>' + IDENTIFIER
                                   + r')\(\)\{return\((?P=init)=' + IDENTIFIER + r'\(\(\(\)=>\{', context[:query.start()]))
    if not initializers:
        raise ValueError('Compatibility check: workspace initializer was not found')
    root_export = export_name(context, query['root'])
    init_export = export_name(context, initializers[-1]['init'])
    if './' + context_path.name not in header:
        raise ValueError('Compatibility check: unexpected workspace dependency graph')

    original_hook = hook.group(0)
    patched_hook = original_hook.replace(
        'let t=', f"let __historyRoots={symbols['signal']}(__codexHistoryRoots).data?.roots;let t=", 1)
    # Wrap the actual merge expression, preserving the upstream binding order.
    merge_call = one(re.escape(symbols['merge']) + r'\(\{[^{}]+\}\)', patched_hook, 'merge call')
    patched_hook = (patched_hook[:merge_call.start()] + '__codexHistoryFilter('
                    + merge_call[0] + ',__historyRoots,true)' + patched_hook[merge_call.end():])
    patched_hook = patched_hook[:-3] + ',__historyRoots])}'
    initializer = one(r'function ' + IDENTIFIER + r'\(\)\{return\(' + IDENTIFIER + '=' + IDENTIFIER
                      + r'\(\(\(\)=>\{' + re.escape(symbols['uniq']) + r'=', header, 'history initializer')
    init_anchor = initializer.group(0)

    return {
        'inferred': True, 'context_glob': context_path.name,
        'context_anchors': (query.group(0), query['root'] + ' as ' + root_export,
                            initializers[-1]['init'] + ' as ' + init_export),
        'history_changes': [(original_hook, patched_hook),
                            (init_anchor, init_anchor.replace('()=>{', '()=>{__codexHistoryRootsInit();', 1))],
        'root_export': root_export, 'init_export': init_export,
        'history_glob': headers[0].name,
        'probe': symbols,
    }


# Rspack inlines the merge and identity reuse in each copy of the history hook.
CHUNK_HOOK = (
    'function @hook@(e){let @trees@=(0,@signal@.Ul)(@worktrees@.H3),'
    '@starts@=(0,@signal@.Ul)(@pending@.j),'
    '@idslist@=(0,@react@.useMemo)(()=>e.map(e=>e.conversationId),[e]),'
    '@bindings@=(0,@signal@._U)(@ids@.iS,@idslist@),@ref@=(0,@react@.useRef)(new Map);'
    'return(0,@react@.useMemo)(()=>{var @merged@,@previous@;let @result@=(@merged@='
    'function({localConversations:e,pendingWorktrees:t,pendingThreadStarts:n,'
    'threadSortKey:@sortarg@,clientThreadIdsByConversationId:@bindingsarg@}){'
    'let @local@=e.filter(@predicate@).map(e=>{let t="updated_at"===@sortarg@?'
    'e.recencyAt??e.updatedAt:e.createdAt;Number.isFinite(t)||@logger@.v.error('
    '"local conversation has invalid createdAt or updatedAt");'
    'let n=Number.isFinite(t)?t:Number.isFinite(e.createdAt)?e.createdAt:0;'
    'return{kind:"local",key:(0,@key@.z3)(@bindingsarg@.get(e.conversationId)??e.conversationId),at:n,conversation:e}}),'
    '@worktreeitems@=t.flatMap(e=>null==e.clientThreadId?[]:[{kind:"local",'
    'key:(0,@key@.z3)(e.clientThreadId),at:e.createdAt,conversation:null,pendingWorktree:e}]),'
    '@startitems@=n.map(e=>({kind:"local",key:(0,@key@.z3)(e.clientThreadId),'
    'at:e.task.createdAt,conversation:null,pendingThreadStart:e}));'
    'return @uniq@()([...@startitems@,...@local@,...@worktreeitems@],"key").sort((e,t)=>t.at-e.at)}'
    '({localConversations:e,pendingWorktrees:@trees@??[],pendingThreadStarts:@starts@,'
    'threadSortKey:@sort@.s,clientThreadIdsByConversationId:@bindings@}),'
    '@previous@=@ref@.current,@merged@.map(e=>{let t=@previous@.get(e.key);'
    'return null==t||t.at!==e.at?e:"local"===e.kind?"local"===t.kind&&'
    't.conversation===e.conversation&&t.pendingThreadStart===e.pendingThreadStart&&'
    't.pendingWorktree===e.pendingWorktree?t:e:void 0}));'
    'return @ref@.current=new Map(@result@.map(e=>[e.key,e])),@result@},'
    '[@bindings@,e,@trees@,@starts@])}')

CHUNK_ROOT_QUERY = (
    '@root@=(0,@signals@.RD)(@scope@.u,()=>({queryKey:(0,@reader@.@key@)({hostId:@host@.@local@}),'
    'queryFn:({signal:e})=>(0,@reader@.@read@)({hostId:@host@.@local@},e),'
    'placeholderData:@placeholder@.rX,staleTime:@time@.D.INFINITE}))')

# Newer Rspack output uses direct calls and a shared field comparator.
DIRECT_CHUNK_HOOK = (
    CHUNK_HOOK.replace('(0,@signal@.Ul)(@worktrees@.H3)', '@signal@.y(@worktrees@.H)')
    .replace('(0,@signal@.Ul)', '@signal@.y')
    .replace('(0,@signal@._U)(@ids@.iS,', '@signal@._(@ids@.y,')
    .replace('(0,@key@.z3)', '@key@.z')
    .replace('t.conversation===e.conversation&&t.pendingThreadStart===e.pendingThreadStart&&'
             't.pendingWorktree===e.pendingWorktree',
             '@compare@.m(t,e,["conversation","pendingThreadStart","pendingWorktree"])'))

DIRECT_ROOT_QUERY = (
    '@root@=@signals@.B(@scope@.u,()=>({queryKey:@reader@.@key@({hostId:@host@.@local@}),'
    'queryFn:({signal:e})=>@reader@.@read@({hostId:@host@.@local@},e),'
    'placeholderData:@placeholder@.r,staleTime:@time@.D.INFINITE}))')

CHUNK_ROOT_QUERIES = (
    CHUNK_ROOT_QUERY,
    DIRECT_ROOT_QUERY,
    DIRECT_ROOT_QUERY.replace('staleTime:', 'refetchOnMount:!0,staleTime:'),
)


CHUNK_FACTORY = re.compile(r'(?:__webpack_modules__=\{|\},)(' + IDENTIFIER
                           + r')\(e,t,(' + IDENTIFIER + r')\)\{')


def chunk_factory(source, offset):
    factories = list(CHUNK_FACTORY.finditer(source, 0, offset))
    if not factories:
        raise ValueError('Compatibility check: missing Rspack module factory')
    return factories[-1]


def infer_chunked_history(assets):
    candidates = {}
    contexts = []
    bootstraps = []
    for path in assets.rglob('*.js'):
        source = path.read_text(encoding='utf-8')
        if not source.startswith('export const __rspack_esm_ids='):
            continue
        if 'id:"header.recentTasks.seeAll"' in source:
            candidates[path] = source
        if '["vscode","workspace-root-options"]' in source and '?.workspaceRoots' in source:
            contexts.append((path, source))
        if 'let{initializeApp:e}=await Promise.all([' in source:
            bootstraps.append(source)
    if len(contexts) != 1 or len(candidates) != 2:
        raise ValueError('Compatibility check: unexpected Rspack history or workspace modules')
    context_path, context = contexts[0]
    query = one_template(CHUNK_ROOT_QUERIES, context, 'fixed-host workspace query')
    factory = chunk_factory(context, query.start())
    exports = context[factory.end():query.start()]
    export = one(r'(?P<export>' + IDENTIFIER + r'):\(\)=>'
                 + re.escape(query['root']) + r'(?=[,}])', exports, 'workspace query export')
    host = one(r'(?<![\w$])' + re.escape(query['host']) + '=' + re.escape(factory[2])
               + r'\("(?P<module>' + IDENTIFIER + r')"\)', exports, 'workspace host import')
    local_factory = one(r'(?<![\w$])' + re.escape(host['module']) + r'\(e,t,n\)\{',
                        context, 'workspace host module')
    next_factory = CHUNK_FACTORY.search(context, local_factory.end())
    if not next_factory or query['local'] + ':()=>"local"' not in context[local_factory.end():next_factory.start()]:
        raise ValueError('Compatibility check: workspace query must use the local host')
    reader = one(r'(?<![\w$])' + re.escape(query['reader']) + '=' + re.escape(factory[2])
                 + r'\("(?P<module>' + IDENTIFIER + r')"\)', exports, 'workspace reader import')
    reader_factory = one(r'(?<![\w$])' + re.escape(reader['module']) + r'\(e,t,n\)\{',
                         context, 'workspace reader module')
    reader_end = CHUNK_FACTORY.search(context, reader_factory.end())
    reader_source = context[reader_factory.end():reader_end.start()] if reader_end else ''
    if (query['key'] + ':function(e){return null==e?["vscode","workspace-root-options"]' not in reader_source
            or query['read'] + ':async function(e,t){t?.throwIfAborted();' not in reader_source
            or '?.workspaceRoots' not in reader_source):
        raise ValueError('Compatibility check: unexpected workspace query reader')
    chunk = one(r'^export const __rspack_esm_ids=\[(\d+)\];', context, 'workspace chunk ID')[1]
    startup = one(r'let\{initializeApp:e\}=await Promise\.all\(\[([^\[\]]+)\]\)',
                  '\n'.join(bootstraps), 'Rspack app startup dependencies')[1]
    if not re.search(r'\.e\(' + chunk + r'\)(?=,|$)', startup):
        raise ValueError('Compatibility check: workspace module is absent from app startup')

    histories = {}
    for path, source in candidates.items():
        hook = one_template((CHUNK_HOOK, DIRECT_CHUNK_HOOK), source, 'local history hook')
        module = chunk_factory(source, hook.start())
        if 'compare' in hook.groupdict():
            comparator = one(r'(?<![\w$])' + re.escape(hook['compare'] + '=' + module[2])
                             + r'\("(' + IDENTIFIER + r')"\)', source[module.end():hook.start()],
                             'history comparator import')[1]
            one(r'(?<![\w$])' + re.escape(comparator + '(e,t,n){n.d(t,{},{V:function(e,t,n){return n.every(n=>e?.[n]===t?.[n])},'
                          'm:function(e,t,n){return n.every(n=>e[n]===t[n])}})}'),
                context, 'history field comparator')
        boundary = CHUNK_FACTORY.search(source, hook.end())
        consumers = source[hook.end():boundary.start()] if boundary else source[hook.end():]
        one(r'(?:^|,)\{localConversations:(?P<items>' + IDENTIFIER + r'),onClose:'
            + IDENTIFIER + r',autoFocusSearch:' + IDENTIFIER + r'\}=e,'
            + r'[^;]+?=' + re.escape(hook['hook']) + r'\((?P=items)\),',
            consumers, 'history search consumer')
        original = hook[0]
        roots = f'{module[2]}("{factory[1]}").{export["export"]}'
        signal = hook['signal'] + '.y' if 'compare' in hook.groupdict() else f'(0,{hook["signal"]}.Ul)'
        patched = original.replace(
            '{let ', f'{{let __historyRoots={signal}(__codexReadHistoryRoots()).data?.roots;let ', 1)
        merge_end = f'clientThreadIdsByConversationId:{hook["bindings"]}}}),'
        patched = patched.replace(
            f'{hook["merged"]}=function(', f'{hook["merged"]}=__codexHistoryFilter(function(', 1)
        patched = patched.replace(merge_end, merge_end[:-1] + ',__historyRoots,true),', 1)
        patched = patched[:-3] + ',__historyRoots])}'
        histories[path.relative_to(assets).as_posix()] = {
            'inferred': True,
            'history_changes': [(original, f'function __codexReadHistoryRoots(){{return {roots}}}' + patched)],
            'probe': {**hook.groupdict(), 'chunked': True, 'loader': module[2],
                      'root_module': factory[1], 'root_export': export['export'],
                      'hook_length': len(patched)},
        }
    return {'inferred': True, 'chunked_histories': histories,
            'context_glob': context_path.relative_to(assets).as_posix(),
            'context_anchors': (query[0], export[0], host[0])}


def infer_profile(extension):
    assets = extension / 'webview/assets'
    if any(assets.glob('header-*.js')):
        profile = infer_flat_history(assets)
    else:
        profile = infer_chunked_history(assets)

    host_source = (extension / 'out/extension.js').read_text(encoding='utf-8')
    initializer_method = one(r'async initializeWebview\((?:(?P<webview>[et]),r,n,o|(?P<view>t))\)\{',
                             host_source, 'webview initializer')
    view = initializer_method['view']
    webview = 'r' if view else initializer_method['webview']
    init_start = initializer_method.start()
    init_end = host_source.index('onPanelReady(' + (view or webview) + '){', init_start)
    init = host_source[init_start:init_end]
    setup = (r'let\{webview:r,onDidDispose:n\}=t,o="onDidChangeVisibility"in t,i='
             if view else r'let i=')
    vscode = one(setup + r'(' + IDENTIFIER + r')\.Uri\.joinPath\(this.extensionUri,"webview"\)', init, 'webview setup').group(1)
    coordination = f'{view},s' if view else f'{webview},n,s'
    one(re.escape(f'this.registerClientCoordinationForWebview({coordination})'),
        init, 'client coordination registration')
    if view:
        one(r'registerClientCoordinationForWebview\(t,r\)\{let\{webview:n,onDidDispose:o\}=t;',
            host_source, 'view-based client coordination')
        one(r'getFocusedChat\(t\)\{if\(t&&this\.sidebarView\?\.webview===t\)return\{kind:"sidebar"\};'
            r'for\(let\[r,\{isChat:n\}\]of this\.editorPanels\)\{let o=this\.getWebviewForPanel\(r\);'
            r'if\(n&&o&&\(t\?o===t:r\.active\)\)return\{kind:"panel",panel:r\}\}\}',
            host_source, 'focused editor chat lookup')
    watchdog = one(r'let s=new (?P<class>' + IDENTIFIER + r')\((?P<message>' + IDENTIFIER
                   + r')=>\{this.logger.error\("Webview renderer did not become ready"', init, 'watchdog creation')
    message = one(webview + r'\.onDidReceiveMessage\((' + IDENTIFIER + r')=>\{if\(s.markMessageReceived\(\),', init, 'webview message handler').group(1)
    if watchdog['message'] != message:
        raise ValueError('Compatibility check: unexpected timeout callback shape')
    watchdog_shape = (
        '=class{constructor(@parameter@){this.onTimeout=@parameter@}'
        'timeout;disposed=!1;receivedWebviewMessage=!1;start(){if(this.disposed||this.timeout!=null)return;'
        'let @parameter@=Date.now();this.timeout=setTimeout(()=>{this.timeout=void 0,this.onTimeout({'
        'elapsedMs:Date.now()-@parameter@,receivedWebviewMessage:this.receivedWebviewMessage,timeoutMs:3e4})},3e4)}'
        'markMessageReceived(){this.receivedWebviewMessage=!0}handleStartupPhase(@parameter@){@parameter@==="renderer_ready"&&this.dispose()}'
        'dispose(){this.disposed=!0,this.timeout!=null&&(clearTimeout(this.timeout),this.timeout=void 0)}}')
    one(re.escape(watchdog['class']) + template_pattern(watchdog_shape),
        host_source, 'known watchdog behavior')
    reader = one(webview + r'\.html=(await (?:this\.getWebviewContent\(' + webview + r'\)|' + IDENTIFIER
                 + r'\(this.extensionUri,' + webview + r',this.webviewMetaTags\(' + webview + r'\)\))),s.start\(\)',
                 init, 'HTML reader').group(1)
    command = one(r'(?P<list>[et])\.push\((?P<api>' + IDENTIFIER + r')\.commands.registerCommand\("chatgpt.openSidebar",'
                  r'(?P<open>' + IDENTIFIER + r')\)\),', host_source, 'sidebar command')
    provider = one(r'async\(\)=>\{await ' + re.escape(command['open']) + r'\(\),('
                   + IDENTIFIER + r')\.triggerNewChatViaWebview\(\)\}', host_source, 'provider instance').group(1)

    return {
        **profile,
        'watchdog': watchdog['class'], 'message': message, 'vscode': vscode,
        'read_content': reader, 'webview': webview,
        'initializer': initializer_method[0], 'view': view,
        'command_anchor': command.group(0),
        'command_code': (f'{command["list"]}.push({command["api"]}.commands.registerCommand("chatgpt.localReloadUI",'
                         f'async()=>{{await {command["open"]}();await {provider}.localReloadUI()}})),') ,
    }


def verify_plan(plan, profile, root):
    """Exercise the actual generated hooks/host method before touching the extension."""
    import os
    import shutil
    with tempfile.TemporaryDirectory(prefix='codex-compatible-') as temp:
        temp = Path(temp)
        histories = (profile['chunked_histories'] if 'chunked_histories' in profile
                     else {profile['history_glob']: profile})
        env = {**os.environ, 'CODEX_TEST_EXTENSION_PREVIEW': str(temp / 'extension.js')}
        node = shutil.which('node') or 'node'
        commands = []
        for index, (name, history) in enumerate(histories.items()):
            bundle = temp / f'history-{index}.mjs'
            probe = temp / f'probe-{index}.json'
            bundle.write_bytes(plan['webview/assets/' + name])
            probe.write_text(json.dumps(history['probe']))
            commands.append([node, str(root / 'verify_compatibility.cjs'), str(bundle), str(probe)])
        (temp / 'extension.js').write_bytes(plan['out/extension.js'])
        commands.append([node, str(root / 'tests/host_integration.cjs')])
        for command in commands:
            result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=30)
            if result.returncode:
                raise ValueError('Runtime compatibility check failed: ' + result.stderr[-1500:])
