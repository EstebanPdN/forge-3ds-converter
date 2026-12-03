// Runs the WebAssembly model level-of-detail tools with Node's WASI. The
// converter starts it with the app's own Electron binary as Node
// (ELECTRON_RUN_AS_NODE=1), so no native helper is needed on any platform.
//
//   lod_runner.cjs build model_lod_build.wasm <zelda.twilight> <empty folder>
//       writes zelda.lod, report.json and build.log into the folder; prints
//       JSON progress lines (bytes of the disc read) and a final summary.
//   lod_runner.cjs check model_lod_check.wasm <zelda.lod>
//       prints the runtime reader's JSON verdict.
//
// The WebAssembly module sees only the disc's folder (read) and the output
// folder; its file names inside them are fixed.
'use strict'
// Node marks WASI experimental; the warning would only clutter the log.
process.removeAllListeners('warning')
const { WASI } = require('node:wasi')
const fs = require('node:fs')
const path = require('node:path')

function emit(event) {
  process.stdout.write(JSON.stringify(event) + '\n')
}

async function run(wasmPath, args, preopens, stdout, onRead) {
  const wasi = new WASI({version:'preview1', args, env:{}, preopens, stdout, stderr:stdout, returnOnExit:true})
  const imports = wasi.getImportObject()
  let memory
  if (onRead) {
    const system = imports.wasi_snapshot_preview1
    const read = system.fd_read
    system.fd_read = (fd, iovs, count, nread) => {
      const result = read(fd, iovs, count, nread)
      if (result === 0) onRead(new DataView(memory.buffer).getUint32(nread, true))
      return result
    }
  }
  const module = await WebAssembly.compile(fs.readFileSync(wasmPath))
  const instance = await WebAssembly.instantiate(module, imports)
  memory = instance.exports.memory
  return wasi.start(instance)
}

async function build(wasmPath, disc, folder) {
  const total = fs.statSync(disc).size
  const log = path.join(folder, 'build.log')
  const output = fs.openSync(log, 'wx')
  let done = 0, next = 0
  const started = Date.now()
  let code
  try {
    code = await run(wasmPath, ['model_lod_build', '--disc', '/disc/' + path.basename(disc), '--store', '/out/zelda.lod',
      '--report', '/out/report.json'], {'/disc':path.dirname(disc), '/out':folder}, output, bytes => {
      done += bytes
      if (done >= next) {
        emit({event:'progress', completed:Math.min(done, total), total})
        next = done + total / 100
      }
    })
  } finally {
    fs.closeSync(output)
  }
  const text = fs.readFileSync(log, 'utf8')
  if (code !== 0) {
    emit({event:'error', message:'Model level-of-detail builder stopped with code ' + code + ': ' + text.slice(-300)})
    return 1
  }
  const report = JSON.parse(fs.readFileSync(path.join(folder, 'report.json'), 'utf8'))
  emit({event:'complete', records:report.records, files:report.files, unreadable:report.unreadable,
    bytes:report.store_bytes, seconds:(Date.now() - started) / 1000, peakBytes:process.resourceUsage().maxRSS * 1024})
  return 0
}

async function check(wasmPath, store) {
  const folder = fs.mkdtempSync(path.join(path.dirname(store), '.lod-check-'))
  const log = path.join(folder, 'check.log')
  const output = fs.openSync(log, 'wx')
  let code
  try {
    code = await run(wasmPath, ['model_lod_check', '/store/' + path.basename(store)], {'/store':path.dirname(store)}, output)
  } finally {
    fs.closeSync(output)
  }
  const text = fs.readFileSync(log, 'utf8').trim()
  fs.rmSync(folder, {recursive:true, force:true})
  let verdict
  try { verdict = JSON.parse(text) } catch { verdict = {ok:false, error:text.slice(-300)} }
  emit({event:code === 0 && verdict.ok ? 'complete' : 'error', ...verdict, message:verdict.error})
  return code === 0 && verdict.ok ? 0 : 1
}

const [command, wasmPath, ...rest] = process.argv.slice(2)
const job = command === 'build' && rest.length === 2 ? build(wasmPath, ...rest)
  : command === 'check' && rest.length === 1 ? check(wasmPath, ...rest)
  : Promise.resolve(2)
job.then(code => { process.exitCode = code }, error => {
  emit({event:'error', message:String(error && error.message || error)})
  process.exitCode = 1
})
