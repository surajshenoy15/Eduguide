// Micro-interactions shared by every page: route transitions, top progress bar,
// cursor follower, scroll reveal, button ripples, count-up numbers and the brand loader.
import React, {useEffect, useRef, useState} from 'react'
import {useLocation} from 'react-router-dom'
import {GraduationCap} from 'lucide-react'
import {onNetworkActivity} from '../lib/api'

const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

export function BrandLoader({label, small = false}) {
  return <span className={'ds-loader' + (small ? ' sm' : '')} role="status" aria-label={label || 'Loading'}>
    <svg className="ds-loader-ring" viewBox="0 0 52 52" aria-hidden="true"><circle cx="26" cy="26" r="23"/></svg>
    {!small && <span className="ds-loader-mark"><GraduationCap size={18} strokeWidth={2.2}/></span>}
  </span>
}

/** Full-screen brand splash shown until `ready`, then fades out. */
export function Splash({ready, label = 'Loading Namma College'}) {
  const [gone, setGone] = useState(false)
  useEffect(() => { if (ready) { const t = setTimeout(() => setGone(true), 420); return () => clearTimeout(t) } }, [ready])
  if (gone) return null
  return <div className={'ds-splash' + (ready ? ' done' : '')} aria-hidden={ready}>
    <div className="ds-splash-inner"><BrandLoader/><span>{label}<span className="dots"/></span></div>
  </div>
}

/** Thin gradient bar at the top during route changes and API calls. */
export function TopProgress() {
  const location = useLocation()
  const [state, setState] = useState({active: false, p: 0})
  const pending = useRef(0)
  const timer = useRef()

  const start = () => {
    clearInterval(timer.current)
    setState({active: true, p: .12})
    timer.current = setInterval(() => setState(s => ({active: true, p: Math.min(.9, s.p + (1 - s.p) * .12)})), 220)
  }
  const done = () => {
    clearInterval(timer.current)
    setState({active: true, p: 1})
    timer.current = setTimeout(() => setState({active: false, p: 0}), 320)
  }

  useEffect(() => onNetworkActivity(delta => {
    pending.current = Math.max(0, pending.current + delta)
    if (delta > 0 && pending.current === 1) start()
    if (pending.current === 0) done()
  }), [])
  useEffect(() => { start(); const t = setTimeout(() => { if (!pending.current) done() }, 260); return () => clearTimeout(t) }, [location.pathname])
  useEffect(() => () => clearInterval(timer.current), [])

  return <div className={'ds-progress' + (state.active ? ' active' : '')} aria-hidden="true"><span style={{'--p': state.p}}/></div>
}

/** Re-mounts children with an enter animation on every route change. */
export function RouteTransition({children}) {
  const {pathname} = useLocation()
  useEffect(() => { window.scrollTo({top: 0, behavior: 'instant'}) }, [pathname])
  return <div key={pathname} className="ds-route">{children}</div>
}

const INTERACTIVE = 'a,button,[role="button"],select,summary,label,.btn,.eg-location-chip,.segmented button'
const TEXTUAL = 'input:not([type="checkbox"]):not([type="radio"]),textarea,[contenteditable="true"]'

/** A soft ring that trails the pointer and reacts to links, buttons and text fields. */
export function CursorFollower() {
  const ref = useRef()
  useEffect(() => {
    if (reducedMotion() || !window.matchMedia?.('(hover: hover) and (pointer: fine)').matches) return
    const el = ref.current
    let x = -100, y = -100, cx = -100, cy = -100, frame
    const loop = () => {
      cx += (x - cx) * .22; cy += (y - cy) * .22
      el.style.transform = `translate3d(${cx}px, ${cy}px, 0)`
      frame = requestAnimationFrame(loop)
    }
    const move = e => {
      x = e.clientX; y = e.clientY
      el.classList.add('visible')
      const target = e.target instanceof Element ? e.target : null
      el.classList.toggle('text', !!target?.closest(TEXTUAL))
      el.classList.toggle('hover', !!target?.closest(INTERACTIVE) && !target?.closest(TEXTUAL))
    }
    const down = () => el.classList.add('down')
    const up = () => el.classList.remove('down')
    const leave = () => el.classList.remove('visible')
    window.addEventListener('pointermove', move, {passive: true})
    window.addEventListener('pointerdown', down)
    window.addEventListener('pointerup', up)
    document.addEventListener('pointerleave', leave)
    frame = requestAnimationFrame(loop)
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerdown', down)
      window.removeEventListener('pointerup', up)
      document.removeEventListener('pointerleave', leave)
    }
  }, [])
  return <div ref={ref} className="ds-cursor" aria-hidden="true"/>
}

const REVEAL = ['.eg-section-head', '.eg-product-card', '.eg-how-card', '.eg-trust-item', '.eg-stat', '.eg-cta',
  '.eg-feature', '.career-result-card', '.eg-evidence-card', '.side-module', '.ac-reveal'].join(',')

/** Fades sections in as they scroll into view, plus click ripples on buttons. */
export function useInteractions() {
  const {pathname} = useLocation()
  useEffect(() => {
    if (reducedMotion() || !('IntersectionObserver' in window)) return
    const io = new IntersectionObserver(entries => entries.forEach(entry => {
      if (entry.isIntersecting) { entry.target.classList.add('ds-visible'); io.unobserve(entry.target) }
    }), {rootMargin: '0px 0px -8% 0px', threshold: .06})
    const scan = () => document.querySelectorAll(REVEAL).forEach((el, i) => {
      if (el.dataset.dsReveal) return
      el.dataset.dsReveal = '1'
      el.classList.add('ds-reveal')
      el.style.transitionDelay = `${Math.min(i % 6, 5) * 60}ms`
      io.observe(el)
    })
    scan()
    const mo = new MutationObserver(() => scan())
    mo.observe(document.body, {childList: true, subtree: true})
    return () => { io.disconnect(); mo.disconnect() }
  }, [pathname])

  useEffect(() => {
    if (reducedMotion()) return
    const ripple = e => {
      const btn = e.target instanceof Element && e.target.closest('.btn')
      if (!btn || btn.disabled) return
      const rect = btn.getBoundingClientRect()
      const size = Math.max(rect.width, rect.height) * 2
      const span = document.createElement('span')
      span.className = 'ds-ripple'
      span.style.cssText = `width:${size}px;height:${size}px;left:${e.clientX - rect.left - size / 2}px;top:${e.clientY - rect.top - size / 2}px`
      btn.appendChild(span)
      setTimeout(() => span.remove(), 560)
    }
    document.addEventListener('pointerdown', ripple)
    return () => document.removeEventListener('pointerdown', ripple)
  }, [])
}

/** Animates a number up from zero when it first renders. */
export function CountUp({value, format = v => Math.round(v).toLocaleString('en-IN'), duration = 900}) {
  const [shown, setShown] = useState(0)
  const target = Number(value) || 0
  useEffect(() => {
    if (reducedMotion()) { setShown(target); return }
    let frame, start
    const tick = t => {
      start ??= t
      const k = Math.min(1, (t - start) / duration)
      setShown(target * (1 - Math.pow(1 - k, 3)))
      if (k < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [target, duration])
  return <>{format(shown)}</>
}
