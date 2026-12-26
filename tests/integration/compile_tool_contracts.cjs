const {createHash} = require('node:crypto');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const {parseArgs} = require('node:util');

const ROOT = path.resolve(__dirname, '..', '..');
const DOCUMENT = path.join(ROOT, 'TOOL-DECLARATIONS-CURRENT.md');
const TARGET = path.join(ROOT, 'src', 'mcp', 'public_contract_data.json');
const CONNECTION_SCHEMA = path.join(ROOT, 'src/runtime/beyond/connection_id.schema.json');
// Preserve the published navigation order when a declaration changes owner.
const TOPICS = [
  'connect', 'context', 'plan', 'script', 'inspect', 'model', 'intersect', 'research',
  'diagram', 'analysis', 'scene', 'capture', 'view', 'grasshopper', 'drawing', 'asset', 'judge',
];
const CONSTRUCTION_SYSTEMS = path.join(ROOT, 'src', 'mcp', 'profiles', 'construction_system', 'manifest.json');
const TS_IN_VSCODE = path.join('resources', 'app', 'extensions', 'node_modules',
                               'typescript', 'lib', 'typescript.js');
const {values: options} = parseArgs({
  options: {check: {type: 'boolean'}, typescript: {type: 'string'}},
});
const ts = loadTypeScript(options.typescript ?? process.env.RHINOBEYOND_TYPESCRIPT_PATH);

const K = ts.SyntaxKind;
const kindToType = {
  [K.StringKeyword]: 'string', [K.NumberKeyword]: 'number', [K.BooleanKeyword]: 'boolean',
};
const aliases = new Map();
const commentAt = new Map();
const dedupe = values => [...new Set(values)];
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function loadTypeScript(explicit) {
  if (explicit) {
    const resolved = path.resolve(explicit);
    if (!fs.existsSync(resolved)) {
      throw Error(`TypeScript path does not exist: ${resolved}`);
    }
    return require(resolved);
  }
  try {
    return require('typescript');
  } catch (error) {
    if (error.code !== 'MODULE_NOT_FOUND') { throw error; }
  }
  const installations = [
    process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'Programs', 'Microsoft VS Code'),
    process.env.ProgramFiles && path.join(process.env.ProgramFiles, 'Microsoft VS Code'),
    '/usr/share/code',
    '/Applications/Visual Studio Code.app/Contents',
  ];
  for (const dir of installations.filter(Boolean)) {
    if (!fs.existsSync(dir)) { continue; }

    const nested = fs.readdirSync(dir, {withFileTypes: true})
      .filter(entry => entry.isDirectory() && /^[0-9a-f]{10}$/i.test(entry.name))
      .map(entry => path.join(dir, entry.name));
    const modulePath = [dir, ...nested].map(root => path.join(root, TS_IN_VSCODE)).find(fs.existsSync);
    if (modulePath) { return require(modulePath); }
  }
  throw Error('TypeScript is required to compile tool declarations. Pass --typescript with the path to a local typescript.js.');
}

function union(schemas) {
  const flat = schemas.flatMap(s => Object.keys(s).length === 1 && s.anyOf ? s.anyOf : [s]);
  if (flat.every(s => Object.keys(s).length === 2 && 'const' in s && s.type === flat[0].type)) {
    return {type: flat[0].type, enum: dedupe(flat.map(s => s.const))};
  }
  const unique = flat.filter((s, i) => flat.findIndex(t => same(s, t)) === i);
  return unique.length === 1 ? unique[0] : {anyOf: unique};
}

function describe(node) {
  const source = node.getSourceFile();
  const text = source.text;
  const before = ts.getLeadingCommentRanges(text, node.pos) || [];
  const after = ts.getTrailingCommentRanges(text, node.end) || [];
  const all = [...before, ...after];
  if (!all.length) { return undefined; }
  for (const {pos} of all) commentAt.get(source.fileName).add(pos);
  return all.map(({pos, end}) => text.slice(pos, end)
    .replace(/^\/\/\s?/, '')
    .replace(/^\/\*+|\*\/$/g, '')
    .replace(/^\s*\*\s?/gm, '')
    .trim()).join('\n');
}

function inputDefault(schema) {
  // A literal default is valid metadata. Text such as "current model" stays prose.
  const match = schema.description?.match(/(?:^|·\s*)기본값\s+("(?:[^"\\]|\\.)*"|true|false|null|-?\d+(?:\.\d+)?)(?=\s|\.|$)/m);
  if (match) { return {...schema, default: JSON.parse(match[1])}; }
  return schema;
}

function literal(value) {
  if (value === null) { return {type: 'null'}; }
  return {type: typeof value, const: value};
}

function values(s) {
  if ('const' in s) { return [s.const]; }
  if ('enum' in s) { return s.enum; }
  if ('anyOf' in s) { return s.anyOf.flatMap(values); }
  throw Error(`Not a finite key set: ${JSON.stringify(s)}`);
}

function intersect(schemas) {
  if (schemas.length === 1) { return schemas[0]; }
  const choices = schemas.findIndex(s => Object.keys(s).length === 1 && s.anyOf);
  if (choices >= 0) { return union(schemas[choices].anyOf.map(branch =>
    intersect([...schemas.slice(0, choices), branch, ...schemas.slice(choices + 1)]))); }
  if (!schemas.every(s => s.type === 'object' && s.properties)) { return {allOf: schemas}; }
  const properties = {};
  for (const s of schemas) {
    for (const [key, value] of Object.entries(s.properties)) {
      properties[key] = key in properties && !same(properties[key], value)
        ? {allOf: [properties[key], value]} : value;
    }
  }
  const required = dedupe(schemas.flatMap(s => s.required ?? []));
  return object(properties, required, schemas.some(s => s.additionalProperties === false));
}

function object(properties, required, closed = false) {
  return {type: 'object', properties, ...(required.length && {required}),
          ...(closed && {additionalProperties: false})};
}

function record(key, val) {
  if (same(key, {type: 'string'})) {
    return val === false ? object({}, [], true)
         : {type: 'object', additionalProperties: Object.keys(val).length ? val : true};
  }
  const keys = values(key);
  if (keys.some(key => typeof key !== 'string')) {
    throw Error('Record keys in a tool declaration must be strings.');
  }
  return object(Object.fromEntries(keys.map(k => [k, val])), keys, true);
}

function reference(node, input, locals) {
  const name = node.typeName.getText();
  const parameters = [...node.typeArguments ?? []].map(arg => convert(arg, input, locals));
  const argumentCount = {Integer: 0, Array: 1, Record: 2, Partial: 1, Omit: 2, Pick: 2};
  const topic = node.getSourceFile().fileName.split('_')[0];
  const alias = aliases.get(topic + '/' + name) ?? aliases.get('shared/' + name);
  const expected = argumentCount[name] ?? alias?.typeParameters?.length ?? 0;
  if (parameters.length !== expected) {
    throw Error(`${name} expects ${expected} type arguments.`);
  }
  if (name === 'Integer') { return {type: 'integer'}; }
  if (name === 'StructuralRole') {
    const {systems} = JSON.parse(fs.readFileSync(CONSTRUCTION_SYSTEMS, 'utf8'));
    const categories = systems.map(system => system.category);
    return {type: 'string', enum: dedupe(['column', 'beam', 'frame', 'support', ...categories])};
  }
  if (name === 'Array') { return {type: 'array', items: parameters[0]}; }
  if (name === 'Record') { return record(...parameters); }
  if (name === 'Partial') {
    const {required, ...result} = parameters[0];
    return result;
  }
  if (name === 'Omit' || name === 'Pick') {
    const [source, set] = parameters;
    const names = values(set);
    const keep = key => names.includes(key) === (name === 'Pick');
    return object(Object.fromEntries(Object.entries(source.properties).filter(([k]) => keep(k))),
                  (source.required ?? []).filter(keep), source.additionalProperties === false);
  }
  if (locals.has(name)) { return locals.get(name); }
  if (!alias) { throw Error(`Unknown alias ${name}`); }
  const scope = new Map(locals);
  for (const [i, param] of [...alias.typeParameters ?? []].entries()) {
    scope.set(param.name.text, parameters[i]);
  }
  const schema = convert(alias.type, input, scope);
  const description = describe(alias);
  return description ? {...schema, description} : schema;
}

function convert(node, input, locals = new Map()) {
  if (node.kind in kindToType) { return {type: kindToType[node.kind]}; }
  if (node.kind === K.UnknownKeyword) { return {}; }
  if (node.kind === K.NeverKeyword) { return false; }
  if (ts.isTypeLiteralNode(node)) {
    const properties = {};
    const required = [];
    for (const member of node.members) {
      if (!ts.isPropertySignature(member) || !member.type) { throw Error(member.getText()); }
      const key = member.name.text;
      const schema = convert(member.type, input, locals);
      const description = describe(member);
      if (schema === false && member.questionToken && input) { continue; }
      const annotated = schema === false ? {not: {}} : schema;
      properties[key] = description
        ? {...annotated, description: [description, schema.description].filter(Boolean).join('\n')}
        : schema;
      if (input) { properties[key] = inputDefault(properties[key]); }
      if (!member.questionToken) { required.push(key); }
    }
    return object(properties, required, input);
  }
  if (ts.isUnionTypeNode(node)) { return union(node.types.map(child => convert(child, input, locals))); }
  if (ts.isIntersectionTypeNode(node)) { return intersect(node.types.map(child => convert(child, input, locals))); }
  if (ts.isParenthesizedTypeNode(node)) { return convert(node.type, input, locals); }
  if (ts.isArrayTypeNode(node)) { return {type: 'array', items: convert(node.elementType, input, locals)}; }
  if (ts.isTupleTypeNode(node)) {
    const elements = node.elements.map(element => convert(element, input, locals));
    const length = elements.length;
    return {type: 'array', minItems: length, maxItems: length,
            ...(elements.every(element => same(element, elements[0]))
                 ? {items: elements[0]} : {prefixItems: elements})};
  }
  if (ts.isTypeReferenceNode(node)) { return reference(node, input, locals); }
  if (ts.isLiteralTypeNode(node)) {
    const v = node.literal;
    if (ts.isStringLiteral(v)) { return literal(v.text); }
    if (ts.isNumericLiteral(v)) { return literal(Number(v.text)); }
    if (v.kind === K.TrueKeyword) { return literal(true); }
    if (v.kind === K.FalseKeyword) { return literal(false); }
    if (v.kind === K.NullKeyword) { return literal(null); }
  }
  throw Error(`Unknown type ${ts.SyntaxKind[node.kind]}: ${node.getText()}`);
}

function root(schema, input) {
  if (schema.type === 'object') { return schema; }
  if (!schema.anyOf || !schema.anyOf.every(s => s.type === 'object')) {
    throw Error(`Expected object or union of objects: ${JSON.stringify(schema)}`);
  }
  const properties = {};
  const branches = schema.anyOf;
  for (const key of dedupe(branches.flatMap(s => Object.keys(s.properties)))) {
    const variants = branches.filter(s => key in s.properties).map(s => s.properties[key]);
    properties[key] = union(variants);
  }
  const required = (branches[0].required ?? []).filter(key => branches.every(s => s.required?.includes(key)));
  if (!input) { return {...object(properties, required), anyOf: branches}; }
  const variants = branches.map(s => ({
    properties: Object.fromEntries(Object.entries(properties).flatMap(([key, value]) => {
      if (!(key in s.properties)) { return [[key, false]]; }
      return same(value, s.properties[key]) ? [] : [[key, s.properties[key]]];
    })),
    ...((s.required ?? []).some(key => !required.includes(key)) && {
      required: s.required.filter(key => !required.includes(key)),
    }),
  }));
  return {...object(properties, required, true), anyOf: variants};
}

function toolInput(node) {
  if (!ts.isTypeReferenceNode(node) || node.typeName.getText() !== 'ConditionalInput') {
    return root(convert(node, true), true);
  }
  if (node.typeArguments?.length !== 1) {
    throw Error('ConditionalInput expects one union of object inputs.');
  }
  const {anyOf: branches, ...signature} = root(convert(node.typeArguments[0], true), true);
  if (!branches) {
    throw Error('ConditionalInput expects one union of object inputs.');
  }
  // Reject inputs that fail every branch without hiding common fields in Codex.
  return {...signature, not: {allOf: branches.map(branch => ({not: branch}))}};
}

function readTypes(name, code) {
  const source = ts.createSourceFile(name, code, ts.ScriptTarget.Latest, true);
  if (source.parseDiagnostics.length) {
    throw Error(name + ': ' + source.parseDiagnostics.map(d => d.messageText).join(', '));
  }
  commentAt.set(name, new Set());
  for (const statement of source.statements) {
    if (!ts.isTypeAliasDeclaration(statement)) {
      if (name === 'shared' || !ts.isVariableStatement(statement)) {
        throw Error(`Unexpected statement in ${name}: ${statement.getText()}`);
      }
      continue;
    }
    const key = name.split('_')[0] + '/' + statement.name.text;
    if (aliases.has(key)) { throw Error(`Duplicate alias ${statement.name.text}`); }
    aliases.set(key, statement);
  }
  return source;
}

function readDeclaration({name, description, code, constraints}) {
  if (!/^[a-z]+_[0-9]{2}-[a-z0-9]+(?:_[a-z0-9]+)*$/.test(name) || name.length > 45) {
    throw Error(
      `Invalid public tool name "${name}": expected <category>_<NN>-<name> (<=45 chars, no "__" double-underscore or extra hyphens).`,
    );
  }
  const source = readTypes(name, code);
  const variables = source.statements.filter(s => ts.isVariableStatement(s));
  const declaration = variables[0]?.declarationList.declarations[0];
  if (variables.length !== 1 || variables[0].declarationList.declarations.length !== 1 ||
      declaration.name.text !== 'tools' || !declaration.type || !ts.isTypeLiteralNode(declaration.type)) {
    throw Error(`Expected one tools declaration for ${name}.`);
  }
  const methods = declaration.type.members;
  if (methods.length !== 1 || !ts.isMethodSignature(methods[0]) ||
      methods[0].name.text !== `mcp__rhino__${name.replaceAll('-', '_')}`) {
    throw Error(`Unexpected tool method for ${name}.`);
  }
  const method = methods[0];
  if (method.parameters.length !== 1 || method.parameters[0].name.text !== 'args' ||
      !method.parameters[0].type || !method.type || !ts.isTypeReferenceNode(method.type) ||
      method.type.typeName.text !== 'Promise' || method.type.typeArguments?.length !== 1) {
    throw Error(`Expected one input and a Promise return type for ${name}.`);
  }
  const result = method.type.typeArguments[0];
  if (!ts.isTypeReferenceNode(result) || result.typeArguments?.length !== 1 ||
      result.typeName.text !== 'CallToolResult') {
    throw Error(`Expected CallToolResult for ${name}.`);
  }
  return {name, description, code, constraints, input: method.parameters[0].type, output: result.typeArguments[0]};
}

function checkComments({name, code}) {
  const scanner = ts.createScanner(ts.ScriptTarget.Latest, false, ts.LanguageVariant.Standard, code);
  for (let token = scanner.scan(); token !== K.EndOfFileToken; token = scanner.scan()) {
    if (token !== K.SingleLineCommentTrivia && token !== K.MultiLineCommentTrivia) { continue; }
    if (!commentAt.get(name).has(scanner.getTokenPos())) {
      throw Error(`Unassigned comment in ${name}: ${scanner.getTokenText()}`);
    }
  }
}

function constrainedInput(tool, connectionSchema) {
  // A TS alias can share object references. A bound applies only at its declared path.
  const schema = JSON.parse(JSON.stringify(toolInput(tool.input)));
  const properties = schema.properties;
  if (properties.connection_id) { Object.assign(properties.connection_id, connectionSchema); }

  // Resolve JSON Pointers against the compiled input properties before adding bounds.
  for (const [pointer, additions] of Object.entries(tool.constraints)) {
    if (!pointer.startsWith('/')) { throw Error(`Invalid constraint path in ${tool.name}: ${pointer}`); }
    const target = pointer.slice(1).split('/').reduce((node, key) => {
      key = key.replace(/~1/g, '/').replace(/~0/g, '~');
      return node && Object.hasOwn(node, key) ? node[key] : undefined;
    }, properties);
    if (!target || typeof target !== 'object' || Array.isArray(target) ||
        !additions || typeof additions !== 'object' || Array.isArray(additions)) {
      throw Error(`Invalid constraint in ${tool.name}: ${pointer}`);
    }
    for (const [key, value] of Object.entries(additions)) {
      if (Object.hasOwn(target, key)) { throw Error(`Repeated constraint in ${tool.name}: ${pointer}/${key}`); }
      target[key] = value;
    }
  }
  return schema;
}

function layout(value, depth = 0) {
  const prefix = '  '.repeat(depth);
  const indent = prefix + '  ';
  const kind = Array.isArray(value) ? 'array' : typeof value;
  if (value === null || !['object', 'array'].includes(kind)) { return JSON.stringify(value); }
  const pairs = kind === 'object' ? Object.entries(value) : value;
  const single = kind === 'object'
    ? '{' + pairs.map(([key, item]) => JSON.stringify(key) + ': ' + JSON.stringify(item)).join(', ') + '}'
    : '[' + pairs.map(item => JSON.stringify(item)).join(', ') + ']';
  if (!pairs.length || depth > 2 && prefix.length + single.length < 105) { return single; }
  const lines = kind === 'object'
    ? pairs.map(([key, item]) => indent + JSON.stringify(key) + ': ' + layout(item, depth + 1))
    : pairs.map(item => indent + layout(item, depth + 1));
  const [open, close] = kind === 'object' ? '{}' : '[]';
  return open + '\n' + lines.join(',\n') + '\n' + prefix + close;
}

function normalized(file) {
  return fs.readFileSync(file, 'utf8').replace(/\r\n?/g, '\n');
}

function addTopic(content, file, topics, owners) {
  const [header, ...sections] = content.trimEnd().split(/\n(?=### )/);
  const [, topic, intro] = /^## ([a-z0-9_]+)(?:\n\n([\s\S]+?))?\s*$/.exec(header) ?? [];
  if (!topic || !sections.length) { throw Error(`Expected a topic and tool declarations in ${file}`); }
  const group = topics.get(topic) ?? {intro: '', tools: []};
  if (intro && group.intro) { throw Error(`Repeated introduction for ${topic}`); }
  if (intro) { group.intro = intro; }
  topics.set(topic, group);
  for (const section of sections) {
    const block = section.trimEnd();
    const [, name, description, code, constraints] = /^### ([\w-]+)\n\n([\s\S]+?)\n\n```ts\n([\s\S]+?)\n```(?:\n\n\*\*입력 제약\*\*\n\n```json\n([\s\S]+?)\n```)?$/.exec(block) ?? [];
    if (!name || !name.startsWith(topic + '_')) { throw Error(`Invalid tool declaration in ${file}: ${block.split('\n')[0]}`); }
    if (owners.has(name)) { throw Error(`Duplicate declaration ${name}: ${owners.get(name)} and ${file}`); }
    const bounds = constraints ? JSON.parse(constraints) : {};
    if (!bounds || typeof bounds !== 'object' || Array.isArray(bounds)) {
      throw Error(`Expected an input constraint map in ${name}.`);
    }
    owners.set(name, file);
    group.tools.push({name, description, code, block, constraints: bounds});
  }
}

function readDocumentSources() {
  const sections = normalized(DOCUMENT).split(/\n(?=## )/);
  const topics = new Map();
  const owners = new Map();
  let types = null;
  for (const section of sections.slice(1)) {
    if (section.startsWith('## 공통 타입\n')) {
      const match = /^## 공통 타입\n\n```ts\n([\s\S]+?)\n```\s*$/.exec(section.trimEnd());
      if (!match) { throw Error(`Invalid shared types section in ${DOCUMENT}`); }
      if (types !== null) { throw Error(`Repeated shared types section in ${DOCUMENT}`); }
      types = match[1].trimEnd();
      continue;
    }
    addTopic(section, DOCUMENT, topics, owners);
  }
  if (types === null) { throw Error(`Missing shared types section (## 공통 타입) in ${DOCUMENT}`); }

  const priority = name => TOPICS.includes(name) ? TOPICS.indexOf(name) : TOPICS.length;
  const ordered = [...topics].sort(([a], [b]) => priority(a) - priority(b) || a.localeCompare(b));
  for (const [, group] of ordered) { group.tools.sort((a, b) => a.name.localeCompare(b.name)); }
  return {types, topics: ordered};
}

function readRegistration() {
  const executable = process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python';
  const python = process.env.RHINOBEYOND_TEST_PYTHON ?? path.join(ROOT, 'data/development/.venv', executable);
  const output = execFileSync(python, ['-I', '-B', path.join(__dirname, 'tool_registration.py')], {encoding: 'utf8'});
  return JSON.parse(output);
}

function renderDocument(topics, types, registry, connectionSchema) {
  const management = Object.keys(registry.management).length;
  const terminal = Object.keys(registry.document).length;
  const sections = [
    '# 현행 툴 선언',
    `이 문서는 공개 도구의 단일 원본이다. beyond는 도구 ${terminal + management}개, RhinoTerminal은 연결 관리 도구 ${management}개를 제외한 ${terminal}개를 제공한다. RhinoTerminal은 현재 문서에 연결되어 있어 \`connection_id\`를 받지 않는다. 실제 두 경로의 스키마는 [런타임 선언 스냅샷](tests/integration/tool_catalogs.md)에서 확인한다. [원본 편집·생성 절차](tests/README.md#공개-선언-편집과-생성)를 따른다.`,
    '`connection_id`는 `connect_02-session` 또는 `connect_03-start_session`에서 받는다. 이 인자를 받는 도구에는 다음 공통 입력 제약이 적용된다.',
    '```json\n' + JSON.stringify(connectionSchema) + '\n```',
    '\`Integer\`는 정수다. \`CallToolResult<T>\`는 \`structuredContent\`에 JSON 객체 \`T\`를 반환한다. 이미지나 파일 콘텐츠는 별도로 전달한다. \`ConditionalInput<T>\`는 검증 분기를 유지하면서 전체 인자를 최상위에 표시한다.',
    'Antigravity 응답 모드는 beyond와 문서 전용 연결 모두에서 같은 JSON 객체를 text 콘텐츠에도 한 번 제공한다. 다른 클라이언트의 구조화 응답 모드는 이 중복 text를 제공하지 않는다. 첨부 콘텐츠와 실패의 \`isError\` 표시는 두 모드에서 유지한다.',
    '## 공통 타입', '```ts\n' + types + '\n```',
  ];
  for (const [name, group] of topics) {
    sections.push('## ' + name);
    if (group.intro) { sections.push(group.intro); }
    sections.push(...group.tools.map(tool => tool.block));
  }
  return sections.join('\n\n') + '\n';
}

function compile() {
  const registry = readRegistration();
  const {types, topics} = readDocumentSources();
  const tools = topics.flatMap(([, group]) => group.tools);
  const declared = new Set(tools.map(tool => tool.name));
  const entries = [...Object.entries(registry.document), ...Object.entries(registry.management)];
  const registered = entries.map(([name]) => name);
  const names = new Set(registered);
  if (names.size !== registered.length) { throw Error('Duplicate public tool registration.'); }
  const missing = registered.filter(name => !declared.has(name));
  const extra = [...declared].filter(name => !names.has(name));
  if (missing.length || extra.length) {
    throw Error(`Declaration/registration mismatch. Missing: ${missing.join(', ')}. Unregistered: ${extra.join(', ')}.`);
  }

  const operations = Object.fromEntries(entries.map(([name, operation]) => [operation, name]));
  if (Object.keys(operations).length !== registered.length) { throw Error('Duplicate internal operation name.'); }

  readTypes('shared', types);
  const declarations = tools.map(readDeclaration);
  const connectionSchema = JSON.parse(normalized(CONNECTION_SCHEMA));
  const contracts = Object.fromEntries(declarations.map(d => [
    d.name, {description: d.description, input_schema: constrainedInput(d, connectionSchema),
             payload_schema: root(convert(d.output, false), false)},
  ]));
  declarations.forEach(checkComments);
  checkComments({name: 'shared', code: types});
  const document = renderDocument(topics, types, registry, connectionSchema);
  const source_sha256 = createHash('sha256').update(document, 'utf8').digest('hex');
  return new Map([[DOCUMENT, document], [TARGET, layout({source_sha256, operations, tools: contracts}) + '\n']]);
}

try {
  for (const [target, result] of compile()) {
    if (!options.check) { fs.writeFileSync(target, result); continue; }
    if (!fs.existsSync(target) || normalized(target) !== result) {
      throw Error(`${path.basename(target)} is out of date. Run compile_tool_contracts.cjs without --check.`);
    }
  }
  if (options.check) { console.log('Public tool document and packaged schemas match their sources.'); }
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
