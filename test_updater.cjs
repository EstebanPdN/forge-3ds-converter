// node --test test_updater.cjs
const assert = require('node:assert/strict')
const { spawnSync } = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const updater = require('./updater.cjs')

test('compareVersions orders release tags against package versions', () => {
  const {compareVersions} = updater
  assert.equal(compareVersions('v1.4', '1.3.0'), 1)
  assert.equal(compareVersions('v1.4', '1.4.0'), 0)
  assert.equal(compareVersions('v1.4', '1.5.0'), -1)
  assert.equal(compareVersions('v1.10', '1.9.0'), 1)
  assert.equal(compareVersions('v2', '1.99.99'), 1)
  assert.equal(compareVersions('1.5.1', '1.5.0'), 1)
  assert.equal(compareVersions(' V1.5.0 ', '1.5.0'), 0)
  assert.equal(compareVersions('v1.5.0-beta.1', '1.5.0'), -1)
  assert.equal(compareVersions('v1.5.0', '1.5.0-beta.1'), 1)
  assert.equal(compareVersions('v1.5.0-beta.2', '1.5.0-beta.1'), 1)
  assert.equal(compareVersions('latest', '1.5.0'), null)
  assert.equal(compareVersions(undefined, '1.5.0'), null)
  assert.equal(compareVersions('v1.4.0.1', '1.4.0'), null)
})

test('parseManifest reads sha256sum output', () => {
  const sums = updater.parseManifest(
    '9ba301aa084e47e09f51033dd8207b55c279472efe7ea7cfe9e99092f6f1c2d8  Forge-3DS-Converter-linux-x64.tar.gz\n' +
    'E93E0A01414FB058A17D5A73BA89A816ED5C38BE0EFBCFA413C90E69591FC660 *Forge-3DS-Converter-mac-arm64.zip\r\n' +
    '\n')
  assert.equal(sums.size, 2)
  assert.equal(sums.get('Forge-3DS-Converter-linux-x64.tar.gz'), '9ba301aa084e47e09f51033dd8207b55c279472efe7ea7cfe9e99092f6f1c2d8')
  assert.equal(sums.get('Forge-3DS-Converter-mac-arm64.zip'), 'e93e0a01414fb058a17d5a73ba89a816ed5c38be0efbcfa413c90e69591fc660')
  assert.equal(sums.get('Forge-3DS-Converter-windows-x64.zip'), undefined)
  assert.throws(() => updater.parseManifest('abc  file.zip'), {code:'manifest'})
  assert.throws(() => updater.parseManifest('a'.repeat(64) + '  x.zip\n' + 'b'.repeat(64) + '  x.zip'), {code:'manifest'})
})

test('assetName matches the release archives', () => {
  assert.equal(updater.assetName('darwin', 'arm64'), 'Forge-3DS-Converter-mac-arm64.zip')
  assert.equal(updater.assetName('darwin', 'x64'), 'Forge-3DS-Converter-mac-intel.zip')
  assert.equal(updater.assetName('win32', 'x64'), 'Forge-3DS-Converter-windows-x64.zip')
  assert.equal(updater.assetName('linux', 'x64'), 'Forge-3DS-Converter-linux-x64.tar.gz')
  assert.equal(updater.assetName('linux', 'arm64'), null)
})

test('allowedUrl only accepts GitHub release addresses', () => {
  const ok = [
    'https://api.github.com/repos/EstebanPdN/forge-3ds-converter/releases/latest',
    'https://github.com/EstebanPdN/forge-3ds-converter/releases/download/v1.4/Converter-SHA256SUMS.txt',
    'https://objects.githubusercontent.com/github-production-release-asset-2e65be/1?x=1',
    'https://release-assets.githubusercontent.com/github-production-release-asset/1/2?sp=r'
  ]
  const blocked = [
    'http://github.com/EstebanPdN/forge-3ds-converter/releases/download/v1.4/a.zip',
    'https://github.com/someone/else/releases/download/v1.4/a.zip',
    'https://github.com.evil.example/EstebanPdN/forge-3ds-converter/releases/download/v1.4/a.zip',
    'https://user:pass@github.com/EstebanPdN/forge-3ds-converter/releases/download/v1.4/a.zip',
    'https://objects.githubusercontent.com:8443/a',
    'https://api.github.com/repos/someone/else/releases/latest',
    'https://raw.githubusercontent.com/EstebanPdN/forge-3ds-converter/main/a.zip',
    'file:///etc/passwd', 'not a url'
  ]
  for (const url of ok) assert.ok(updater.allowedUrl(url), url)
  for (const url of blocked) assert.ok(!updater.allowedUrl(url), url)
})

test('download reports a write failure and can retry without restarting', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'forge-download-'))
  t.after(() => fs.rmSync(root, {recursive:true, force:true}))
  const url = 'https://github.com/EstebanPdN/forge-3ds-converter/releases/download/v2.3/test.zip'
  const folder = path.join(root, 'retry')
  const file = path.join(folder, 'test.zip')
  t.mock.method(globalThis, 'fetch', async () => new Response('abc'))
  await assert.rejects(updater.download(url, file), {code:'ENOENT'})

  fs.mkdirSync(folder)
  const progress = []
  const hash = await updater.download(url, file, undefined, (...step) => progress.push(step))
  assert.equal(hash, 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
  assert.equal(fs.readFileSync(file, 'utf8'), 'abc')
  assert.deepEqual(progress.at(-1), [3, 3])
})

test('cancelling a stalled download closes the stream and releases the file', {timeout:5000}, async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'forge-cancel-'))
  t.after(() => fs.rmSync(root, {recursive:true, force:true}))
  const file = path.join(root, 'partial.zip')
  const controller = new AbortController()
  let cancelled = false
  const body = new ReadableStream({
    start(stream) { stream.enqueue(new Uint8Array([42])) },
    cancel() { cancelled = true }
  })
  t.mock.method(globalThis, 'fetch', async () => new Response(body))
  const url = 'https://github.com/EstebanPdN/forge-3ds-converter/releases/download/v2.3/test.zip'
  await assert.rejects(updater.download(url, file, controller.signal, () => controller.abort()), {name:'AbortError'})
  assert.equal(cancelled, true)
  fs.unlinkSync(file)
})

test('download cancels rejected responses without opening a file', async t => {
  const url = 'https://github.com/EstebanPdN/forge-3ds-converter/releases/download/v2.3/test.zip'
  let cancelled = 0
  const body = () => new ReadableStream({cancel() { cancelled++ }})
  const responses = [new Response(body(), {status:404}),
    new Response(body(), {headers:{'content-length':String((1 << 30) + 1)}}), new Response(null, {status:204})]
  t.mock.method(globalThis, 'fetch', async () => responses.shift())
  for (const message of ['HTTP 404', 'Download too large', 'Empty download']) {
    await assert.rejects(updater.download(url, null), {code:'http', message})
  }
  assert.equal(cancelled, 2)
})

test('releaseNotes keeps the changelog section', () => {
  const body = 'Intro\r\n\r\n## Changelog\r\n\r\n- One\r\n- Two\r\n\r\n## Installation\r\n\r\n1. Download'
  assert.equal(updater.releaseNotes(body), '- One\n- Two')
  assert.equal(updater.releaseNotes('- Only notes'), '- Only notes')
  assert.equal(updater.releaseNotes(null), '')
})

test('installTarget replaces the .app bundle or the package folder', () => {
  assert.deepEqual(updater.installTarget('/Applications/Forge 3DS Converter.app/Contents/MacOS/Forge 3DS Converter', 'darwin'),
    {target:'/Applications/Forge 3DS Converter.app', launch:'open'})
  assert.throws(() => updater.installTarget(
    '/private/var/folders/x/AppTranslocation/1/d/Forge 3DS Converter.app/Contents/MacOS/Forge 3DS Converter', 'darwin'),
  {code:'translocated'})
  assert.deepEqual(updater.installTarget('/home/me/Forge 3DS Converter-linux-x64/Forge 3DS Converter', 'linux'),
    {target:'/home/me/Forge 3DS Converter-linux-x64', launch:'Forge 3DS Converter'})
  assert.deepEqual(updater.installTarget('C:\\Tools\\Forge 3DS Converter-win32-x64\\Forge 3DS Converter.exe', 'win32'),
    {target:'C:\\Tools\\Forge 3DS Converter-win32-x64', launch:'Forge 3DS Converter.exe'})
})

// The POSIX helper swaps the folder after the given process exits, then relaunches the new copy.
test('shell helper swaps the package and relaunches it', {skip:process.platform === 'win32'}, async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'forge-helper-test-'))
  try {
    const make = (folder, version) => {
      fs.mkdirSync(path.join(folder, 'resources'), {recursive:true})
      fs.writeFileSync(path.join(folder, 'resources', 'app.asar'), version)
      fs.writeFileSync(path.join(folder, 'launch'), `#!/bin/sh\necho ${version} > "${root}/launched"\n`, {mode:0o755})
    }
    const target = path.join(root, 'Forge 3DS Converter-linux-x64'), staging = path.join(root, '.staging')
    make(target, 'old')
    make(path.join(staging, 'Forge 3DS Converter-linux-x64'), 'new')
    const staged = updater.findStaged(staging, 'launch')
    const script = path.join(root, 'update.sh'), temp = path.join(root, 'temp'), result = path.join(root, 'result.txt')
    fs.writeFileSync(script, updater.SHELL_HELPER)
    fs.mkdirSync(temp)
    // A stand-in for the app, orphaned so it is reaped when it exits (a zombie child would still answer kill -0).
    const pid = spawnSync('/bin/sh', ['-c', 'sleep 0.4 >/dev/null 2>&1 & echo $!']).stdout.toString().trim()
    const helper = spawnSync('/bin/sh', [script, pid, target, staged, 'launch', result, staging, temp])
    assert.equal(helper.status, 0, String(helper.stderr))
    for (let i = 0; i < 50 && !fs.existsSync(path.join(root, 'launched')); i++) await new Promise(r => setTimeout(r, 50))
    assert.equal(fs.readFileSync(path.join(target, 'resources', 'app.asar'), 'utf8'), 'new')
    assert.equal(fs.readFileSync(path.join(root, 'launched'), 'utf8').trim(), 'new')
    assert.ok(!fs.existsSync(staging) && !fs.existsSync(temp) && !fs.existsSync(result))
    assert.deepEqual(fs.readdirSync(root).filter(name => name.includes('.old-')), [])

    // A failed move keeps the old copy, writes the reason and relaunches it.
    fs.rmSync(path.join(root, 'launched'))
    fs.mkdirSync(staging)
    const failed = spawnSync('/bin/sh', [script, '999999', target, path.join(staging, 'missing'), 'launch', result, staging, temp])
    assert.equal(failed.status, 1)
    for (let i = 0; i < 50 && !fs.existsSync(path.join(root, 'launched')); i++) await new Promise(r => setTimeout(r, 50))
    assert.equal(fs.readFileSync(path.join(target, 'resources', 'app.asar'), 'utf8'), 'new')
    assert.match(fs.readFileSync(result, 'utf8'), /could not be moved/)
    assert.equal(fs.readFileSync(path.join(root, 'launched'), 'utf8').trim(), 'new')
  } finally {
    fs.rmSync(root, {recursive:true, force:true})
  }
})
