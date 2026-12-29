'use strict';
// The start file of the extension: VS Code starts extensions in JavaScript only.  It finds the installed `yumiscript`, starts `yumiscript lsp` and passes questions and answers between the editor and
// that server; `yumiscript debug --dap` is the debugger.  Everything YumiScript knows is in those two programs, which are written in YumiScript (editors/lsp, editors/dap).
const vscode = require('vscode');
const { spawn } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path');

const russian = () => { const l = vscode.workspace.getConfiguration('yumiscript').get('language'); return l === 'ru' || (l !== 'en' && vscode.env.language.startsWith('ru')); };
const say = (en, ru) => russian() ? ru : en;
const range = r => new vscode.Range(r.start.line, r.start.character, r.end.line, r.end.character);
const isYumiScript = d => d.languageId === 'yumiscript';
let server = null, logs, diagnostics;

function find() {
  const given = vscode.workspace.getConfiguration('yumiscript').get('path');
  if (given) return fs.existsSync(given) ? given : null;
  const name = process.platform === 'win32' ? 'yumiscript.exe' : 'yumiscript', home = os.homedir(), places = (process.env.PATH || '').split(path.delimiter);
  places.push(path.join(home, 'yumiscript', 'bin'), path.join(home, '.local', 'bin'), '/usr/local/bin');
  // an unpacked archive yumiscript-0.8 in the home folder, in the downloads or beside the project (Windows puts a folder of the archive's name around it)
  for (const base of [home, path.join(home, 'Downloads'), path.join(home, 'Desktop'), ...(vscode.workspace.workspaceFolders || []).flatMap(f => [f.uri.fsPath, path.dirname(f.uri.fsPath)])])
    try { places.push(...fs.readdirSync(base).filter(n => /^yumiscript-\d/.test(n)).sort().reverse().flatMap(n => [path.join(base, n), path.join(base, n, n.replace(/-(linux|macos|windows)-.*/, ''))])); } catch { }
  return places.filter(Boolean).map(p => path.join(p, name)).find(f => { try { return fs.statSync(f).isFile(); } catch { return false; } }) || null;
}

async function missing() {
  const choose = say('Choose the file', 'Выбрать файл'), how = say('How to install', 'Как установить');
  const answer = await vscode.window.showWarningMessage(say('YumiScript is not found on this computer. Colours work; hints, completion and running need the program `yumiscript`.',
    'YumiScript не найден на этом компьютере. Цвета работают, а подсказкам, дополнению и запуску нужна программа `yumiscript`.'), choose, how);
  if (answer === how) vscode.commands.executeCommand('markdown.showPreview', vscode.Uri.file(path.join(__dirname, 'README.md')));
  if (answer !== choose) return;
  const picked = await vscode.window.showOpenDialog({ title: say('The program yumiscript', 'Программа yumiscript') });
  if (picked) await vscode.workspace.getConfiguration('yumiscript').update('path', picked[0].fsPath, vscode.ConfigurationTarget.Global);
}

const environment = () => ({ ...process.env, ...(russian() ? { YUMI_LANG: 'ru' } : vscode.workspace.getConfiguration('yumiscript').get('language') === 'en' ? { YUMI_LANG: 'en' } : {}) });

function start(yumiscript) {
  const proc = spawn(yumiscript, ['lsp'], { stdio: 'pipe', env: environment() }), waiting = new Map();
  let buffer = Buffer.alloc(0), last = 0, open = true;
  const close = why => {
    if (!open) return;
    open = false; logs.appendLine(String(why)); diagnostics.clear();
    for (const w of waiting.values()) w.reject(new Error(String(why)));
    waiting.clear();
  };
  const send = body => {
    if (!open) return;
    const data = Buffer.from(JSON.stringify({ jsonrpc: '2.0', ...body }));
    proc.stdin.write(`Content-Length: ${data.length}\r\n\r\n`); proc.stdin.write(data);
  };
  const request = (method, params) => new Promise((resolve, reject) => {
    if (!open) return reject(new Error(say('YumiScript has stopped', 'YumiScript остановился')));
    waiting.set(++last, { resolve, reject }); send({ id: last, method, params });
  });
  const receive = m => {
    if (m.method === 'textDocument/publishDiagnostics') {
      const doc = vscode.workspace.textDocuments.find(d => d.uri.toString() === vscode.Uri.parse(m.params.uri).toString());
      if (doc && m.params.version !== null && doc.version !== m.params.version) return;
      diagnostics.set(vscode.Uri.parse(m.params.uri), m.params.diagnostics.map(d => {
        const out = new vscode.Diagnostic(range(d.range), d.message, d.code === 'note' ? vscode.DiagnosticSeverity.Information : d.severity === 2 ? vscode.DiagnosticSeverity.Warning : vscode.DiagnosticSeverity.Error);
        out.source = 'YumiScript'; return out;
      }));
    }
    const w = waiting.get(m.id);
    if (!w) return;
    waiting.delete(m.id);
    if (m.error) w.reject(new Error(m.error.message)); else w.resolve(m.result);
  };
  proc.on('error', close); proc.stdin.on('error', close);
  proc.on('exit', code => close('yumiscript lsp: ' + code));
  proc.stderr.on('data', d => logs.append(d.toString()));
  proc.stdout.on('data', data => {
    buffer = Buffer.concat([buffer, data]);
    for (;;) {
      const end = buffer.indexOf('\r\n\r\n');
      if (end < 0) return;
      const size = Number(/Content-Length: (\d+)/i.exec(buffer.subarray(0, end).toString())[1]);
      if (buffer.length < end + 4 + size) return;
      const body = buffer.subarray(end + 4, end + 4 + size).toString();
      buffer = buffer.subarray(end + 4 + size);
      receive(JSON.parse(body));
    }
  });
  const folder = vscode.workspace.workspaceFolders?.[0]?.uri;
  const made = { request, send, stop: () => { close('stopped'); proc.kill(); } };
  request('initialize', { processId: process.pid, capabilities: {}, rootUri: folder?.scheme === 'file' ? folder.toString() : null, initializationOptions: { single: true } })
    .then(() => { send({ method: 'initialized', params: {} }); vscode.workspace.textDocuments.forEach(opened); }, close);
  return made;
}

const opened = d => { if (server && isYumiScript(d)) server.send({ method: 'textDocument/didOpen', params: { textDocument: { uri: d.uri.toString(), languageId: 'yumiscript', version: d.version, text: d.getText() } } }); };

function again() {
  if (server) server.stop();
  const yumiscript = find();
  server = yumiscript ? start(yumiscript) : null;
  return yumiscript;
}

// run and debug work on the saved file
async function saved(uri) {
  const file = uri || vscode.window.activeTextEditor?.document.uri;
  if (file) { const d = await vscode.workspace.openTextDocument(file); if (d.isDirty) await d.save(); }
  return file?.scheme === 'file' ? file.fsPath : null;
}

async function run(uri) {
  const yumiscript = find(), file = await saved(uri);
  if (!yumiscript) return missing();
  if (!file) return;
  const folder = vscode.workspace.getWorkspaceFolder(vscode.Uri.file(file)) || vscode.TaskScope.Workspace;
  const task = new vscode.Task({ type: 'yumiscript' }, folder, path.basename(file), 'YumiScript', new vscode.ProcessExecution(yumiscript, ['run', file], { cwd: path.dirname(file), env: environment() }));
  task.presentationOptions = { clear: true, focus: true, panel: vscode.TaskPanelKind.Dedicated, showReuseMessage: false };
  for (const e of vscode.tasks.taskExecutions) if (e.task.source === 'YumiScript' && e.task.name === task.name) e.terminate();
  await vscode.tasks.executeTask(task);
}

function activate(context) {
  logs = vscode.window.createOutputChannel('YumiScript'); diagnostics = vscode.languages.createDiagnosticCollection('yumiscript');
  const at = (d, p) => ({ textDocument: { uri: d.uri.toString() }, position: { line: p.line, character: p.character } });
  const ask = (method, params) => server ? server.request('textDocument/' + method, params) : Promise.resolve(null);
  const location = l => new vscode.Location(vscode.Uri.parse(l.uri), range(l.range));
  const { registerCommand } = vscode.commands, { languages, workspace } = vscode;
  const debug = async uri => { const program = await saved(uri); if (program) vscode.debug.startDebugging(undefined, { type: 'yumiscript', request: 'launch', name: path.basename(program), program }); };
  context.subscriptions.push(logs, diagnostics, { dispose: () => server?.stop() },
    registerCommand('yumiscript.run', run), registerCommand('yumiscript.debug', debug), registerCommand('yumiscript.restart', () => again() || missing()),
    workspace.onDidChangeConfiguration(e => { if (e.affectsConfiguration('yumiscript')) again(); }),
    workspace.onDidOpenTextDocument(opened),
    workspace.onDidChangeTextDocument(({ document: d }) => { if (server && isYumiScript(d)) server.send({ method: 'textDocument/didChange', params: { textDocument: { uri: d.uri.toString(), version: d.version }, contentChanges: [{ text: d.getText() }] } }); }),
    workspace.onDidCloseTextDocument(d => { if (server && isYumiScript(d)) server.send({ method: 'textDocument/didClose', params: { textDocument: { uri: d.uri.toString() } } }); }),
    languages.registerCompletionItemProvider('yumiscript', { async provideCompletionItems(d, p) {
      return (await ask('completion', at(d, p)) || []).map(i => {
        const item = new vscode.CompletionItem(i.label, i.kind ? i.kind - 1 : undefined);       // the protocol counts the kinds from 1, the editor from 0
        if (i.insertText) item.insertText = new vscode.SnippetString(i.insertText);
        item.detail = i.detail; item.documentation = i.documentation; return item;
      });
    } }, '.'),
    languages.registerDefinitionProvider('yumiscript', { async provideDefinition(d, p) { const l = await ask('definition', at(d, p)); return l && location(l); } }),
    languages.registerReferenceProvider('yumiscript', { async provideReferences(d, p, context) { return (await ask('references', { ...at(d, p), context }) || []).map(location); } }),
    languages.registerDocumentFormattingEditProvider('yumiscript', { async provideDocumentFormattingEdits(d) { return (await ask('formatting', at(d, { line: 0, character: 0 })) || []).map(e => vscode.TextEdit.replace(range(e.range), e.newText)); } }),
    languages.registerRenameProvider('yumiscript', { async provideRenameEdits(d, p, newName) {
      const edit = new vscode.WorkspaceEdit();
      for (const c of (await ask('rename', { ...at(d, p), newName }))?.documentChanges || []) for (const e of c.edits) edit.replace(vscode.Uri.parse(c.textDocument.uri), range(e.range), e.newText);
      return edit;
    } }),
    vscode.debug.registerDebugAdapterDescriptorFactory('yumiscript', { createDebugAdapterDescriptor() { const yumiscript = find(); if (!yumiscript) { missing(); return null; } return new vscode.DebugAdapterExecutable(yumiscript, ['debug', '--dap'], { env: environment() }); } }),
    vscode.debug.registerDebugConfigurationProvider('yumiscript', { async resolveDebugConfiguration(folder, config) {
      if (config.program) return config;
      const program = await saved(); return program ? { type: 'yumiscript', request: 'launch', name: path.basename(program), program } : null;       // F5 without a launch.json
    } }));
  if (!again()) missing();
}
module.exports = { activate };
