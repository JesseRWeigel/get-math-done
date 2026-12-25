const { test: nodeTest } = require('node:test');
// The installer uses the POSIX venv/bin layout; this shim exercises that path.
const test = (name, fn) => nodeTest(name, { skip: process.platform === 'win32' }, fn);
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const install = path.resolve(__dirname, '../bin/install.js');

function fixture(t, pipExit) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'gmd-install-test-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const home = path.join(root, 'home');
  const project = path.join(root, 'project');
  const managed = path.join(root, 'managed');
  const pythonDir = path.join(managed, 'venv', 'bin');
  const bin = path.join(root, 'bin');
  for (const dir of [home, project, pythonDir, bin]) fs.mkdirSync(dir, { recursive: true });

  // Real CLI with deterministic synthetic Python, no network or real home/config.
  const shim = '#!' + process.execPath + '\n' +
    'const a = process.argv.slice(2);\n' +
    'if (a[0] === "--version") console.log("Python 3.13.1");\n' +
    'else if (a.includes("pip")) process.exit(' + pipExit + ');\n' +
    'else if (a[0] === "-c") process.exit(1);\n';
  for (const name of [path.join(bin, 'python3.13'), path.join(pythonDir, 'python')]) {
    fs.writeFileSync(name, shim, { mode: 0o755 });
  }
  const env = { ...process.env, HOME: home, USERPROFILE: home,
    GMD_HOME: managed, PATH: bin };
  return { home, project, env };
}

test('failed installation exits nonzero and preserves existing user configuration', (t) => {
  const { project, env } = fixture(t, 1);
  const config = path.join(project, '.mcp.json');
  const existing = '{"mcpServers":{"other":{"command":"unrelated"}}}\n';
  fs.writeFileSync(config, existing);
  const result = spawnSync(process.execPath, [install, '--local'], {
    cwd: project, env, encoding: 'utf8', timeout: 30000,
  });
  assert.equal(result.status, 1, result.stdout + result.stderr);
  assert.match(result.stderr, /Failed to install Python package/);
  assert.doesNotMatch(result.stdout, /installed successfully/);
  assert.equal(fs.readFileSync(config, 'utf8'), existing);
  assert.equal(fs.existsSync(path.join(project, '.claude')), false);
});

test('successful installation registers managed servers and preserves unrelated entries', (t) => {
  const { project, env } = fixture(t, 0);
  const config = path.join(project, '.mcp.json');
  fs.writeFileSync(config, JSON.stringify({mcpServers: {other: {command: 'unrelated'}}}));
  const result = spawnSync(process.execPath, [install, '--local'], {
    cwd: project, env, encoding: 'utf8', timeout: 30000,
  });
  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.match(result.stdout, /installed successfully/);
  const value = JSON.parse(fs.readFileSync(config, 'utf8'));
  assert.deepEqual(value.mcpServers.other, {command: 'unrelated'});
  assert.equal(Object.keys(value.mcpServers).filter(k => k.startsWith('gmd-')).length, 6);
  assert.equal(fs.existsSync(path.join(project, '.claude/gmd-manifest.json')), true);
});

test('malformed existing configuration fails before registering or rewriting files', (t) => {
  for (const [name, content] of [
    ['.mcp.json', '{invalid'],
    ['.mcp.json', '{"mcpServers": []}'],
    ['.claude/settings.json', '{invalid'],
    ['.claude/settings.json', '{"statusLine": "invalid"}'],
  ]) {
    const { project, env } = fixture(t, 0);
    const config = path.join(project, name);
    fs.mkdirSync(path.dirname(config), { recursive: true });
    fs.writeFileSync(config, content);
    const result = spawnSync(process.execPath, [install, '--local'], {
      cwd: project, env, encoding: 'utf8', timeout: 30000,
    });
    assert.equal(result.status, 1, result.stdout + result.stderr);
    assert.match(result.stderr, /Existing configuration was not changed/);
    assert.doesNotMatch(result.stdout, /installed successfully|Using Python/);
    assert.equal(fs.readFileSync(config, 'utf8'), content);
    assert.equal(fs.existsSync(path.join(project, '.claude/gmd-manifest.json')), false);
    if (name !== '.mcp.json') assert.equal(fs.existsSync(path.join(project, '.mcp.json')), false);
  }
});

test('uninstall leaves unrelated services and configuration intact', (t) => {
  const { project, env } = fixture(t, 0);
  const config = path.join(project, '.mcp.json');
  fs.writeFileSync(config, JSON.stringify({mcpServers: {other: {command: 'unrelated'}, 'gmd-state': {command: 'managed'}}}));
  const result = spawnSync(process.execPath, [install, '--uninstall', '--local'], {
    cwd: project, env, encoding: 'utf8', timeout: 30000,
  });
  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.deepEqual(JSON.parse(fs.readFileSync(config, 'utf8')), {mcpServers: {other: {command: 'unrelated'}}});
});

test('global install respects isolated home and preserves both config objects', (t) => {
  const { project, home, env } = fixture(t, 0);
  const config = path.join(home, '.claude.json');
  const settings = path.join(home, '.claude/settings.json');
  fs.mkdirSync(path.dirname(settings), { recursive: true });
  fs.writeFileSync(config, '{"mcpServers":{"other":{"command":"unrelated"}}}');
  fs.writeFileSync(settings, '{"permissions":{"allow":["Example"]}}');
  const result = spawnSync(process.execPath, [install, '--global'], {
    cwd: project, env, encoding: 'utf8', timeout: 30000,
  });
  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.deepEqual(JSON.parse(fs.readFileSync(config, 'utf8')).mcpServers.other, {command:'unrelated'});
  assert.deepEqual(JSON.parse(fs.readFileSync(settings, 'utf8')).permissions, {allow:['Example']});
  assert.equal(fs.existsSync(path.join(project, '.mcp.json')), false);
  assert.equal(fs.existsSync(path.join(home, '.claude/gmd-manifest.json')), true);
});
