// Self-update from GitHub Releases. Pure helpers are exported for test_updater.cjs;
// the I/O half runs in the Electron main process only.
const { spawn, execFile } = require('node:child_process')
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { Readable } = require('node:stream')
const { pipeline } = require('node:stream/promises')

const REPO = 'EstebanPdN/forge-3ds-converter'
const LATEST = `https://api.github.com/repos/${REPO}/releases/latest`
const MANIFEST = 'Converter-SHA256SUMS.txt'
const DOWNLOAD_PATH = `/${REPO}/releases/download/`
const ASSET_HOSTS = new Set(['objects.githubusercontent.com', 'release-assets.githubusercontent.com'])
const MAX_BYTES = 1 << 30

// Error codes are translated by ui/update.js; `detail` is only shown as a fallback.
class UpdateError extends Error {
  constructor(code, detail) { super(detail || code); this.code = code }
}

// 'v1.4' → [1, 4, 0, pre]; null when it is not a version.
function parseVersion(text) {
  const match = /^[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?$/.exec(String(text ?? '').trim())
  return match && [Number(match[1]), Number(match[2] ?? 0), Number(match[3] ?? 0), match[4] ?? '']
}

// -1, 0 or 1 like a sort comparator; null if either side is not a version.
function compareVersions(a, b) {
  const x = parseVersion(a), y = parseVersion(b)
  if (!x || !y) return null
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] < y[i] ? -1 : 1
  if (x[3] === y[3]) return 0
  if (!x[3] || !y[3]) return x[3] ? -1 : 1   // a pre-release sorts before its release
  return x[3] < y[3] ? -1 : 1
}

// `sha256sum` format: "<64 hex>  <name>" (or " *<name>" for binary mode).
function parseManifest(text) {
  const sums = new Map()
  for (const line of String(text).split(/\r?\n/)) {
    if (!line.trim()) continue
    const match = /^([0-9a-fA-F]{64}) [ *](.+)$/.exec(line.trimEnd())
    if (!match) throw new UpdateError('manifest', 'Malformed checksum line')
    const [, hash, name] = match
    if (sums.has(name) && sums.get(name) !== hash.toLowerCase()) throw new UpdateError('manifest', 'Conflicting checksums for ' + name)
    sums.set(name, hash.toLowerCase())
  }
  return sums
}

function assetName(platform = process.platform, arch = process.arch) {
  return {
    'darwin-arm64': 'Forge-3DS-Converter-mac-arm64.zip',
    'darwin-x64': 'Forge-3DS-Converter-mac-intel.zip',
    'win32-x64': 'Forge-3DS-Converter-windows-x64.zip',
    'linux-x64': 'Forge-3DS-Converter-linux-x64.tar.gz'
  }[platform + '-' + arch] ?? null
}

// Only the GitHub API, this repository's release downloads and GitHub's asset CDN.
function allowedUrl(text) {
  let url
  try { url = new URL(text) } catch { return false }
  if (url.protocol !== 'https:' || url.username || url.password || url.port) return false
  if (url.hostname === 'api.github.com') return url.pathname === `/repos/${REPO}/releases/latest`
  if (url.hostname === 'github.com') return url.pathname.startsWith(DOWNLOAD_PATH)
  return ASSET_HOSTS.has(url.hostname)
}

// The release body's "Changelog" section if there is one, otherwise the whole body.
function releaseNotes(body) {
  const text = String(body ?? '').replace(/\r\n/g, '\n').trim()
  const lines = text.split('\n')
  const start = lines.findIndex(line => /^#{1,6}\s+(changelog|what.?s new|changes)\b/i.test(line))
  if (start < 0) return text.slice(0, 8000)
  const level = /^#+/.exec(lines[start])[0].length
  const end = lines.findIndex((line, i) => i > start && new RegExp(`^#{1,${level}}\\s`).test(line))
  return lines.slice(start + 1, end < 0 ? undefined : end).join('\n').trim().slice(0, 8000)
}

async function request(url, signal, accept) {
  for (let hop = 0; hop < 6; hop++) {
    if (!allowedUrl(url)) throw new UpdateError('blocked-url', url)
    const response = await fetch(url, {redirect:'manual', signal,
      headers:{'User-Agent':'Forge-3DS-Converter', Accept:accept}})
    if ([301, 302, 303, 307, 308].includes(response.status)) {
      await response.body?.cancel()
      url = new URL(response.headers.get('location') ?? '', url).href
      continue
    }
    if (!response.ok) {
      await response.body?.cancel()
      throw new UpdateError('http', 'HTTP ' + response.status)
    }
    return response
  }
  throw new UpdateError('http', 'Too many redirects')
}

// Resolves to update details, or null when up to date, offline or rate-limited.
async function check(current) {
  try {
    const response = await request(LATEST, AbortSignal.timeout(10000), 'application/vnd.github+json')
    const release = await response.json()
    if (release.draft || release.prerelease || compareVersions(release.tag_name, current) !== 1) return null
    const want = assetName()
    const asset = release.assets?.find(item => item.name === want)
    const manifest = release.assets?.find(item => item.name === MANIFEST)
    return {current, latest:String(release.tag_name), notes:releaseNotes(release.body),
      asset:asset && {name:asset.name, url:asset.browser_download_url, size:asset.size},
      manifest:manifest?.browser_download_url}
  } catch {
    return null
  }
}

async function download(url, file, signal, progress) {
  const response = await request(url, signal, 'application/octet-stream')
  const total = Number(response.headers.get('content-length')) || 0
  if (!response.body) throw new UpdateError('http', 'Empty download')
  if (total > MAX_BYTES) {
    await response.body.cancel()
    throw new UpdateError('http', 'Download too large')
  }
  const hash = crypto.createHash('sha256')
  let received = 0, last = 0
  async function* track(chunks) {
    for await (const chunk of chunks) {
      received += chunk.length
      if (received > MAX_BYTES) throw new UpdateError('http', 'Download too large')
      hash.update(chunk)
      yield chunk
      if (Date.now() - last > 80) { last = Date.now(); progress?.(received, total) }
    }
  }
  // An abort can reject pipeline while the asynchronous file open is still pending.
  // Let the descriptor close before the installer removes the temporary directory.
  const input = Readable.fromWeb(response.body, {signal})
  const output = fs.createWriteStream(file)
  const closed = new Promise(resolve => output.once('close', resolve))
  try {
    await pipeline(input, track, output, {signal})
  } finally {
    await closed
  }
  progress?.(received, total || received)
  return hash.digest('hex')
}

function run(file, args, options = {}) {
  return new Promise((resolve, reject) => execFile(file, args, {windowsHide:true, maxBuffer:1 << 20, ...options},
    (error, stdout) => error ? reject(error) : resolve(stdout)))
}

function extract(archive, folder) {
  if (process.platform === 'darwin') return run('/usr/bin/ditto', ['-x', '-k', archive, folder])
  if (process.platform === 'linux') return run('tar', ['-xzf', archive, '-C', folder])
  // Windows 10+ ships bsdtar, which reads zip; older systems fall back to PowerShell.
  const tar = path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'tar.exe')
  if (fs.existsSync(tar)) return run(tar, ['-xf', archive, '-C', folder])
  return run('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command',
    'Expand-Archive -LiteralPath $args[0] -DestinationPath $args[1] -Force', archive, folder])
}

// What gets replaced: the .app bundle on macOS, the extracted package folder elsewhere.
function installTarget(execPath = process.execPath, platform = process.platform) {
  const p = platform === 'win32' ? path.win32 : path.posix
  if (platform === 'darwin') {
    const bundle = p.resolve(execPath, '..', '..', '..')
    if (!bundle.endsWith('.app')) throw new UpdateError('package-layout', bundle)
    if (bundle.includes('/AppTranslocation/')) throw new UpdateError('translocated', bundle)
    return {target:bundle, launch:'open'}
  }
  return {target:p.dirname(execPath), launch:p.basename(execPath)}
}

function findStaged(folder, launch) {
  for (const entry of fs.readdirSync(folder, {withFileTypes:true})) {
    if (!entry.isDirectory()) continue
    const candidate = path.join(folder, entry.name)
    if (launch === 'open') {
      if (entry.name.endsWith('.app') && fs.existsSync(path.join(candidate, 'Contents', 'Info.plist'))) return candidate
    } else if (fs.existsSync(path.join(candidate, launch)) && fs.existsSync(path.join(candidate, 'resources', 'app.asar')))
      return candidate
  }
  throw new UpdateError('package-layout', 'The download does not contain the app')
}

// Runs after this process exits: swap the old copy for the new one, restore it on any failure, relaunch.
const SHELL_HELPER = `#!/bin/sh
pid=$1; target=$2; staged=$3; launch=$4; result=$5; staging=$6; temp=$7
relaunch() {
  if [ "$launch" = open ]; then /usr/bin/open "$target"
  else nohup "$target/$launch" >/dev/null 2>&1 & fi
}
fail() { printf '%s\\n' "$1" > "$result"; rm -rf "$staging" "$temp"; relaunch; exit 1; }
i=0
while kill -0 "$pid" 2>/dev/null; do
  i=$((i + 1)); [ "$i" -gt 600 ] && fail 'The app did not close.'; sleep 0.1
done
backup="$target.old-$$"
mv "$target" "$backup" || fail 'The old version could not be moved.'
if ! mv "$staged" "$target"; then mv "$backup" "$target"; fail 'The new version could not be moved into place.'; fi
rm -rf "$backup" "$staging" "$temp"
relaunch
`

const POWERSHELL_HELPER = `param([int]$ProcessId, [string]$Target, [string]$Staged, [string]$Launch, [string]$Result, [string]$Cleanup)
$exe = Join-Path $Target $Launch
function Fail($message) {
  Set-Content -LiteralPath $Result -Value $message
  Remove-Item -LiteralPath $Cleanup -Recurse -Force -ErrorAction SilentlyContinue
  Start-Process -FilePath $exe -WorkingDirectory $Target
  exit 1
}
try { Wait-Process -Id $ProcessId -Timeout 60 -ErrorAction Stop } catch [System.TimeoutException] { Fail 'The app did not close.' } catch {}
$backup = $Target + '.old-' + $PID
$moved = $false
for ($i = 0; $i -lt 60 -and -not $moved; $i++) {
  try { Move-Item -LiteralPath $Target -Destination $backup -ErrorAction Stop; $moved = $true } catch { Start-Sleep -Milliseconds 500 }
}
if (-not $moved) { Fail 'The old version could not be moved. Close every Forge 3DS Converter window and try again.' }
try { Move-Item -LiteralPath $Staged -Destination $Target -ErrorAction Stop }
catch { Move-Item -LiteralPath $backup -Destination $Target; Fail 'The new version could not be moved into place.' }
Start-Process -FilePath $exe -WorkingDirectory $Target
Remove-Item -LiteralPath $backup -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $Cleanup -Recurse -Force -ErrorAction SilentlyContinue
`

// Downloads, verifies and stages the update, then starts the detached helper.
// The caller quits the app once this resolves; on any error nothing has been changed.
async function install(info, {signal, progress, resultFile, packaged}) {
  if (!packaged) throw new UpdateError('not-packaged')
  if (!info?.asset) throw new UpdateError('no-asset', assetName() ?? process.platform + '-' + process.arch)
  if (!info.manifest) throw new UpdateError('no-manifest')
  const {target, launch} = installTarget()
  const parent = path.dirname(target)
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'forge-3ds-update-'))
  let staging
  try {
    try {
      staging = fs.mkdtempSync(path.join(parent, '.forge-3ds-update-'))
    } catch (error) {
      throw new UpdateError('not-writable', parent + ': ' + error.code)
    }
    progress({stage:'manifest'})
    const manifest = parseManifest(await (await request(info.manifest, signal, 'text/plain')).text())
    const expected = manifest.get(info.asset.name)
    if (!expected) throw new UpdateError('manifest', 'No checksum for ' + info.asset.name)
    const archive = path.join(temp, info.asset.name)
    const actual = await download(info.asset.url, archive, signal,
      (received, total) => progress({stage:'download', received, total:total || info.asset.size}))
    progress({stage:'verify'})
    if (actual !== expected) throw new UpdateError('checksum', actual)
    progress({stage:'extract'})
    try { await extract(archive, staging) } catch (error) { throw new UpdateError('extract', error.message) }
    fs.rmSync(archive, {force:true})
    const staged = findStaged(staging, launch)
    if (process.platform === 'darwin') {
      await run('/usr/bin/xattr', ['-dr', 'com.apple.quarantine', staged]).catch(() => {})
      try { await run('/usr/bin/codesign', ['--verify', '--deep', '--strict', staged]) }
      catch (error) { throw new UpdateError('extract', 'Code signature: ' + error.message) }
    }
    progress({stage:'install'})
    try { fs.rmSync(resultFile, {force:true}) } catch {}
    let child
    if (process.platform === 'win32') {
      const script = path.join(temp, 'update.ps1')
      fs.writeFileSync(script, POWERSHELL_HELPER)
      child = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
        '-File', script, String(process.pid), target, staged, launch, resultFile, staging],
        {detached:true, stdio:'ignore', windowsHide:true, cwd:temp})
    } else {
      const script = path.join(temp, 'update.sh')
      fs.writeFileSync(script, SHELL_HELPER, {mode:0o700})
      child = spawn('/bin/sh', [script, String(process.pid), target, staged, launch, resultFile, staging, temp],
        {detached:true, stdio:'ignore', cwd:os.tmpdir()})
    }
    await new Promise((resolve, reject) => {
      child.once('spawn', resolve)
      child.once('error', error => reject(new UpdateError('helper', error.message)))
    })
    child.unref()
  } catch (error) {
    if (staging) fs.rmSync(staging, {recursive:true, force:true})
    fs.rmSync(temp, {recursive:true, force:true})
    if (error instanceof UpdateError) throw error
    throw new UpdateError(signal?.aborted ? 'cancelled' : error instanceof TypeError ? 'network' : 'failed', error.message)
  }
}

module.exports = {UpdateError, parseVersion, compareVersions, parseManifest, assetName, allowedUrl, releaseNotes,
  installTarget, findStaged, request, download, extract, check, install, SHELL_HELPER, POWERSHELL_HELPER}
