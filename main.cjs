const { app, BrowserWindow, dialog, ipcMain, Menu, powerSaveBlocker, shell } = require('electron')
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')
const { createInterface } = require('node:readline')

const ports = require('./ports.json')
const updater = require('./updater.cjs')
app.commandLine.appendSwitch('lang', 'en-US')
let window, running = false, resultPath, stopFile
let updateCheck, updating = false, updateAbort, updateTask, updateStaged = false
const backend = path.join(process.resourcesPath, 'backend')
const python = path.join(backend, 'python', process.platform === 'win32' ? 'python.exe' : 'bin/python3')

// The resume folder and log belong to a single running instance.
if (!app.requestSingleInstanceLock()) app.exit(0)
app.on('second-instance', () => {
  if (window?.isMinimized()) window.restore()
  window?.focus()
})
const version = () => app.getVersion().replace(/^(\d+\.\d+)\.0$/, '$1')

function send(update) {
  window.webContents.send('status', update)
}

function readableError(detail, port) {
  if (/^inspect\d+:/.test(detail)) return 'A converted model failed verification. Please include the log in your bug report.'
  if (/already exists|File exists|WinError (80|183)|appeared during/i.test(detail))
    return port.output + ' already exists next to the input. Move it before trying again.'
  if (/space left|disk full|WinError 112/i.test(detail)) return 'The drive is out of free space.'
  if (/Permission|Access is denied|read-only/i.test(detail)) return 'Check the folder’s read and write permissions.'
  if (/not found|No such file/i.test(detail)) return 'A required file could not be found.'
  if (/^\[(Errno|WinError)/.test(detail)) return 'The file could not be read or written. Check the drive and folder.'
  return detail.slice(0, 200)
}

const isSave = (port, file) => Boolean(port.save?.includes(path.extname(file).slice(1).toLowerCase()))

// A save from the betas, or from the other edition of the game: twilight_save.py says where it goes.
function convertSave(id, source) {
  if (running || updating || !Object.hasOwn(ports, id)) return
  if (!isSave(ports[id], source)) {
    send({save:true, error:'Choose native-card0.bin, in 3ds/DuskLight/saves on your SD card, or a GCI file.'})
    return
  }
  running = true
  resultPath = undefined
  const child = spawn(python, ['-IB', path.join(backend, 'twilight_save.py'), source, '--progress-json'],
    {windowsHide:true, stdio:['ignore','pipe','pipe']})
  let output = '', failure = ''
  child.stdout.on('data', data => { output += data })
  child.stderr.on('data', data => { failure = (failure + data).slice(-512) })
  child.once('error', error => { failure = error.message })
  child.once('close', () => {
    running = false
    let event
    try { event = JSON.parse(output) } catch { event = {message:failure || 'The save could not be converted.'} }
    if (event.event === 'complete') {
      resultPath = event.output
      send({save:event, done:true})
    } else send({save:true, error:readableError(event.message, ports[id])})
  })
}

function convert(id, source, memory) {
  if (!['automatic', 'balanced', 'low', 'fast'].includes(memory)) memory = 'automatic'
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
  // Twilight Princess 3D goes on from what a stopped conversion left in its work folder.
  const work = path.join(app.getPath('userData'), 'zeldatp')
  const log = path.join(work, 'conversion.log')
  const child = spawn(python, ['-IB', ...args, '--progress-json'],
    {windowsHide:true, stdio:['ignore','pipe','pipe'], env:{...process.env, FORGE_MEMORY:memory, FORGE_WORK:work, FORGE_VERSION:version()}})
  const awake = powerSaveBlocker.start('prevent-app-suspension')
  let failure = '', complete, hasLog = false
  child.stderr.on('data', data => { failure = (failure + data).slice(-512) })
  child.once('error', error => { failure = error.message })
  createInterface({input:child.stdout}).on('line', line => {
    let event
    try { event = JSON.parse(line) } catch { return }
    if (event.event === 'complete') { complete = event; return }
    if (event.event === 'error') { failure = event.message; hasLog = event.hasLog; return }
    if (event.event === 'memory') {
      send({memory:event.message || '', workers:event.workers})
      return
    }
    if (event.phase === 'cartridge') {
      if (id === 'zeldatp' && event.completed >= 2 && event.completed < 99) stopFile = path.join(work, 'stop.request')
      else stopFile = undefined
      send({phase:event.message, percent:event.completed, stoppable:Boolean(stopFile)})
    }
  })
  child.once('close', code => {
    running = false
    stopFile = undefined
    powerSaveBlocker.stop(awake)
    if (code === 0 && complete?.output === output) {
      resultPath = output
      send({done:true, bytes:complete.bytes, region:complete.region})
    } else {
      if (id === 'zeldatp' && (hasLog || !failure) && fs.existsSync(log)) resultPath = log
      send({error:readableError(failure || 'The conversion process stopped unexpectedly.', port), log:Boolean(resultPath)})
    }
  })
}

app.whenReady().then(() => {
  Menu.setApplicationMenu(null)
  window = new BrowserWindow({width:752,height:534,useContentSize:true,resizable:false,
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
  ipcMain.handle('version', version)
  ipcMain.handle('choose', async (_, id, memory) => {
    if (running || updating || !Object.hasOwn(ports, id)) return
    const port = ports[id]
    const choice = await dialog.showOpenDialog(window,{properties:['openFile'],
      title:'Choose ' + port.name + ' game data', buttonLabel:'Open',
      filters:[{name:port.system + ' game image',extensions:port.extensions}]})
    if (!choice.canceled) convert(id, choice.filePaths[0], memory)
  })
  ipcMain.handle('save', async (_, id) => {
    if (running || updating || !Object.hasOwn(ports, id) || !ports[id].save) return
    const choice = await dialog.showOpenDialog(window,{properties:['openFile'], title:'Choose your save', buttonLabel:'Convert',
      message:'native-card0.bin, in 3ds/DuskLight/saves on your SD card', filters:[{name:'Save data',extensions:ports[id].save}]})
    if (!choice.canceled) convertSave(id, choice.filePaths[0])
  })
  ipcMain.on('drop', (_, id, file, memory) => {
    if (Object.hasOwn(ports, id) && isSave(ports[id], file)) convertSave(id, file)
    else convert(id, file, memory)
  })
  ipcMain.handle('stop-conversion', () => {
    if (!running || !stopFile) return false
    try {
      fs.writeFileSync(stopFile, '', {flag:'wx'})
      return true
    } catch (error) { return error.code === 'EEXIST' }
  })
  ipcMain.on('reveal', () => { if (resultPath) shell.showItemInFolder(resultPath) })
  // Updates: checked once per launch; a failure left by the install helper is reported once.
  const failureFile = path.join(app.getPath('userData'), 'update-error.txt')
  updateCheck = updater.check(version())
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
