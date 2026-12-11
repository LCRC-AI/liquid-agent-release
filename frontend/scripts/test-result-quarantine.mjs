// Exercise the actual cache/display sanitizers without generating scientific data.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
import vm from 'node:vm';
import ts from 'typescript';

const source = await readFile(new URL('../src/App.tsx', import.meta.url), 'utf8');
const ast = ts.createSourceFile('App.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
const constants = new Set(['NON_RESULT_ARTIFACT_SEGMENTS', 'AGENT_ARTIFACT_SEGMENTS', 'AGENT_ARTIFACT_NAMES', 'AGENT_ARTIFACT_PREFIXES']);
const declarations = ast.statements.filter(statement =>
  ts.isFunctionDeclaration(statement) ||
  (ts.isVariableStatement(statement) && statement.declarationList.declarations.some(declaration => constants.has(declaration.name.getText(ast))))
).map(statement => statement.getText(ast).replace(/^export (?:default )?/, ''));
const code = ts.transpileModule(declarations.join('\n'), {compilerOptions: {target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.React}}).outputText;
const context = vm.createContext({formatUiDate: value => value});
vm.runInContext(code, context);
const artifact = (path, mime='image/png') => ({path, name: path.split(/[\\/]/).at(-1), mime, size_bytes: 100, modified_time: 1});
const payload = artifacts => ({conversation_id:'test-owned', data_root:'/', dataset_resolved:'/owned', artifacts});
const snapshot = artifacts => ({id:'saved-history', createdAt:'2026-10-03', label:'Old cache label', signature:'old', artifactCount:artifacts.length,
  selectedArtifactPath:artifacts[0]?.path, sessionId:'retained-session', payload:payload(artifacts)});

test('failed result quarantine is hidden for POSIX and Windows saved paths', () => {
  for (const path of ['/owned/assistant/rollback/run1/report.md', '/owned/assistant/rollback/run2/cfdna_qc.png', 'C:\\owned\\assistant\\rollback\\run3\\qc.png']) {
    assert.equal(context.isAgentResultArtifactForDisplay(artifact(path)), false, path);
  }
  for (const path of ['/owned/analysis/rollback/report.md', '/owned/assistant/reports/rollback_notes.md', '/owned/analysis/methods/proteomics/feature_qc.png']) {
    assert.equal(context.isAgentResultArtifactForDisplay(artifact(path)), true, path);
  }
});

test('a cached history containing only quarantined files does not restore a false result', () => {
  const original = snapshot([artifact('/owned/assistant/rollback/run1/size_fit.png')]);
  const before = JSON.stringify(original);
  assert.equal(context.sanitizeResultsSnapshot(original), null);
  assert.equal(JSON.stringify(original), before, 'Sanitizing display preserves the saved evidence record');
});

test('mixed history retains completed evidence and selects a valid artifact', () => {
  const failed = artifact('/owned/assistant/rollback/run1/size_fit.png');
  const completed = artifact('/owned/analysis/methods/size_done/size_fit.png');
  const original = snapshot([failed, completed]);
  const before = JSON.stringify(original);
  const restored = context.sanitizeResultsSnapshot(original);
  assert.equal(restored.id, original.id);
  assert.equal(restored.sessionId, original.sessionId);
  assert.equal(restored.artifactCount, 1);
  assert.equal(restored.selectedArtifactPath, completed.path);
  assert.equal(restored.payload.artifacts.length, 1);
  assert.equal(restored.payload.artifacts[0].path, completed.path);
  assert.equal(JSON.stringify(original), before);
});

test('owned results beneath hidden ancestors retain their original fetch paths', () => {
  const root = '/Users/researcher/.codex/outputs/conversation/workspace';
  const report = {...artifact(`${root}/assistant/reports/autopilot_report_scientific.md`, 'text/markdown'),
    id:'artifact:2267ce4df648ac30', dataset_relative_path:'assistant/reports/autopilot_report_scientific.md'};
  const valid = {...payload([report]), dataset_resolved:root};
  const filtered = context.sanitizeResultsPayload(valid);
  assert.equal(filtered.artifacts.length, 1);
  assert.equal(filtered.artifacts[0].path, report.path, 'Fetch and ACL use the unchanged original path');
  const restored = context.sanitizeResultsSnapshot({...snapshot([report]), payload:valid});
  assert.equal(restored.selectedArtifactPath, report.path);
  for (const relative of ['assistant/.private/report.md', 'assistant/rollback/run/report.md', 'analysis/inputs/report.md', '../analysis/report.md', '/analysis/report.md']) {
    const hidden = {...report, dataset_relative_path:relative};
    assert.equal(context.sanitizeResultsPayload({...valid, artifacts:[hidden]}).artifacts.length, 0, relative);
  }
  assert.equal(context.sanitizeResultsPayload({...valid, artifacts:[{...report, path:`${root}/../other/analysis/report.md`}]}).artifacts.length, 0);
});

test('old cached and joint-source payloads recover paths relative to every owned root', () => {
  const root = '/Users/researcher/.codex/outputs/conversation/source-a/workspace';
  const second = '/Users/researcher/.codex/outputs/conversation/source-b/workspace';
  const report = artifact(`${second}/assistant/reports/autopilot_report_scientific.md`, 'text/markdown');
  const figure = artifact(`${root}/analysis/qc.png`);
  const outside = artifact('/outside/analysis/foreign.png');
  const cached = {...payload([report, figure, outside]), dataset_resolved:root, result_roots:[root, second]};
  assert.deepEqual(Array.from(context.sanitizeResultsPayload(cached).artifacts, item => item.path), [report.path, figure.path]);
  const relative = artifact('.codex/outputs/conversation/source-a/workspace/analysis/qc.png');
  assert.equal(context.sanitizeResultsPayload({...cached, data_root:'/Users/researcher', artifacts:[relative]}).artifacts.length, 1);
  const windows = artifact('C:\\Users\\Researcher\\.codex\\outputs\\workspace\\analysis\\qc.png');
  assert.equal(context.sanitizeResultsPayload({...cached, dataset_resolved:'c:\\users\\researcher\\.codex\\outputs\\workspace', result_roots:[], artifacts:[windows]}).artifacts.length, 1);
  for (const relative of ['assistant/.private/report.md', 'assistant/rollback/run/report.md', 'analysis/inputs/report.md']) {
    assert.equal(context.sanitizeResultsPayload({...cached, artifacts:[artifact(`${second}/${relative}`, 'text/markdown')]}).artifacts.length, 0, relative);
  }
});

test('the real report resolver opens an owned hidden-ancestor report after sanitization', () => {
  let resolver;
  const visit = node => {
    if (ts.isVariableDeclaration(node) && node.name.getText(ast) === 'resolveResultArtifact') resolver = node;
    ts.forEachChild(node, visit);
  };
  visit(ast);
  assert.ok(resolver, 'Exercise the production resolver, not a fixture implementation');
  const resolverCode = ts.transpileModule(`const ${resolver.getText(ast)}; globalThis.resolveOwnedReport = resolveResultArtifact;`,
    {compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
  const root = '/Users/researcher/.codex/outputs/conversation/workspace';
  const report = {...artifact(`${root}/assistant/reports/autopilot_report_scientific.md`, 'text/markdown'),
    id:'artifact:2267ce4df648ac30', dataset_relative_path:'assistant/reports/autopilot_report_scientific.md'};
  const opened = [];
  context.displayResults = context.sanitizeResultsPayload({...payload([report]), dataset_resolved:root});
  context.activeConversationId = 'test-owned';
  context.resultsPreviewSessionId = 'owned-session';
  context.loadFilePreview = (...args) => opened.push(args);
  vm.runInContext(resolverCode, context);
  const open = context.resolveOwnedReport(report.id);
  assert.equal(typeof open, 'function');
  open();
  assert.equal(opened[0][0].path, report.path);
  assert.equal(opened[0][1], 'owned-session');
  assert.equal(context.resolveOwnedReport('artifact:1111111111111111'), undefined);
  context.activeConversationId = 'another-conversation';
  assert.equal(context.resolveOwnedReport(report.id), undefined, 'Conversation ownership remains required');
});
