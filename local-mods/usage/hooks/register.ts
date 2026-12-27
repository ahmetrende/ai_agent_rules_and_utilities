import type { EngineInterface, Register, Timer } from 'claude-code'

// G04 trial. The engine pushes the plan usage to session.measure after each main-thread
// turn and when a rate-limit window moves a whole point. This mod writes it where a
// command hook can read it, in the shape of usage-limit.sh's own usage.json:
//   <config>/usage-feed/feed-<org>_<account>.json      the latest reading
//   <config>/usage-feed/history-<org>_<account>.jsonl  the last HISTORY_MAX readings
//   <config>/usage-feed/week-<org>_<account>.jsonl     hourly points of the weekly window
// It also keeps both in $.store ("last", "history") and logs a debug line when
// a window moved. It changes no hook, no setting and no tool call.
//
// Two sessions of one account write the same feed file. Before it writes, the mod reads the
// file and merges per window kind: a later resetsAt wins. Inside the same window the newer
// figures win when the two are more than DROP_POINTS apart, else the higher ones. "ts" is the
// time of the write (the heartbeat); "mts" is the time the figures were measured. The history
// file is read back from disk, so it keeps the readings of all sessions.
//
// Until 2026-12-25 a percent never went down inside a window. That day the weekly count was
// set back from 61 % to 4 % with the same resetsAt: the file kept 61 %, and usage-limit.sh
// would have stopped sessions for a limit that was not near. A session.measure is no proof of
// new figures (it also comes when only the context or the prompt cache changed), so the time
// of the figures is the last session.measure whose "changed" names rateLimits.
//
// B16: each write also puts <config>/usage-feed/context-<session id>.json with the context
// window size of the session, which only the engine knows (for hooks/context-pressure.sh).
//
// session.measure fires at the first reading, at the end of a main-thread turn and when a
// window moves a whole point, not after every API response (measured: 2 events in a
// 30-second turn with 4 responses). So a long tool loop leaves the file's ts old although
// the figures are current. After a tool call the mod writes the reading again when the
// last write is HEARTBEAT_S or more ago: a hook can then read an old ts as "no mod here".
//
// $.session.usage() answers the figures of the session's last API response. At the start
// of a turn after an idle time they are old, and the first tool calls of the turn run
// before the new response's figures are in (measured 2026-10-27: a heartbeat wrote 13 %
// two seconds before session.measure brought 17 %, while another session had written
// 16 %). So the heartbeat writes only after a session.measure in the current turn, and a
// reload writes nothing: the figures are trusted again at the next session.measure.
//
// Status line: "5h 6% (02:47) · W 45%" since 2026-12-15 (before: "5-hour limit 6% (02:47), Weekly
// 45%"). The app's composer bar got folder, host and branch chips, and the long line was cut after
// "5-hour limit 4..." in SSH sessions; the user chose the short form, with no window of one model
// (for example seven_day_fable). The files keep every window. No "plan:" prefix since
// 2026-12-14: the app already writes the mod name before the line, and $.ui.status has no
// option to hide that name. So the mod was renamed from usage-feed to usage the same day. The
// data folder <config>/usage-feed kept its name: the hooks and the oturum mod read it. The time in
// brackets (hours:minutes) is how much of the 5-hour window has gone by: the window ends at resetsAt, so
// it began FIVE_HOUR_S before that. A timer started at session.start draws the line again
// every REFRESH_MS from the last reading of this module, so the time stays current between
// readings; the percentages change only with a reading. After resetsAt the line says
// "5h reset" until the next reading. A reload shows the session's own last reading
// again (from $.store, written by this session), and writes no file.
//
// The timer sends the line every time, also when the text did not change (2026-12-15): after the
// app attached again to a running SSH session, the line was gone until its text changed. A
// reading still sends the line only when the text changed.
//
// Weekly forecast (2026-12-27): "W 76% (~Pzt)" when the weekly window reaches the stop of
// usage-limit.sh (WEEK_STOP2_PCT) MARGIN_S or more before its reset, at the rate of the last 24
// hours. The history file is too short for that rate: 200 readings covered 19 to 36 hours. So
// <config>/usage-feed/week-<org>_<account>.jsonl keeps one point an hour, WEEK_MAX of them. An old
// forecast was 3 to 13 hours off (median), so the line gives no clock time: the day alone, and
// the part of the day in the last 24 hours. The forecast stops nothing.

const ID = /^[A-Za-z0-9-]{8,64}$/
const SESSION_ID = /^[A-Za-z0-9_-]{1,128}$/
const HISTORY_MAX = 200
const HEARTBEAT_S = 60
const FIVE_HOUR_S = 5 * 3600
const REFRESH_MS = 60_000
const DAY_S = 24 * 3600
const WEEK_MAX = 48
const WEEK_EVERY_S = 3600
// A forecast needs this much history, and an arrival this long before the reset.
const MIN_SPAN_S = 12 * 3600
const MARGIN_S = 6 * 3600
const WEEK_STOP_DEFAULT = 95

// Time of the last write; a reload starts it over, which only means one early write.
let lastWrite = 0
// Time of this module's last session.measure with new figures; 0 before the first one.
let lastFigures = 0
// True once a session.measure came in the current main turn; a reload starts it false.
let isFresh = false
// The windows of the last reading this module showed, and the status text it drew last.
let shown: readonly Window[] = []
let lastText = ''
// For the forecast: when the figures of `shown` were measured, the saved weekly points, the stop.
let shownAt = 0
let weekPoints: readonly Point[] = []
let weekStop = WEEK_STOP_DEFAULT
// The refresh timer of this module; a reload drops it with the old module.
let timer: Timer | undefined

type Window = { kind: string; percentUsed: number; resetsAt?: string }
// One saved reading of the weekly window; the times are epoch seconds.
type Point = { ts: number; pct: number; reset: number }
type Reading = {
  ts: number
  mts: number
  by: string
  source: 'mod'
  event: string
  five?: { pct: number; reset: number }
  week?: { pct: number; reset: number }
  windows: Window[]
  context?: { percent?: number | null }
  changed: string[]
  surfaces: string[]
}

// Two reset times this close belong to the same window.
const SAME_WINDOW_S = 300
// Readings of two sessions seconds apart can differ by a point or two: the higher one stays.
const DROP_POINTS = 2

const epoch = (iso?: string): number => {
  if (typeof iso !== 'string') return 0
  const ms = Date.parse(iso)
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : 0
}

// usage-limit.sh compares whole numbers: 22.5 % counts as 22 %, as get_usage reports it.
const whole = (n: unknown): number =>
  typeof n === 'number' && Number.isFinite(n) ? Math.floor(n) : 0

const pick = (ws: readonly Window[], kind: string) => {
  const w = ws.find(x => x.kind === kind)
  return w ? { pct: whole(w.percentUsed), reset: epoch(w.resetsAt) } : undefined
}

// 3 h 5 min -> "03:05"; 42 min -> "00:42". Whole minutes, rounded down.
const span = (s: number): string => {
  const m = Math.floor(Math.max(0, s) / 60)
  const two = (n: number) => String(n).padStart(2, '0')
  return `${two(Math.floor(m / 60))}:${two(m % 60)}`
}

// The short name of a window on the status line: "5h" for the 5-hour window, "W" for the weekly
// window of all models. Other windows (a weekly window of one model) are not shown: null.
const windowName = (kind: string): string | null => {
  if (kind === 'five_hour') return '5h'
  if (kind === 'seven_day') return 'W'
  return null
}

const isSameWindow = (a: number, b: number): boolean => Math.abs(a - b) <= SAME_WINDOW_S

// The weekly window as a point measured at ts; undefined without a reset time.
const weekPoint = (ws: readonly Window[], ts: number): Point | undefined => {
  const w = ws.find(x => x.kind === 'seven_day')
  const reset = epoch(w?.resetsAt)
  return w && reset > 0 && ts > 0 ? { ts, pct: w.percentUsed, reset } : undefined
}

// When the weekly window reaches `stop` percent (epoch seconds), at the rate since the oldest
// point of the last 24 hours. null: no forecast to show.
const forecast = (points: readonly Point[], now: Point, stop: number): number | null => {
  if (now.pct >= stop) return null
  let first: Point | undefined
  let top = 0
  const day = points
    .filter(p => isSameWindow(p.reset, now.reset) && p.ts < now.ts && p.ts >= now.ts - DAY_S)
    .sort((a, b) => a.ts - b.ts)
  for (const p of [...day, now]) {
    // The count was set back inside the window: what came before says nothing about the rate.
    if (!first || top - p.pct > DROP_POINTS) {
      first = p
      top = p.pct
    }
    top = Math.max(top, p.pct)
  }
  if (!first || now.ts - first.ts < MIN_SPAN_S || now.pct <= first.pct) return null
  const at = now.ts + ((stop - now.pct) * (now.ts - first.ts)) / (now.pct - first.pct)
  return at <= now.reset - MARGIN_S ? at : null
}

const DAYS = ['Paz', 'Pzt', 'Sal', 'Çar', 'Per', 'Cum', 'Cmt']
const PARTS = ['sabah', 'öğlen', 'akşam', 'gece']
const PART_S = 6 * 3600

// The time `at` as the status line says it, seen at nowS: "Pzt", and in the last 24 hours
// "Pzt sabah", "bugün akşam" or "bu gece". A day begins at 06:00 in Turkey, which is 03:00 UTC
// all year: Monday 03:00 reads "Paz gece", because "Pzt gece" sounds like the night after Monday.
const dayPart = (at: number, nowS: number): string => {
  const dayOf = (s: number) => Math.floor((s - 3 * 3600) / DAY_S)
  const day = dayOf(at)
  // 1970-01-01 was a Thursday.
  const name = DAYS[(day + 4) % 7]!
  if (at - nowS > DAY_S) return name
  const part = PARTS[Math.floor((at - 3 * 3600 - day * DAY_S) / PART_S)]!
  if (day !== dayOf(nowS)) return `${name} ${part}`
  return part === 'gece' ? 'bu gece' : `bugün ${part}`
}

// The forecast as it stands after the weekly percent: " (~Pzt)", or nothing.
const weekEnd = (nowMs: number): string => {
  const now = weekPoint(shown, shownAt)
  const at = now ? forecast(weekPoints, now, weekStop) : null
  return at !== null && at * 1000 > nowMs ? ` (~${dayPart(at, nowMs / 1000)})` : ''
}

// One window as the status line shows it, at the time nowMs.
const label = (w: Window, nowMs: number): string => {
  const pct = `${windowName(w.kind)} ${w.percentUsed}%`
  if (w.kind === 'seven_day') return pct + weekEnd(nowMs)
  if (w.kind !== 'five_hour') return pct
  const end = typeof w.resetsAt === 'string' ? Date.parse(w.resetsAt) : NaN
  if (!Number.isFinite(end)) return pct
  const left = (end - nowMs) / 1000
  if (left <= 0) return `${windowName(w.kind)} reset`
  return `${pct} (${span(Math.min(FIVE_HOUR_S, FIVE_HOUR_S - left))})`
}

// Draws the status line from `shown`. Without `always` it skips the call when the text did not
// change; the timer passes `always`, so an app that lost the line gets it again within a minute.
const draw = async ($: EngineInterface, always = false) => {
  if (shown.length === 0) return
  const now = await $.clock.now()
  const text = shown
    .filter(w => windowName(w.kind) !== null)
    .map(w => label(w, now))
    .join(' · ')
  if (!text) return
  if (text === lastText && !always) return
  lastText = text
  $.ui.status(text)
}

const place = async ($: EngineInterface) => {
  const cfgDir = await $.env.get('CLAUDE_CONFIG_DIR')
  const home = await $.env.get('HOME')
  const org = (await $.env.get('CLAUDE_CODE_ORGANIZATION_UUID')) ?? ''
  const acc = (await $.env.get('CLAUDE_CODE_ACCOUNT_UUID')) ?? ''
  const cfg = cfgDir || (home ? `${home}/.claude` : '')
  // Without both ids a reading cannot be tied to one plan: usage-limit.sh is off then.
  const acct = ID.test(org) && ID.test(acc) ? `${org}_${acc}` : ''
  return { cfg, dir: cfg ? `${cfg}/usage-feed` : '', acct }
}

// The file's text, or undefined when it is missing or cannot be read.
const readText = async ($: EngineInterface, path: string): Promise<string | undefined> => {
  try {
    return await $.fs.read(path)
  } catch {
    return undefined
  }
}

// The windows and mts of the feed file on disk; undefined when missing, unreadable or invalid.
const readOld = async ($: EngineInterface, path: string) => {
  const text = await readText($, path)
  if (text === undefined) return undefined
  try {
    const o = JSON.parse(text) as { windows?: unknown; mts?: unknown } | null
    if (!o || typeof o !== 'object' || !Array.isArray(o.windows)) return undefined
    const windows: Window[] = []
    for (const w of o.windows as Partial<Window>[]) {
      if (w && typeof w.kind === 'string' && typeof w.percentUsed === 'number') {
        windows.push({
          kind: w.kind,
          percentUsed: w.percentUsed,
          resetsAt: typeof w.resetsAt === 'string' ? w.resetsAt : undefined,
        })
      }
    }
    return { windows, mts: typeof o.mts === 'number' ? o.mts : 0 }
  } catch {
    return undefined
  }
}

// A stale reading must not overwrite a newer one. Per kind: a later resetsAt wins; inside the
// same window the newer figures win when they are more than DROP_POINTS apart, else the higher
// ones; a kind only the old reading has is kept. `isNewer`: the incoming figures were measured
// after the old ones.
const merge = (old: readonly Window[], incoming: readonly Window[], isNewer: boolean) => {
  const out: Window[] = incoming.map(w => {
    const o = old.find(x => x.kind === w.kind)
    if (!o) return w
    const oldEnd = epoch(o.resetsAt)
    const newEnd = epoch(w.resetsAt)
    // One window: its reset time can differ by a few milliseconds between readings
    // (seen 2026-11-23: .521Z, then .476Z for the same 5-hour window).
    if (isSameWindow(oldEnd, newEnd)) {
      const isFar = Math.abs(o.percentUsed - w.percentUsed) > DROP_POINTS
      if (isFar ? !isNewer : o.percentUsed > w.percentUsed) {
        return { ...w, percentUsed: o.percentUsed }
      }
      return w
    }
    if (oldEnd > newEnd) {
      return o
    }
    return w
  })
  for (const o of old) {
    if (!incoming.some(w => w.kind === o.kind)) {
      out.push(o)
    }
  }
  return out
}

// The history on disk, one JSON object per line; bad lines are skipped.
const readHistory = async ($: EngineInterface, path: string): Promise<unknown[]> => {
  const text = await readText($, path)
  if (text === undefined) return []
  const out: unknown[] = []
  for (const line of text.split('\n')) {
    if (!line.trim()) continue
    try {
      const v: unknown = JSON.parse(line)
      if (v && typeof v === 'object') out.push(v)
    } catch {
      // A bad line is dropped.
    }
  }
  return out
}

const isPoint = (v: unknown): v is Point => {
  const p = v as Partial<Point>
  return [p.ts, p.pct, p.reset].every(n => typeof n === 'number' && Number.isFinite(n))
}

// Takes the saved weekly points and the stop from disk, for the status line.
const loadWeek = async ($: EngineInterface, cfg: string, path: string) => {
  weekPoints = (await readHistory($, path)).filter(isPoint)
  const conf = (await readText($, `${cfg}/hooks/usage-limit.conf`)) ?? ''
  const stop = Number(/^WEEK_STOP2_PCT=([0-9]{1,6})\s*$/m.exec(conf)?.[1] ?? 0)
  // 101 means "no stop" there: the limit itself is at 100.
  weekStop = stop > 0 ? Math.min(stop, 100) : WEEK_STOP_DEFAULT
}

// Adds the point to the file: once an hour, and at once when the window or the count is new.
// Two sessions write the file, so the points on disk decide (loadWeek ran just before).
const saveWeek = async ($: EngineInterface, path: string, now: Point) => {
  const last = weekPoints.at(-1)
  if (last) {
    const isNew = !isSameWindow(last.reset, now.reset) || last.pct - now.pct > DROP_POINTS
    if (now.ts <= last.ts || (now.ts - last.ts < WEEK_EVERY_S && !isNew)) return
  }
  const points = [...weekPoints, now].slice(-WEEK_MAX)
  await $.fs.write(path, points.map(p => JSON.stringify(p)).join('\n') + '\n')
  weekPoints = points
}

// The context window of this session, for a command hook: only the engine knows it.
const writeContext = async ($: EngineInterface, dir: string, sid: string, ts: number) => {
  if (!SESSION_ID.test(sid)) return
  const c = (await $.session.usage()).context
  if (!c || typeof c.window !== 'number' || !Number.isFinite(c.window) || c.window <= 0) return
  const num = (n: unknown) => (typeof n === 'number' && Number.isFinite(n) ? n : null)
  const body = { ts, by: sid, window: c.window, tokens: num(c.tokens), percent: num(c.percent) }
  await $.fs.write(`${dir}/context-${sid}.json`, JSON.stringify(body) + '\n')
}

const record = async (
  $: EngineInterface,
  event: string,
  windows: readonly Window[],
  context: { percent?: number | null } | undefined,
  changed: readonly string[],
) => {
  // Before the first API response there is no reading: write nothing, keep the last one.
  if (windows.length === 0) return
  const { cfg, dir, acct } = await place($)
  const ts = Math.floor((await $.clock.now()) / 1000)
  // mts: when the figures were measured. Only a measure that names rateLimits has new ones.
  if (event === 'measure' && changed.includes('rateLimits')) lastFigures = ts
  let mts = lastFigures || ts
  const sid = await $.session.id()
  const feedPath = `${dir}/feed-${acct}.json`
  const canWrite = Boolean(dir && acct)
  let merged: readonly Window[] = windows
  if (canWrite) {
    // Another session of this account may have written newer figures since.
    const old = await readOld($, feedPath)
    if (old) {
      merged = merge(old.windows, windows, lastFigures >= old.mts)
      mts = Math.max(lastFigures, old.mts) || ts
    }
  }
  const reading: Reading = {
    ts,
    mts,
    by: sid,
    source: 'mod',
    event,
    five: pick(merged, 'five_hour'),
    week: pick(merged, 'seven_day'),
    windows: merged.map(w => ({ kind: w.kind, percentUsed: w.percentUsed, resetsAt: w.resetsAt })),
    context: context ? { percent: context.percent ?? null } : undefined,
    changed: [...changed],
    surfaces: [...(await $.session.surfaces())],
  }
  lastWrite = reading.ts
  const kept = await $.store.get('history')
  const history = [...(Array.isArray(kept) ? kept : []), reading].slice(-HISTORY_MAX)
  await $.store.set('last', reading)
  await $.store.set('history', history)
  if (!canWrite) {
    $.ui.log(`usage: no config dir or account id, file not written`, { to: 'debug' })
    return
  }
  await $.fs.write(feedPath, JSON.stringify(reading) + '\n')
  // The history file holds the readings of all sessions: read it back, append, trim.
  const lines = [...(await readHistory($, `${dir}/history-${acct}.jsonl`)), reading].slice(-HISTORY_MAX)
  await $.fs.write(
    `${dir}/history-${acct}.jsonl`,
    lines.map(r => JSON.stringify(r)).join('\n') + '\n',
  )
  try {
    await writeContext($, dir, sid, ts)
  } catch (err) {
    $.ui.log(`usage: context not written: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
  shown = reading.windows
  shownAt = mts
  try {
    const path = `${dir}/week-${acct}.jsonl`
    await loadWeek($, cfg, path)
    const now = weekPoint(shown, shownAt)
    if (now) await saveWeek($, path, now)
  } catch (err) {
    $.ui.log(`usage: weekly point not written: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
  await draw($)
  const text = windows.map(w => `${w.kind} ${w.percentUsed}%`).join(', ')
  // Debug log only (2026-11-24): a dim transcript line per change crowded the chat when
  // parallel agents made the reading go back and forth. The status line shows the figures.
  if (changed.includes('rateLimits')) $.ui.log(`usage (${event}): ${text}`, { to: 'debug' })
}

export const register: Register = on => {
  // Session ready, or a reload: start the timer that keeps the status line's time current.
  // A reload shows this session's own last reading again; another session's is not shown.
  on('session.start', async ($, e, next) => {
    const r = await next(e)
    try {
      const last = (await $.store.get('last')) as Partial<Reading> | undefined
      if (shown.length === 0 && last && last.by === (await $.session.id()) && Array.isArray(last.windows)) {
        shown = last.windows
        shownAt = typeof last.mts === 'number' ? last.mts : 0
        const { cfg, dir, acct } = await place($)
        if (dir && acct) await loadWeek($, cfg, `${dir}/week-${acct}.jsonl`)
        await draw($)
      }
      timer?.cancel()
      timer = $.clock.every(REFRESH_MS, () => {
        draw($, true).catch(err =>
          $.ui.log(`usage: status not drawn: ${String(err).slice(0, 200)}`, { to: 'debug' }),
        )
      })
    } catch (err) {
      $.ui.log(`usage: status timer not started: ${String(err).slice(0, 200)}`, { to: 'debug' })
    }
    return r
  })

  on('session.measure', async ($, e, next) => {
    isFresh = true
    try {
      await record($, 'measure', e.rateLimits, e.context, e.changed)
    } catch (err) {
      $.ui.log(`usage: measure not written: ${String(err).slice(0, 200)}`, { to: 'debug' })
    }
    return next(e)
  })

  // Heartbeat: keep ts fresh during a long tool loop. usage() costs nothing; the figures
  // are those of the last API response, which in a loop is the response before this call.
  on('tool.call', async ($, e, next) => {
    const ran = await next(e)
    try {
      const now = Math.floor((await $.clock.now()) / 1000)
      if (isFresh && now - lastWrite >= HEARTBEAT_S) {
        const u = await $.session.usage()
        await record($, 'tick', u.rateLimits, u.context, [])
      }
    } catch (err) {
      $.ui.log(`usage: tick not written: ${String(err).slice(0, 200)}`, { to: 'debug' })
    }
    return ran
  })

  // A new main turn: the figures are of the last response before it, possibly old.
  on('turn.start', ($, e, next) => {
    if (e.agentId === undefined) isFresh = false
    return next(e)
  })
}
