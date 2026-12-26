import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';

// Run the shipped panel receivers without Rhino; only the DOM is replaced.
const elements = new Map();
class Element {
  value = '';
  checked = false;
  dataset = {};
  style = {setProperty() {}};
  classList = {add() {}, remove() {}, toggle() {}};
  options = [{}];
  selectedOptions = [];
  parentElement = {dataset: {}};
  tHead = {replaceChildren() {}};
  tFoot = {replaceChildren() {}};
  tBodies = [{replaceChildren() {}}];
  setAttribute() {}
  addEventListener() {}
  replaceChildren() {}
  append() {}
  closest() { return null; }
  querySelector() { return new Element(); }
}
const get = id => {
  if (!elements.has(id)) { elements.set(id, new Element()); }
  return elements.get(id);
};
globalThis.document = {
  getElementById: get, documentElement: new Element(),
  querySelector: selector => selector === '.masthead' ? null : new Element(),
  querySelectorAll: () => [], createElement: () => new Element()
};
globalThis.window = {};
globalThis.location = {search: '?panel=1&bridge=' + '0'.repeat(32), hash: ''};
globalThis.addEventListener = () => {};

for (const name of ['karamba.js', 'results.js']) {
  await import(new URL(name, pathToFileURL(process.argv[2] + '/')));
}
const ids = ['analysis-outcome', 'analysis-status', 'analysis-message', 'stability-block',
  'stability-value', 'stability-basis', 'verdict', 'sum-alpha', 'sum-alpha-note', 'diagram-caption'];
const reports = JSON.parse(readFileSync(0, 'utf8'));
const rendered = reports.map(report => {
  window.rhinoBeyondAnalysisReceive(report);
  window.rhinoBeyondResultsReceive(report);
  return Object.fromEntries(ids.map(id => {
    const el = get(id);
    return [id, {text: el.textContent, state: el.dataset.state, hidden: el.hidden}];
  }));
});
console.log(JSON.stringify({rendered, reports}));
