const { app, BrowserWindow, dialog, ipcMain, Menu, shell } = require('electron')
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const { createInterface } = require('node:readline')

const ports = require('./ports.json')
const updater = require('./updater.cjs')
app.commandLine.appendSwitch('lang', 'en-US')
let window, running = false, resultPath
let updateCheck, updating = false, updateAbort, updateTask, updateStaged = false
const backend = path.join(process.resourcesPath, 'backend')
const python = path.join(backend, 'python', process.platform === 'win32' ? 'python.exe' : 'bin/python3')

function send(update) {
  window.webContents.send('status', update)
}

function readableError(detail, port) {
  if (/already exists|File exists|WinError (80|183)|appeared during/i.test(detail))
    return (detail.match(/already exists: (zelda\.lod)/)?.[1] || port.output) +
      ' already exists next to the input. Move it before trying again.'
  if (/Requires GameCube/i.test(detail)) return 'Use a USA or PAL GameCube ISO, revision 0.'
  if (/space left|disk full|WinError 112/i.test(detail)) return 'The drive is out of free space.'
  if (/Permission|Access is denied|read-only/i.test(detail)) return 'Check the folder’s read and write permissions.'
  if (/not found|No such file/i.test(detail)) return 'A required file could not be found.'
  if (/^\[(Errno|WinError)/.test(detail)) return 'The file could not be read or written. Check the drive and folder.'
  return detail.slice(0, 180)
}

function convert(id, source) {
  if (running || updating || !Object.hasOwn(ports, id)) return
  const port = ports[id]
  resultPath = undefined
  if (typeof source !== 'string' || !path.isAbsolute(source) ||
      !port.extensions.includes(path.extname(source).slice(1).toLowerCase())) {
    send({error:'Choose one file (' + port.extensions.map(ext => '.' + ext).join(', ') + ').'})
    return
  }
  running = true
  const output = path.join(path.dirname(source), port.output)
  send({phase:'Checking the input file', percent:0, name:path.basename(source)})
  const args = [path.join(backend, 'cartridge.py'), id, source, output]
  // The DuskLight level-of-detail builder runs on this Electron binary as Node.
  const child = spawn(python, ['-IB', ...args, '--progress-json'],
    {windowsHide:true, stdio:['ignore','pipe','pipe'], env:{...process.env, FORGE_NODE:process.execPath}})
  let failure = '', complete, packed = false, lastPercent = -1, lastLabel
  // DuskLight leaves the last fifth to zelda.lod.
  const phases = {
    inspect:[0,0,'Checking the disc index'], pack:[16,28,'Packing game data'],
    verify:[44,16,'Verifying the archive'], readback:[60,12,'Comparing the original files'],
    lod:[80,18,'Building model detail levels (zelda.lod)'], 'lod-check':[98,1,'Checking zelda.lod']
  }
  child.stderr.on('data', data => { failure = (failure + data).slice(-512) })
  child.once('error', error => { failure = error.message })
  createInterface({input:child.stdout}).on('line', line => {
    let event
    try { event = JSON.parse(line) } catch { return }
    if (event.event === 'complete') { complete = event; return }
    if (event.event === 'error') { failure = event.message; return }
    if (event.phase === 'pack') packed = true
    if (event.phase === 'cartridge') { send({phase:event.message, percent:event.completed}); return }
    const phase = event.phase === 'source-hash'
      ? (packed ? [72,8,'Checking the final ISO checksum'] : [0,16,'Reading the ISO'])
      : phases[event.phase]
    if (!phase) return
    const [base, width, label] = phase
    const percent = base + Math.floor(width * event.completed / Math.max(1,event.total))
    if (lastPercent === percent && lastLabel === label) return
    lastPercent = percent
    lastLabel = label
    send({phase:label, percent})
  })
  child.once('close', code => {
    running = false
    if (code === 0 && complete?.output === output) {
      resultPath = output
      send({done:true, bytes:complete.bytes, lod:complete.lod, lodError:complete.lod_error})
    } else send({error:readableError(failure || 'The conversion process stopped unexpectedly.', port)})
  })
}

app.whenReady().then(() => {
  Menu.setApplicationMenu(null)
  window = new BrowserWindow({width:530,height:480,useContentSize:true,resizable:false,
    maximizable:false,fullscreenable:false,backgroundColor:'#181915',title:'Forge Store · 3DS ROM Converter',
    icon:path.join(__dirname,'ui','icon.png'),
    webPreferences:{preload:path.join(__dirname,'preload.cjs'),sandbox:true,contextIsolation:true}})
  window.on('close', event => {
    if (running) { event.preventDefault(); send({closing:true}) }
    else if (updating && !updateStaged) {
      // Stop the download and remove the partial files before closing.
      event.preventDefault()
      updateAbort.abort()
      updateTask.catch(() => {}).finally(() => window.destroy())
    }
  })
  ipcMain.handle('ports', () => ports)
  ipcMain.handle('version', () => app.getVersion())
  ipcMain.handle('choose', async (_, id) => {
    if (running || updating || !Object.hasOwn(ports, id)) return
    const port = ports[id]
    const choice = await dialog.showOpenDialog(window,{properties:['openFile'],
      title:'Choose ' + port.name + ' game data', buttonLabel:'Open',
      filters:[{name:port.system + ' game image',extensions:port.extensions}]})
    if (!choice.canceled) convert(id, choice.filePaths[0])
  })
  ipcMain.on('drop', (_, id, file) => convert(id, file))
  ipcMain.on('reveal', () => { if (resultPath) shell.showItemInFolder(resultPath) })
  // Updates: checked once per launch; a failure left by the install helper is reported once.
  const failureFile = path.join(app.getPath('userData'), 'update-error.txt')
  updateCheck = updater.check(app.getVersion())
  ipcMain.handle('update-check', async () => {
    let failure
    try { failure = fs.readFileSync(failureFile, 'utf8').trim().slice(0, 300); fs.rmSync(failureFile) } catch {}
    const info = await updateCheck
    return {info:info && {current:info.current, latest:info.latest, notes:info.notes, size:info.asset?.size}, failure}
  })
  ipcMain.handle('update-install', async () => {
    const info = await updateCheck
    if (!info) return {error:'none'}
    if (running || updating) return {error:'busy'}
    updating = true
    updateAbort = new AbortController()
    updateTask = updater.install(info, {signal:updateAbort.signal, resultFile:failureFile, packaged:app.isPackaged,
      progress:update => { if (!window.isDestroyed()) window.webContents.send('update-progress', update) }})
    try {
      await updateTask
    } catch (error) {
      updating = false
      return {error:error.code || 'failed', detail:String(error.message).slice(0, 300)}
    }
    // The helper waits for this process to exit before swapping the files.
    updateStaged = true
    setTimeout(() => app.quit(), 600)
    return {ok:true}
  })
  window.webContents.on('will-navigate', event => event.preventDefault())
  window.webContents.setWindowOpenHandler(() => ({action:'deny'}))
  window.loadFile(path.join(__dirname,'ui','index.html'))
})
app.on('window-all-closed', () => app.quit())
