const el = id => document.getElementById(id)
const api = window.converter
let ports, selected, busy = false, done = false

function preview(id) {
  const port = ports[id]
  if (document.body.dataset.port !== id) {
    document.body.dataset.port = id
    motion.crossfade(el('art'), port.art)
    if (el('logo').getAttribute('src') !== port.logo) {
      el('logo').src = port.logo
      motion.play(el('logo'), [{opacity:0, transform:'translateY(10px) scale(.96)'}, {opacity:1, transform:'none'}],
        {duration:380, easing:motion.spring})
    }
    el('logo').alt = port.name
    motion.text(el('route'), port.system + ' → Nintendo 3DS')
  }
  for (const tile of el('games').children) tile.classList.toggle('active', tile.dataset.id === id)
}

function setBar(bar, percent) {
  bar.style.setProperty('--p', Math.max(0, Math.min(100, percent)) / 100)
  bar.setAttribute('aria-valuenow', percent)
}

function setZone(state) {
  for (const name of ['error', 'done']) el('zone').classList.toggle(name, state === name)
}

const memory = el('memory')
const advice = {
  automatic: 'Adjusts to available RAM. Low memory can slow conversion.',
  low: 'One worker uses less RAM. Conversion will take longer.',
  balanced: 'Up to four workers, leaving resources for other apps.',
  fast: 'Uses more CPU and RAM when available.'
}
const advise = () => { el('advice').textContent = advice[memory.value] }
memory.onchange = advise
function openPort(id) {

  if (busy) return
  selected = id
  done = false
  preview(id)
  const port = ports[id]
  el('settings').hidden = !['zeldatp','windwaker'].includes(id)
  memory.disabled = false
  advise()
  el('show-log').hidden = true
  el('format').textContent = port.input + ' TO 3DS GAME DATA'
  el('heading').textContent = 'Drop your ' + port.input + ' here'
  el('tick').toggleAttribute('hidden', true)
  el('note').textContent = port.support
  el('choose').textContent = 'Choose ' + port.input
  el('choose').hidden = false
  el('save').hidden = !port.save
  el('status').textContent = port.hint || 'Saved beside your input file'
  el('value').textContent = port.output
  el('bar').hidden = true
  el('bar').classList.remove('live', 'complete')
  setBar(el('bar'), 0)
  setZone()
  // The drop zone and status rise in with the section, once; starting them after the slide made them blink.
  motion.swap(el('library'), el('detail'), 1,
    () => motion.stagger([el('zone'), el('zone').nextElementSibling], {delay:70, start:90, from:'translateY(10px)'})
  ).then(shown => { if (shown) el('choose').focus({preventScroll:true}) })
}

const listed = numbers => (numbers.length > 1 ? 'Quest logs ' : 'Quest log ') + numbers.join(' and ')

function saveNote(save, port) {
  if (!save.on_card) return 'Copy the EUR and USA folders to SD:' + port.sd + ' in place of the save that is there.'
  return 'It is on your SD card, for the USA and the European disc.' +
    (save.kept ? ' The save that was there is kept, with old_ before its name.' : '') + ' Put the card back and play.'
}

function saveStatus(save) {
  if (save.lost.length) return listed(save.lost) + ' could not be recovered'
  if (save.repaired.length) return listed(save.repaired) + ' repaired'
  return save.players.join(', ') + ' · The original was not changed'
}

api.version().then(version => { el('edition').textContent = 'Converter v' + version })
api.ports().then(data => {
  ports = data
  for (const [id, port] of Object.entries(ports)) {
    const tile = document.createElement('button')
    const icon = document.createElement('img'), name = document.createElement('b'), system = document.createElement('span')
    tile.className = 'tile'
    tile.dataset.id = id
    icon.src = 'art/' + id + '.webp'
    icon.alt = ''
    name.textContent = port.name
    system.textContent = port.system
    tile.append(icon, name, system)
    // Hover previews only on the library screen; tiles still pass under the cursor while sliding away.
    tile.onpointerenter = tile.onfocus = () => { if (!selected) preview(id) }
    tile.onclick = () => openPort(id)
    el('games').append(tile)
  }
  document.body.dataset.port = ''
  preview(Object.keys(ports)[0])
  motion.stagger(el('games').children, {start:180, delay:75})
})

el('back').onclick = () => {
  if (busy) return
  const id = selected
  selected = undefined
  motion.swap(el('detail'), el('library'), -1).then(shown => {
    if (!shown) return
    el('games').querySelector('[data-id="' + id + '"]').focus()
  })
  motion.stagger(el('games').children, {start:150, delay:55, from:'translateX(-12px) scale(.97)'})
}
el('stop').onclick = async () => {
  el('stop').disabled = true
  el('stop').textContent = 'Stopping…'
  if (!await api.stop() && busy) {
    el('stop').disabled = false
    el('stop').textContent = 'Try stopping again'
  }
}
el('show-log').onclick = () => api.reveal()
el('save').onclick = () => api.save(selected)
el('choose').onclick = () => { if (done) api.reveal(); else api.choose(selected, memory.value) }

// Drag-over glow: dragleave also fires between child elements, so leaving is confirmed after a short delay.
let leaveTimer
function dragOver(on) {
  clearTimeout(leaveTimer)
  if (on) el('zone').classList.add('over')
  else leaveTimer = setTimeout(() => el('zone').classList.remove('over'), 90)
}
for (const type of ['dragenter','dragover','dragleave','drop']) {
  window.addEventListener(type, event => {
    event.preventDefault()
    if (busy || !selected || document.body.classList.contains('modal-open')) return
    dragOver(type === 'dragenter' || type === 'dragover')
    if (type === 'drop') {
      clearTimeout(leaveTimer)
      el('zone').classList.remove('over')
      api.drop(selected, event.dataTransfer.files.length === 1 ? event.dataTransfer.files[0] : null, memory.value)
    }
  })
}

api.onStatus(event => {
  if (!selected) return
  if ('memory' in event) {
    el('advice').textContent = event.memory || advice[memory.value]
    return
  }
  if (event.closing) { motion.text(el('note'), 'You can close this window when conversion finishes.'); return }
  const port = ports[selected]
  const stopped = event.error?.startsWith('Conversion paused.')
  el('show-log').hidden = stopped || !event.log
  const started = !busy
  busy = !event.error && !event.done
  done = Boolean(event.done)
  document.body.classList.toggle('busy', busy)
  memory.disabled = busy
  if (!busy || started) advise()
  el('back').disabled = busy
  el('stop').hidden = !busy || !event.stoppable
  if (started) {
    el('stop').disabled = false
    el('stop').textContent = 'Stop and resume later'
  }
  el('choose').hidden = busy
  el('save').hidden = busy || !port.save
  el('bar').hidden = !busy && !done
  el('bar').classList.toggle('live', busy)
  if (busy) {
    if (started) {
      setZone()
      el('tick').toggleAttribute('hidden', true)
      el('bar').classList.remove('complete')
      motion.play(el('bar'), [{opacity:0, transform:'scaleX(.6)'}, {opacity:1, transform:'none'}], {duration:360})
    }
    motion.text(el('heading'), 'Preparing your game')
    if (event.name) motion.text(el('note'), event.name)
    motion.text(el('status'), event.phase)
    motion.count(el('value'), event.percent)
    setBar(el('bar'), event.percent)
  } else {
    motion.text(el('heading'), done ? event.save ? 'Your save is ready' : 'Ready for your SD card' : event.save ? 'Check your save' : stopped ? 'Conversion paused' : event.log ? 'Conversion stopped' : 'Check your input')
    motion.text(el('note'), done ? event.save ? saveNote(event.save, port) : 'Copy ' + port.output + ' to SD:' + port.sd + ' ' + (port.extra || '') : event.error)
    motion.text(el('status'), done ? event.save ? saveStatus(event.save) : 'Game data verified' + (event.region ? ' · ' + event.region + (selected === 'windwaker' ? ' build required' : '') : '') : event.save ? 'The save you chose was not changed' : stopped ? 'Your progress has been saved.' : event.log ? 'You can share the log for help.' : port.support)
    if (done) motion.count(el('value'), 100)
    else el('value').textContent = ''
    el('choose').textContent = done ? 'Show in folder' : 'Choose ' + port.input
    setBar(el('bar'), done ? 100 : 0)
    setZone(done ? 'done' : stopped ? '' : 'error')
    el('tick').toggleAttribute('hidden', !done)
    if (done) {
      el('bar').classList.add('complete')
      motion.tick(el('tick'))
      motion.pop(el('choose'))
      motion.confetti(el('confetti'), el('zone'))
    } else if (!stopped) motion.shake(el('zone'))
  }
})
