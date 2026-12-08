// Update dialog. Every visible string is in STRINGS; {name} placeholders are filled by t().
(() => {
  const STRINGS = {
    badge: 'Update available',
    kicker: 'Forge 3DS Converter',
    title: 'A new update is available',
    versions: '{current} → {latest}',
    noNotes: 'This release has no notes.',
    update: 'Update',
    notNow: 'Not now',
    skippedTitle: 'Continue without updating?',
    skipped: 'If you don’t update, the files you extract here may not work with the latest versions of the ports.',
    continue: 'Continue',
    updateNow: 'Update now',
    installingTitle: 'Updating Forge 3DS Converter',
    cancel: 'Cancel',
    stages: {
      manifest: 'Getting the checksum list',
      download: 'Downloading {latest}',
      verify: 'Checking the SHA-256 checksum',
      extract: 'Unpacking the new version',
      install: 'Restarting to finish the update'
    },
    bytes: '{received} of {total} MB',
    failedTitle: 'The update could not be installed',
    failedKeep: 'You are still using {current}. Nothing was changed.',
    failedAfterRestart: 'The last update could not be installed, so the previous version was kept.',
    close: 'Close',
    retry: 'Try again',
    errors: {
      'not-packaged': 'Updates are only installed in the packaged app.',
      'no-asset': 'This release has no download for your computer.',
      'no-manifest': 'This release has no checksum list, so the download cannot be verified.',
      manifest: 'The release checksum list could not be read.',
      checksum: 'The download did not match its SHA-256 checksum.',
      network: 'The download failed. Check your internet connection.',
      http: 'GitHub refused the download. Try again later.',
      'blocked-url': 'The download pointed to an unexpected address.',
      extract: 'The download could not be unpacked.',
      'package-layout': 'The app’s folder layout was not recognised.',
      translocated: 'macOS is running this copy from a protected location. Move Forge 3DS Converter to another folder, such as Applications, open it again and update.',
      'not-writable': 'The app’s folder is not writable. Move Forge 3DS Converter to a folder you own and try again.',
      helper: 'The installer could not be started.',
      busy: 'Wait for the conversion to finish, then update.',
      cancelled: 'The update was cancelled.',
      none: 'No update is available.',
      failed: 'Something went wrong while preparing the update.'
    }
  }
  const t = (text, vars = {}) => text.replace(/\{(\w+)\}/g, (_, key) => vars[key] ?? '')

  const $ = id => document.getElementById(id)
  const modal = $('update'), sheet = modal.querySelector('.sheet'), badge = $('update-badge')
  const primary = $('update-primary'), secondary = $('update-secondary')
  const updater = window.converter.update
  let info, state, installing = false, returnFocus

  // A small Markdown subset (headings, lists, paragraphs, **bold**, `code`, [links]) built as text nodes.
  function inline(parent, text) {
    const pattern = /\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\([^)]*\)/g
    let at = 0
    for (const match of text.matchAll(pattern)) {
      parent.append(text.slice(at, match.index))
      const node = document.createElement(match[1] ? 'strong' : match[2] ? 'code' : 'span')
      node.textContent = match[1] ?? match[2] ?? match[3]
      parent.append(node)
      at = match.index + match[0].length
    }
    parent.append(text.slice(at))
  }
  function renderNotes(markdown) {
    const root = $('update-notes')
    root.replaceChildren()
    let list
    for (const raw of markdown.split('\n')) {
      const line = raw.trim()
      const heading = /^#{1,6}\s+(.*)/.exec(line), item = /^(?:[-*+]|\d+\.)\s+(.*)/.exec(line)
      if (!line) { list = undefined; continue }
      if (item) {
        list ??= root.appendChild(document.createElement('ul'))
        inline(list.appendChild(document.createElement('li')), item[1])
        continue
      }
      list = undefined
      inline(root.appendChild(document.createElement(heading ? 'h3' : 'p')), heading ? heading[1] : line)
    }
    if (!root.childElementCount) root.textContent = STRINGS.noNotes
  }

  const label = version => /^v/i.test(version) ? version : 'v' + version
  const versions = () => ({current:label(info.current), latest:label(info.latest)})

  function show(next, {message, detail} = {}) {
    state = next
    modal.dataset.state = next === 'skipped' ? 'warning' : next === 'failed' ? 'error' : 'info'
    const vars = info ? versions() : {}
    $('update-kicker').textContent = STRINGS.kicker
    $('update-title').textContent = {offer:STRINGS.title, skipped:STRINGS.skippedTitle,
      installing:STRINGS.installingTitle, failed:STRINGS.failedTitle}[next]
    $('update-versions').textContent = info ? t(STRINGS.versions, vars) : ''
    $('update-versions').hidden = !info || next === 'failed'
    $('update-notes').hidden = next !== 'offer'
    $('update-progress').hidden = next !== 'installing'
    const text = next === 'skipped' ? STRINGS.skipped : next === 'failed' ? message : ''
    $('update-message').hidden = !text
    $('update-message').textContent = text
    if (detail) $('update-message').title = detail
    else $('update-message').removeAttribute('title')
    primary.hidden = next === 'installing'
    secondary.hidden = next === 'installing'
    primary.textContent = {offer:STRINGS.update, skipped:STRINGS.updateNow, failed:info ? STRINGS.retry : STRINGS.close}[next] ?? ''
    secondary.textContent = {offer:STRINGS.notNow, skipped:STRINGS.continue, failed:STRINGS.close}[next] ?? ''
    secondary.hidden ||= next === 'failed' && !info
    motion.stagger(sheet.querySelectorAll('.sheet-head, .versions:not([hidden]), .notes:not([hidden]),' +
      ' .message:not([hidden]), .update-progress:not([hidden]), .sheet-actions'), {start:60, delay:45, from:'translateY(8px)'})
    if (next === 'offer') motion.stagger($('update-notes').children, {start:200, delay:35, from:'translateX(-8px)'})
    if (next === 'skipped' || next === 'failed') motion.shake(sheet.querySelector('.sheet-icon'))
    ;(primary.hidden ? sheet : primary).focus?.()
  }

  function open(next, options) {
    if (modal.hidden) {
      returnFocus = document.activeElement
      modal.hidden = false
      document.body.classList.add('modal-open')
      for (const node of [document.querySelector('header'), document.querySelector('main')]) node.inert = true
      motion.play(modal, [{opacity:0}, {opacity:1}], {duration:220, easing:'ease-out'})
      motion.play(sheet, [{opacity:0, transform:'translateY(18px) scale(.94)'}, {opacity:1, transform:'none'}],
        {duration:420, easing:motion.spring})
    }
    show(next, options)
  }

  async function close() {
    if (installing) return
    const out = motion.play(sheet, [{opacity:1, transform:'none'}, {opacity:0, transform:'translateY(10px) scale(.97)'}],
      {duration:170, easing:'ease-in', fill:'forwards'})
    const fade = motion.play(modal, [{opacity:1}, {opacity:0}], {duration:200, easing:'ease-in', fill:'forwards'})
    await Promise.all([motion.done(out), motion.done(fade)])
    modal.hidden = true
    out?.cancel(); fade?.cancel()
    document.body.classList.remove('modal-open')
    for (const node of [document.querySelector('header'), document.querySelector('main')]) node.inert = false
    if (info) showBadge()
    returnFocus?.focus?.()
  }

  function showBadge() {
    if (!badge.hidden) return
    $('update-badge-text').textContent = STRINGS.badge
    badge.title = t(STRINGS.versions, versions())
    badge.hidden = false
    motion.pop(badge)
  }

  function setProgress(percent) {
    $('update-bar').style.setProperty('--p', percent / 100)
    $('update-bar').setAttribute('aria-valuenow', Math.round(percent))
  }

  async function install() {
    if (document.body.classList.contains('busy')) { open('failed', {message:STRINGS.errors.busy}); return }
    installing = true
    open('installing')
    setProgress(0)
    $('update-value').textContent = ''
    const result = await updater.install()
    if (result?.ok) return   // the app quits and the helper relaunches the new version
    installing = false
    open('failed', {message:(STRINGS.errors[result?.error] ?? STRINGS.errors.failed) + ' ' +
      t(STRINGS.failedKeep, versions()), detail:result?.detail})
  }

  updater.onProgress(update => {
    if (state !== 'installing') return
    motion.text($('update-stage'), t(STRINGS.stages[update.stage] ?? '', versions()))
    if (update.stage === 'download') {
      const mb = bytes => (bytes / 1048576).toFixed(1)
      const percent = update.total ? update.received / update.total * 100 : 0
      setProgress(Math.min(100, percent))
      $('update-value').textContent = t(STRINGS.bytes, {received:mb(update.received), total:mb(update.total)})
    } else if (update.stage !== 'manifest') {
      setProgress(100)
      $('update-value').textContent = ''
    }
  })

  primary.onclick = () => {
    if (state === 'failed' && !info) close()
    else install()
  }
  secondary.onclick = () => {
    if (state === 'offer') show('skipped')
    else close()
  }
  badge.onclick = () => { if (info) open('offer') }
  modal.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !installing) {
      event.preventDefault()
      if (state === 'offer') show('skipped')
      else close()
    }
    // Keep Tab inside the dialog.
    if (event.key === 'Tab') {
      const focusable = [...sheet.querySelectorAll('button:not([hidden]), [tabindex="0"]:not([hidden])')]
      if (!focusable.length) return
      const first = focusable[0], last = focusable.at(-1)
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
    }
  })

  updater.check().then(result => {
    info = result?.info ?? undefined
    if (info) renderNotes(info.notes || '')
    if (result?.failure) open('failed', {message:STRINGS.failedAfterRestart, detail:result.failure})
    else if (info && !document.body.classList.contains('busy')) setTimeout(() => open('offer'), 650)
    else if (info) showBadge()
  }, () => {})
})()
