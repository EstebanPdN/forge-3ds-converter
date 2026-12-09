// Motion helpers: Web Animations on transform and opacity only, all skipped under prefers-reduced-motion.
const motion = (() => {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)')
  const ease = 'cubic-bezier(.2,.8,.2,1)', spring = 'cubic-bezier(.34,1.56,.64,1)'
  const calm = () => reduced.matches

  function play(node, frames, options) {
    if (calm() || !node?.animate) return null
    return node.animate(frames, {easing:ease, ...options})
  }
  const done = animation => animation ? animation.finished.then(() => true, () => false) : Promise.resolve(true)

  // Screen change: the old section slides out, the new one slides in from the other side.
  let swapToken = 0
  // onShow runs in the frame the new section appears, so its children animate together with it.
  async function swap(from, to, direction = 1, onShow) {
    const token = ++swapToken
    const out = play(from, [{opacity:1, transform:'none'}, {opacity:0, transform:`translateX(${-18 * direction}px)`}],
      {duration:140, easing:'ease-in', fill:'forwards'})
    await done(out)
    if (token !== swapToken) return false
    from.hidden = true
    out?.cancel()
    to.hidden = false
    onShow?.()
    await done(play(to, [{opacity:0, transform:`translateX(${24 * direction}px)`}, {opacity:1, transform:'none'}],
      {duration:320}))
    return token === swapToken
  }

  function stagger(nodes, {delay = 60, start = 40, from = 'translateY(14px) scale(.94)'} = {}) {
    Array.from(nodes).forEach((node, i) => play(node, [{opacity:0, transform:from}, {opacity:1, transform:'none'}],
      {duration:480, delay:start + i * delay, easing:spring, fill:'backwards'}))
  }

  // Replaces text with a short slide-up fade; unchanged text is left alone.
  function text(node, value) {
    value = String(value ?? '')
    if (node.textContent === value) return
    node.textContent = value
    if (value) play(node, [{opacity:0, transform:'translateY(7px)'}, {opacity:1, transform:'none'}], {duration:260})
  }

  // Counts a number up (or down) to its new value.
  function count(node, to, suffix = '%') {
    cancelAnimationFrame(node.counter)
    const from = Number.parseFloat(node.textContent) || 0
    if (calm() || from === to) { node.textContent = to + suffix; return }
    const begin = performance.now()
    const step = now => {
      const t = Math.min(1, (now - begin) / 420)
      node.textContent = Math.round(from + (to - from) * (1 - (1 - t) ** 3)) + suffix
      if (t < 1) node.counter = requestAnimationFrame(step)
    }
    node.counter = requestAnimationFrame(step)
  }

  const shake = node => play(node, [0, -9, 8, -6, 4, -2, 0].map(x => ({transform:`translateX(${x}px)`})),
    {duration:460, easing:'ease-out'})
  const pop = node => play(node, [{opacity:0, transform:'scale(.6)'}, {opacity:1, transform:'none'}],
    {duration:480, easing:spring})

  // Cross-fades an <img> to a new source by fading a copy of the old frame out on top.
  function crossfade(img, src) {
    if (img.getAttribute('src') === src) return
    if (!calm() && img.complete && img.naturalWidth) {
      const ghost = img.cloneNode()
      ghost.removeAttribute('id')
      ghost.setAttribute('aria-hidden', 'true')
      img.after(ghost)
      done(play(ghost, [{opacity:1}, {opacity:0}], {duration:420, fill:'forwards'})).then(() => ghost.remove())
    }
    img.src = src
  }

  // The check mark draws its ring, then its tick.
  function tick(svg) {
    play(svg, [{transform:'scale(.4)', opacity:0}, {transform:'none', opacity:1}], {duration:500, easing:spring})
    play(svg.querySelector('circle'), [{strokeDashoffset:63}, {strokeDashoffset:0}], {duration:520, fill:'backwards'})
    play(svg.querySelector('path'), [{strokeDashoffset:16}, {strokeDashoffset:0}],
      {duration:320, delay:380, fill:'backwards'})
  }

  // A one-second confetti burst on a full-window canvas from the centre of `origin`.
  function confetti(canvas, origin) {
    if (calm()) return
    const ratio = devicePixelRatio || 1, width = innerWidth, height = innerHeight
    canvas.width = width * ratio
    canvas.height = height * ratio
    canvas.hidden = false
    const context = canvas.getContext('2d')
    context.scale(ratio, ratio)
    const box = origin.getBoundingClientRect()
    const accent = getComputedStyle(document.body).getPropertyValue('--accent').trim() || '#f2cb89'
    const colors = [accent, accent, '#ffffff', '#ff5d5c', '#7fd8a6', '#79b8ff', '#ffd76e']
    const pieces = Array.from({length:120}, () => {
      const angle = -Math.PI / 2 + (Math.random() - .5) * 2.3, speed = 4 + Math.random() * 7.5
      return {x:box.left + box.width / 2 + (Math.random() - .5) * box.width * .5, y:box.top + box.height * .45,
        vx:Math.cos(angle) * speed, vy:Math.sin(angle) * speed, spin:(Math.random() - .5) * .4,
        turn:Math.random() * 6.3, w:4 + Math.random() * 5, h:6 + Math.random() * 6,
        color:colors[Math.random() * colors.length | 0]}
    })
    const begin = performance.now()
    const frame = now => {
      const age = now - begin
      context.clearRect(0, 0, width, height)
      context.globalAlpha = Math.max(0, 1 - Math.max(0, age - 900) / 700)
      for (const p of pieces) {
        p.vy += .22; p.vx *= .985; p.vy *= .985
        p.x += p.vx; p.y += p.vy; p.turn += p.spin
        context.save()
        context.translate(p.x, p.y)
        context.rotate(p.turn)
        context.scale(1, Math.cos(p.turn * 2))
        context.fillStyle = p.color
        context.fillRect(-p.w / 2, -p.h / 2, p.w, p.h)
        context.restore()
      }
      if (age < 1600) requestAnimationFrame(frame)
      else { context.clearRect(0, 0, width, height); canvas.hidden = true }
    }
    requestAnimationFrame(frame)
  }

  return {calm, play, done, swap, stagger, text, count, shake, pop, crossfade, tick, confetti, ease, spring}
})()
