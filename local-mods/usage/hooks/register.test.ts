import { expect, mock, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'
import type { On } from 'claude-code'

const ORG = '11111111-aaaa-bbbb-cccc-000000000001'
const ACC = '22222222-aaaa-bbbb-cccc-000000000002'
const ACCT = `${ORG}_${ACC}`
const WINDOWS = [
  { kind: 'five_hour', percentUsed: 22.5, resetsAt: '2026-10-27T10:40:00.061Z' },
  { kind: 'seven_day', percentUsed: 91, resetsAt: '2026-10-31T20:00:00Z' },
]
const CONTEXT = { tokens: 90000, window: 1000000, percent: 9 }
const DIR = '/home/u/.claude/usage-feed'
const FEED = `${DIR}/feed-${ACCT}.json`
const HIST = `${DIR}/history-${ACCT}.jsonl`

// The engine beneath the mod: env, store, clock, and the calls the mod makes.
// `files` seeds the disk: fs.read answers from it and from the files written so far, and
// rejects for a missing path. `context` is what session.usage() answers as the context.
// `writes` holds the feed and history writes; the context files are in `ctx`, the weekly points
// in `points`.
const world = (
  on: On,
  env: Record<string, string>,
  store?: Record<string, unknown>,
  files?: Record<string, string>,
  context: typeof CONTEXT = CONTEXT,
) => {
  const writes: { path: string; text: string }[] = []
  const ctx: { path: string; text: string }[] = []
  const points: { path: string; text: string }[] = []
  const disk = new Map<string, string>(Object.entries(files ?? {}))
  const status: (string | undefined)[] = []
  const logs: { text: string; to: string }[] = []
  // The store in memory, readable by the test (the test's $ has no store noun).
  const kept = new Map<string, unknown>(Object.entries(store ?? {}))
  mock.env(on, env)
  on('store.get', (_, e) => ({ value: kept.get(e.key) }))
  on('store.set', (_, e) => (kept.set(e.key, JSON.parse(JSON.stringify(e.value))), { value: undefined }))
  const clock = mock.clock(on, { now: Date.parse('2026-10-27T09:45:00Z') })
  on('session.id', () => ({ value: 'sid-test' }))
  on('session.surfaces', () => ({ value: ['desktop'] as const }))
  on('session.usage', () => ({
    value: { startedAt: 0, context, rateLimits: WINDOWS },
  }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('tool.call', () => ({ result: {} }))
  on('fs.read', (_, e) => {
    const text = disk.get(e.path)
    if (text === undefined) throw new Error(`ENOENT: ${e.path}`)
    return { value: text }
  })
  // A path in `locked` cannot be written.
  const locked = new Set<string>()
  on('fs.write', (_, e) => {
    if (locked.has(e.path)) throw new Error(`EACCES: ${e.path}`)
    disk.set(e.path, e.text)
    const list = e.path.includes('/context-') ? ctx : e.path.includes('/week-') ? points : writes
    list.push({ path: e.path, text: e.text })
    return { value: undefined }
  })
  on('ui.status', (_, e) => (status.push(e.text), { value: undefined }))
  on('ui.log', (_, e) => (logs.push({ text: e.text, to: e.to }), { value: undefined }))
  return { writes, ctx, points, disk, locked, status, logs, kept, clock }
}

test('a measurement is written in the usage.json shape, per account', async ($, on) => {
  const w = world(on, {
    HOME: '/home/u',
    CLAUDE_CODE_ORGANIZATION_UUID: ORG,
    CLAUDE_CODE_ACCOUNT_UUID: ACC,
  })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })

  const feed = w.writes.find(x => x.path === `/home/u/.claude/usage-feed/feed-${ACCT}.json`)
  expect(feed).toBeDefined()
  const r = JSON.parse(feed!.text)
  expect(r.five).toEqual({ pct: 22, reset: Date.parse('2026-10-27T10:40:00Z') / 1000 })
  expect(r.week).toEqual({ pct: 91, reset: Date.parse('2026-10-31T20:00:00Z') / 1000 })
  expect(r.ts).toBe(Date.parse('2026-10-27T09:45:00Z') / 1000)
  expect(r.by).toBe('sid-test')
  expect(r.source).toBe('mod')
  expect(r.surfaces).toEqual(['desktop'])
  const hist = w.writes.find(x => x.path === `/home/u/.claude/usage-feed/history-${ACCT}.jsonl`)
  expect(hist!.text.trim().split('\n').length).toBe(1)
  expect(w.status.at(-1)).toBe('5h 22.5% (04:04) · W 91%')
  expect(w.logs.some(l => l.to === 'debug' && /usage \(measure\)/.test(l.text))).toBe(true)
  expect(w.logs.filter(l => l.to === 'transcript').length).toBe(0)
})

test('a measurement where only the context moved logs no transcript line', async ($, on) => {
  const w = world(on, { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: ORG, CLAUDE_CODE_ACCOUNT_UUID: ACC })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['context'] })
  expect(w.writes.length).toBe(2)
  expect(w.logs.filter(l => l.to === 'transcript').length).toBe(0)
})

test('no reading yet: nothing is written', async ($, on) => {
  const w = world(on, { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: ORG, CLAUDE_CODE_ACCOUNT_UUID: ACC })
  await $.session.measure({ context: CONTEXT, rateLimits: [], changed: ['context'] })
  expect(w.writes.length).toBe(0)
  expect(w.kept.get('last')).toBeUndefined()
})

test('without an account id no file is written, the store still has it', async ($, on) => {
  const w = world(on, { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: ORG })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(w.writes.length).toBe(0)
  expect(w.kept.get('last')).toMatchObject({ five: { pct: 22 } })
})

test('a malformed account id is not used in a path', async ($, on) => {
  const w = world(on, { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: '../../etc', CLAUDE_CODE_ACCOUNT_UUID: ACC })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(w.writes.length).toBe(0)
})

test('CLAUDE_CONFIG_DIR wins over HOME', async ($, on) => {
  const w = world(on, {
    HOME: '/home/u',
    CLAUDE_CONFIG_DIR: '/cfg',
    CLAUDE_CODE_ORGANIZATION_UUID: ORG,
    CLAUDE_CODE_ACCOUNT_UUID: ACC,
  })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(w.writes[0]!.path).toBe(`/cfg/usage-feed/feed-${ACCT}.json`)
})

test('a reload (session.start) writes nothing: the figures may be old', async ($, on) => {
  const w = world(on, { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: ORG, CLAUDE_CODE_ACCOUNT_UUID: ACC })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  expect(w.writes.length).toBe(0)
})

// Changed with B07: the history file is read back from disk, so the old lines are seeded
// as a file (the store seed stays for the store check).
test('the history keeps the last 200 readings', async ($, on) => {
  const old = Array.from({ length: 200 }, (_, i) => ({ ts: i }))
  const w = world(
    on,
    { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: ORG, CLAUDE_CODE_ACCOUNT_UUID: ACC },
    { history: old },
    { [HIST]: old.map(r => JSON.stringify(r)).join('\n') + '\n' },
  )
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  const h = w.kept.get('history') as { ts: number }[]
  expect(h.length).toBe(200)
  expect(h[0]!.ts).toBe(1)
  const hist = w.writes.find(x => x.path.includes('history-'))
  const lines = hist!.text.trim().split('\n')
  expect(lines.length).toBe(200)
  expect(JSON.parse(lines[0]!).ts).toBe(1)
})

test('a failing write does not break the measurement chain', async ($, on) => {
  mock.env(on, { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: ORG, CLAUDE_CODE_ACCOUNT_UUID: ACC })
  mock.store(on)
  mock.clock(on, { now: 0 })
  on('session.id', () => ({ value: 'sid-test' }))
  on('session.surfaces', () => ({ value: [] }))
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('fs.write', () => {
    throw new Error('EACCES')
  })
  on('ui.status', () => ({ value: undefined }))
  on('ui.log', () => ({ value: undefined }))
  const r = await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(r.changed).toEqual(['rateLimits'])
})

test('a tool call rewrites the reading at most once per 60 seconds', async ($, on) => {
  const env = { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: ORG, CLAUDE_CODE_ACCOUNT_UUID: ACC }
  const writes: string[] = []
  const kept = new Map<string, unknown>()
  mock.env(on, env)
  const clock = mock.clock(on, { now: 1_000_000_000_000 })
  on('store.get', (_, e) => ({ value: kept.get(e.key) }))
  on('store.set', (_, e) => (kept.set(e.key, e.value), { value: undefined }))
  on('session.id', () => ({ value: 'sid-test' }))
  on('session.surfaces', () => ({ value: [] }))
  on('session.usage', () => ({ value: { startedAt: 0, context: CONTEXT, rateLimits: WINDOWS } }))
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('fs.write', (_, e) => (/\/(context|week)-/.test(e.path) || writes.push(e.path), { value: undefined }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.log', () => ({ value: undefined }))
  on('tool.call', () => ({ result: {} }))

  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(writes.length).toBe(2)
  await clock.advance(30_000)
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  expect(writes.length).toBe(2)
  await clock.advance(31_000)
  const ran = await $.tool.call({ tool: 'Bash', command: 'ls' })
  expect(ran).toBeDefined()
  expect(writes.length).toBe(4)
  expect((kept.get('last') as { event: string }).event).toBe('tick')
})

test('a failing tick does not change the tool result', async ($, on) => {
  mock.env(on, { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: ORG, CLAUDE_CODE_ACCOUNT_UUID: ACC })
  mock.clock(on, { now: 1_000_000_000_000 })
  on('session.usage', () => {
    throw new Error('no usage')
  })
  on('ui.log', () => ({ value: undefined }))
  on('tool.call', () => ({ result: { text: 'ok' } }))
  const ran = await $.tool.call({ tool: 'Bash', command: 'ls' })
  expect(ran).toMatchObject({ result: { text: 'ok' } })
})

// The world for the heartbeat tests: a clock the test moves, and the engine's turn.start.
const heartbeatWorld = (on: On) => {
  const writes: string[] = []
  const kept = new Map<string, unknown>()
  mock.env(on, { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: ORG, CLAUDE_CODE_ACCOUNT_UUID: ACC })
  const clock = mock.clock(on, { now: 2_000_000_000_000 })
  on('store.get', (_, e) => ({ value: kept.get(e.key) }))
  on('store.set', (_, e) => (kept.set(e.key, e.value), { value: undefined }))
  on('session.id', () => ({ value: 'sid-test' }))
  on('session.surfaces', () => ({ value: [] }))
  on('session.usage', () => ({ value: { startedAt: 0, context: CONTEXT, rateLimits: WINDOWS } }))
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('fs.write', (_, e) => (/\/(context|week)-/.test(e.path) || writes.push(e.path), { value: undefined }))
  on('ui.status', () => ({ value: undefined }))
  on('ui.log', () => ({ value: undefined }))
  on('tool.call', () => ({ result: {} }))
  return { writes, kept, clock }
}

test('a new main turn stops the heartbeat until the next measurement', async ($, on) => {
  const w = heartbeatWorld(on)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(w.writes.length).toBe(2)
  await w.clock.advance(61_000)
  await $.turn.start({ text: 'hi', turnId: 't1' })
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  expect(w.writes.length).toBe(2)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(w.writes.length).toBe(4)
  await w.clock.advance(61_000)
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  expect(w.writes.length).toBe(6)
  expect((w.kept.get('last') as { event: string }).event).toBe('tick')
})

test('a subagent turn start keeps the heartbeat', async ($, on) => {
  const w = heartbeatWorld(on)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  await $.turn.start({ text: 'task', turnId: 't2', agentId: 'a1' })
  await w.clock.advance(61_000)
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  expect(w.writes.length).toBe(4)
})

// Status line time (2026-11-08): the part of the 5-hour window gone by, kept current by a timer.
const ENV = { HOME: '/home/u', CLAUDE_CODE_ORGANIZATION_UUID: ORG, CLAUDE_CODE_ACCOUNT_UUID: ACC }
const at = (iso: string) => Date.parse(iso)

test('under an hour into the window the hours read 00', async ($, on) => {
  const w = world(on, ENV)
  const ws = [{ kind: 'five_hour', percentUsed: 10, resetsAt: '2026-10-27T14:05:00Z' }]
  await $.session.measure({ context: CONTEXT, rateLimits: ws, changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('5h 10% (00:40)')
})

test('past the reset time the status says 5h reset', async ($, on) => {
  const w = world(on, ENV)
  const ws = [
    { kind: 'five_hour', percentUsed: 80, resetsAt: '2026-10-27T09:44:59Z' },
    { kind: 'seven_day', percentUsed: 50, resetsAt: '2026-10-31T20:00:00Z' },
  ]
  await $.session.measure({ context: CONTEXT, rateLimits: ws, changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('5h reset · W 50%')
})

test('a five_hour window without a reset time shows no time', async ($, on) => {
  const w = world(on, ENV)
  const ws = [{ kind: 'five_hour', percentUsed: 7 }, { kind: 'seven_day', percentUsed: 3, resetsAt: 'x' }]
  await $.session.measure({ context: CONTEXT, rateLimits: ws, changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('5h 7% · W 3%')
})

test('the debug line keeps the percentages alone, and nothing goes to the transcript', async ($, on) => {
  const w = world(on, ENV)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(w.logs.find(l => /usage \(measure\)/.test(l.text))!).toEqual({
    text: 'usage (measure): five_hour 22.5%, seven_day 91%',
    to: 'debug',
  })
  expect(w.logs.filter(l => l.to === 'transcript').length).toBe(0)
})

test('the status line shows only the 5-hour and weekly windows, in short names', async ($, on) => {
  const w = world(on, ENV)
  const ws = [
    { kind: 'five_hour', percentUsed: 7 },
    { kind: 'seven_day', percentUsed: 3 },
    { kind: 'seven_day_opus', percentUsed: 1 },
  ]
  await $.session.measure({ context: CONTEXT, rateLimits: ws, changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('5h 7% · W 3%')
})

test('a timer keeps the time current between readings and writes no file', async ($, on) => {
  const w = world(on, ENV)
  const clock = w.clock
  await clock.set(at('2026-10-27T09:45:00Z'))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: false })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('5h 22.5% (04:04) · W 91%')
  expect(w.writes.length).toBe(2)
  await clock.advance(60_000)
  expect(w.status.at(-1)).toBe('5h 22.5% (04:05) · W 91%')
  await clock.advance(30 * 60_000)
  expect(w.status.at(-1)).toBe('5h 22.5% (04:35) · W 91%')
  await clock.set(at('2026-10-27T10:41:30Z'))
  expect(w.status.at(-1)).toBe('5h reset · W 91%')
  expect(w.writes.length).toBe(2)
})

test('a reading draws only when the text changed, the timer draws every minute', async ($, on) => {
  const w = world(on, ENV)
  const clock = w.clock
  await clock.set(at('2026-10-27T09:45:10Z'))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: false })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['context'] })
  expect(w.status.length).toBe(1)
  // The same text again: an app that attached again to the session gets the line back.
  await clock.set(at('2026-10-27T10:41:30Z'))
  const before = w.status.filter(t => t === '5h reset · W 91%').length
  await clock.advance(5 * 60_000)
  expect(w.status.filter(t => t === '5h reset · W 91%').length).toBe(before + 5)
})

test('before the first reading the timer draws nothing', async ($, on) => {
  const w = world(on, ENV)
  const clock = w.clock
  await clock.set(at('2026-10-27T09:45:00Z'))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: false })
  await clock.advance(3 * 60_000)
  expect(w.status.length).toBe(0)
})

test("a reload shows this session's last reading again, with the time now", async ($, on) => {
  const last = { ts: 1, by: 'sid-test', source: 'mod', windows: WINDOWS }
  const w = world(on, ENV, { last })
  await w.clock.set(at('2026-10-27T10:00:00Z'))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: false })
  expect(w.status.at(-1)).toBe('5h 22.5% (04:19) · W 91%')
  expect(w.writes.length).toBe(0)
})

test("a new session does not show another session's reading", async ($, on) => {
  const last = { ts: 1, by: 'sid-other', source: 'mod', windows: WINDOWS }
  const w = world(on, ENV, { last })
  const clock = w.clock
  await clock.set(at('2026-10-27T10:00:00Z'))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: false })
  await clock.advance(2 * 60_000)
  expect(w.status.length).toBe(0)
})

// B07: a stale reading must not overwrite a newer one; B16: the context file.
const NOW_S = Date.parse('2026-10-27T09:45:00Z') / 1000
const seedFeed = (windows: unknown[], mts?: number) =>
  JSON.stringify({ ts: NOW_S - 5, mts, by: 'sid-other', source: 'mod', windows }) + '\n'
const feedOf = (w: { disk: Map<string, string> }) => JSON.parse(w.disk.get(FEED)!)

test('an older lower reading with the same resetsAt does not lower the percent', async ($, on) => {
  const old = seedFeed(
    [
      { kind: 'five_hour', percentUsed: 97, resetsAt: WINDOWS[0]!.resetsAt },
      { kind: 'seven_day', percentUsed: 90, resetsAt: WINDOWS[1]!.resetsAt },
      { kind: 'seven_day_opus', percentUsed: 12, resetsAt: WINDOWS[1]!.resetsAt },
    ],
    NOW_S + 300,
  )
  const w = world(on, ENV, undefined, { [FEED]: old })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  const r = feedOf(w)
  expect(r.five.pct).toBe(97)
  expect(r.windows[0].percentUsed).toBe(97)
  // The incoming seven_day is one point higher than the old one: the higher one wins.
  expect(r.week.pct).toBe(91)
  // A kind that only the old reading has is kept.
  expect(r.windows.map((x: { kind: string }) => x.kind)).toEqual(['five_hour', 'seven_day', 'seven_day_opus'])
  // Figures came from the old reading and its mts is later: mts is the later one.
  expect(r.mts).toBe(NOW_S + 300)
  expect(r.ts).toBe(NOW_S)
})

test('a reset time that differs by milliseconds is the same window', async ($, on) => {
  const old = seedFeed([{ kind: 'five_hour', percentUsed: 97, resetsAt: '2026-10-27T10:40:00.521Z' }], NOW_S + 10)
  const w = world(on, ENV, undefined, { [FEED]: old })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  const r = feedOf(w)
  // WINDOWS[0] resets at 10:40:00.061Z with 22.5 %: the old 97 % stays.
  expect(r.five.pct).toBe(97)
})

// 2026-12-25: the weekly count went from 61 % to 4 % in the middle of a window (same
// resetsAt). The old rule "a percent never goes down" kept 61 % in the file.
const week = (percentUsed: number) => ({ ...WINDOWS[1]!, percentUsed })

test('new figures far below the old ones lower the percent of the same window', async ($, on) => {
  const w = world(on, ENV, undefined, { [FEED]: seedFeed([week(61)], NOW_S - 60) })
  await $.session.measure({ context: CONTEXT, rateLimits: [WINDOWS[0]!, week(4)], changed: ['rateLimits'] })
  expect(feedOf(w).week.pct).toBe(4)
  expect(feedOf(w).mts).toBe(NOW_S)
})

test('new figures up to 2 points below the old ones keep the old percent', async ($, on) => {
  const w = world(on, ENV, undefined, { [FEED]: seedFeed([week(61)], NOW_S - 60) })
  await $.session.measure({ context: CONTEXT, rateLimits: [WINDOWS[0]!, week(59)], changed: ['rateLimits'] })
  expect(feedOf(w).week.pct).toBe(61)
})

test('a measurement without new figures does not bring a percent back up', async ($, on) => {
  const w = world(on, ENV)
  await $.session.measure({ context: CONTEXT, rateLimits: [WINDOWS[0]!, week(61)], changed: ['rateLimits'] })
  // Another session wrote the figures after the drop.
  w.disk.set(FEED, seedFeed([WINDOWS[0]!, week(4)], NOW_S + 30))
  await w.clock.advance(40_000)
  await $.session.measure({ context: CONTEXT, rateLimits: [WINDOWS[0]!, week(61)], changed: ['promptCache'] })
  expect(feedOf(w).week.pct).toBe(4)
  expect(feedOf(w).mts).toBe(NOW_S + 30)
})

test('a tick with old figures does not bring a percent back up', async ($, on) => {
  const w = world(on, ENV)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  w.disk.set(FEED, seedFeed([WINDOWS[0]!, week(4)], NOW_S + 30))
  await w.clock.advance(61_000)
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  const r = feedOf(w)
  expect(r.event).toBe('tick')
  expect(r.week.pct).toBe(4)
})

test('a measurement without new figures does not claim a newer measure time', async ($, on) => {
  const w = world(on, ENV)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  await w.clock.advance(40_000)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['context'] })
  expect(feedOf(w).ts).toBe(NOW_S + 40)
  expect(feedOf(w).mts).toBe(NOW_S)
})

test('a higher new reading wins although its reset time is a few milliseconds earlier', async ($, on) => {
  const old = seedFeed([{ kind: 'five_hour', percentUsed: 10, resetsAt: '2026-10-27T10:40:00.900Z' }], NOW_S - 100)
  const w = world(on, ENV, undefined, { [FEED]: old })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  const r = feedOf(w)
  expect(r.five.pct).toBe(22)
})

test('a later resetsAt in the new reading replaces the old window', async ($, on) => {
  const old = seedFeed([{ kind: 'five_hour', percentUsed: 97, resetsAt: '2026-10-27T05:40:00Z' }], NOW_S - 100)
  const w = world(on, ENV, undefined, { [FEED]: old })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  const r = feedOf(w)
  expect(r.five.pct).toBe(22)
  expect(r.five.reset).toBe(Date.parse('2026-10-27T10:40:00Z') / 1000)
  expect(r.mts).toBe(NOW_S)
})

test('an old reading with a later resetsAt keeps its window', async ($, on) => {
  const old = seedFeed([{ kind: 'five_hour', percentUsed: 5, resetsAt: '2026-10-27T15:40:00Z' }], NOW_S + 10)
  const w = world(on, ENV, undefined, { [FEED]: old })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  const r = feedOf(w)
  expect(r.five).toEqual({ pct: 5, reset: Date.parse('2026-10-27T15:40:00Z') / 1000 })
  expect(r.week.pct).toBe(91)
  expect(r.mts).toBe(NOW_S + 10)
})

test('the history keeps the lines another session wrote, and skips bad lines', async ($, on) => {
  const lines = [JSON.stringify({ ts: 1, by: 'sid-other' }), 'not json', JSON.stringify({ ts: 2, by: 'sid-other' })]
  const w = world(on, ENV, undefined, { [HIST]: lines.join('\n') + '\n' })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  const out = w.disk.get(HIST)!.trim().split('\n').map(l => JSON.parse(l))
  expect(out.map(r => r.ts)).toEqual([1, 2, NOW_S])
  expect(out[0].by).toBe('sid-other')
  expect(out[2].by).toBe('sid-test')
})

test('mts is the measure time on a measure and the last measure time on a tick', async ($, on) => {
  const w = world(on, ENV)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(feedOf(w).mts).toBe(NOW_S)
  expect(feedOf(w).ts).toBe(NOW_S)
  await w.clock.advance(61_000)
  await $.tool.call({ tool: 'Bash', command: 'ls' })
  const r = feedOf(w)
  expect(r.event).toBe('tick')
  expect(r.ts).toBe(NOW_S + 61)
  expect(r.mts).toBe(NOW_S)
})

test('the context file holds the window of the session', async ($, on) => {
  const w = world(on, ENV)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(w.ctx.length).toBe(1)
  expect(w.ctx[0]!.path).toBe(`${DIR}/context-sid-test.json`)
  expect(JSON.parse(w.ctx[0]!.text)).toEqual({
    ts: NOW_S,
    by: 'sid-test',
    window: 1000000,
    tokens: 90000,
    percent: 9,
  })
})

test('the context file has null tokens and percent before the first response', async ($, on) => {
  const w = world(on, ENV, undefined, undefined, { window: 200000 } as typeof CONTEXT)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(JSON.parse(w.ctx[0]!.text)).toMatchObject({ window: 200000, tokens: null, percent: null })
})

test('no context file when the window is missing', async ($, on) => {
  const w = world(on, ENV, undefined, undefined, { tokens: 5 } as unknown as typeof CONTEXT)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(w.ctx.length).toBe(0)
  expect(w.writes.length).toBe(2)
})

test('invalid JSON in the existing feed file is ignored', async ($, on) => {
  const w = world(on, ENV, undefined, { [FEED]: '{"windows": [' })
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  const r = feedOf(w)
  expect(r.five.pct).toBe(22)
  expect(r.mts).toBe(NOW_S)
})

// Weekly forecast (2026-12-27): when the weekly window reaches the stop before its reset, the
// status line says the day. Turkish time is UTC+3; a day begins at 06:00.
const WEEKF = `${DIR}/week-${ACCT}.jsonl`
const CONF = '/home/u/.claude/hooks/usage-limit.conf'
const H = 3600
// Tuesday 2026-10-27 12:45 in Turkey. The weekly window of WINDOWS resets on Saturday 23:00.
const RESET_S = Date.parse('2026-10-31T20:00:00Z') / 1000
type P = { ts: number; pct: number; reset: number }
// Points `ago` hours before NOW_S.
const pointsOf = (...xs: [ago: number, pct: number, reset?: number][]): P[] =>
  xs.map(([ago, pct, reset]) => ({ ts: NOW_S - ago * H, pct, reset: reset ?? RESET_S }))
const lines = (ps: readonly unknown[]) => ps.map(p => JSON.stringify(p)).join('\n') + '\n'
const savedPoints = (w: { disk: Map<string, string> }): P[] =>
  w.disk.get(WEEKF)!.trim().split('\n').map(l => JSON.parse(l) as P)
// The status line after one reading of `pct`, with these points on disk.
const lineFor = async ($: Parameters<TestBody>[0], on: On, points: readonly unknown[], pct: number, conf?: string) => {
  const files: Record<string, string> = { [WEEKF]: lines(points) }
  if (conf !== undefined) files[CONF] = conf
  const w = world(on, ENV, undefined, files)
  await $.session.measure({ context: CONTEXT, rateLimits: [week(pct)], changed: ['rateLimits'] })
  return { w, text: w.status.at(-1) }
}

test('a steady rate names the day the weekly limit reaches the stop', async ($, on) => {
  // 24 points in 24 hours: 95 % is 45 hours away, on Thursday 09:45 in Turkey.
  const { text } = await lineFor($, on, pointsOf([24, 26], [12, 38]), 50)
  expect(text).toBe('W 50% (~Per)')
})

test('within 24 hours the line names the part of the day too', async ($, on) => {
  // 95 % is 21 hours away: Wednesday 09:45 in Turkey.
  const { text } = await lineFor($, on, pointsOf([24, 50]), 74)
  expect(text).toBe('W 74% (~Çar sabah)')
})

test('the forecast stands at the end of the line', async ($, on) => {
  const w = world(on, ENV, undefined, { [WEEKF]: lines(pointsOf([24, 26])) })
  await $.session.measure({ context: CONTEXT, rateLimits: [WINDOWS[0]!, week(50)], changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('5h 22.5% (04:04) · W 50% (~Per)')
})

test('no forecast when the limit does not fill up 6 hours before the reset', async ($, on) => {
  // The reset is 106.25 hours away. 24 points a day reach 95 % after 95 - pct hours.
  const soon = Math.round(NOW_S + 50 * H)
  const now = { kind: 'seven_day', percentUsed: 50, resetsAt: new Date(soon * 1000).toISOString() }
  const w = world(on, ENV, undefined, { [WEEKF]: lines(pointsOf([24, 26, soon])) })
  await $.session.measure({ context: CONTEXT, rateLimits: [now], changed: ['rateLimits'] })
  // 45 hours to the stop, 50 to the reset: inside the margin.
  expect(w.status.at(-1)).toBe('W 50%')
  const later = { ...now, resetsAt: new Date((soon + H + 60) * 1000).toISOString() }
  w.disk.set(WEEKF, lines(pointsOf([24, 26, soon + H])))
  await $.session.measure({ context: CONTEXT, rateLimits: [later], changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('W 50% (~Per)')
})

test('no forecast without growth, or at the stop and above it', async ($, on) => {
  const { w, text } = await lineFor($, on, pointsOf([24, 50]), 50)
  expect(text).toBe('W 50%')
  await $.session.measure({ context: CONTEXT, rateLimits: [week(95)], changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('W 95%')
  await $.session.measure({ context: CONTEXT, rateLimits: [week(97)], changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('W 97%')
})

test('a history shorter than 12 hours gives no forecast', async ($, on) => {
  const { w, text } = await lineFor($, on, pointsOf([11.9, 26]), 50)
  expect(text).toBe('W 50%')
  w.disk.set(WEEKF, lines(pointsOf([12, 38])))
  await $.session.measure({ context: CONTEXT, rateLimits: [week(50)], changed: ['context'] })
  expect(w.status.at(-1)).toBe('W 50% (~Per)')
})

test('only the last 24 hours set the rate', async ($, on) => {
  // The point of 30 hours ago would double the rate.
  const { text } = await lineFor($, on, pointsOf([30, 0], [24, 26]), 50)
  expect(text).toBe('W 50% (~Per)')
})

test('points from before a drop are not used', async ($, on) => {
  // 61 % to 4 % inside one window: only the points after the drop count, and they are 10 hours old.
  const { w, text } = await lineFor($, on, pointsOf([23, 55], [14, 61], [10, 4]), 30)
  expect(text).toBe('W 30%')
  w.disk.set(WEEKF, lines(pointsOf([23, 55], [14, 61], [13, 4])))
  await $.session.measure({ context: CONTEXT, rateLimits: [week(30)], changed: ['context'] })
  // 26 points in 13 hours: 95 % after 32.5 hours, on Wednesday 21:15.
  expect(w.status.at(-1)).toBe('W 30% (~Çar)')
})

test('a drop up to 2 points is no new count', async ($, on) => {
  const { text } = await lineFor($, on, pointsOf([24, 26], [12, 40], [11, 38]), 50)
  expect(text).toBe('W 50% (~Per)')
})

test('points of another weekly window are not used', async ($, on) => {
  const { w, text } = await lineFor($, on, pointsOf([24, 26, RESET_S - 7 * 24 * H], [20, 27, RESET_S + 400]), 50)
  expect(text).toBe('W 50%')
  // A reset time up to 5 minutes away is the same window.
  w.disk.set(WEEKF, lines(pointsOf([24, 26, RESET_S - 300])))
  await $.session.measure({ context: CONTEXT, rateLimits: [week(50)], changed: ['context'] })
  expect(w.status.at(-1)).toBe('W 50% (~Per)')
})

// 95 % exactly `hours` after the reading: 24 points in the last 24 hours, one an hour.
const arrival = async ($: Parameters<TestBody>[0], on: On, nowIso: string, atIso: string) => {
  const w = world(on, ENV)
  await w.clock.set(at(nowIso))
  const nowS = at(nowIso) / 1000
  const hours = (at(atIso) / 1000 - nowS) / H
  const resetsAt = new Date((nowS + 100 * H) * 1000).toISOString()
  w.disk.set(WEEKF, lines([{ ts: nowS - 24 * H, pct: 71 - hours, reset: nowS + 100 * H }]))
  const now = { kind: 'seven_day', percentUsed: 95 - hours, resetsAt }
  await $.session.measure({ context: CONTEXT, rateLimits: [now], changed: ['rateLimits'] })
  return w.status.at(-1)!.replace(/^W [0-9.]+% ?/, '')
}

// 2026-10-28 is a Wednesday. The times are Turkish time; the percentages are binary fractions, so the
// arrival is exact.
const PARTS: [now: string, at: string, text: string][] = [
  ['2026-10-28T12:00:00+03:00', '2026-10-29T05:45:00+03:00', '(~bu gece)'],
  ['2026-10-28T12:00:00+03:00', '2026-10-29T06:00:00+03:00', '(~Per sabah)'],
  ['2026-10-28T12:00:00+03:00', '2026-10-29T11:45:00+03:00', '(~Per sabah)'],
  ['2026-10-28T12:30:00+03:00', '2026-10-29T12:00:00+03:00', '(~Per öğlen)'],
  ['2026-10-28T06:00:00+03:00', '2026-10-28T17:45:00+03:00', '(~bugün öğlen)'],
  ['2026-10-28T06:00:00+03:00', '2026-10-28T18:00:00+03:00', '(~bugün akşam)'],
  ['2026-10-28T20:00:00+03:00', '2026-10-29T00:00:00+03:00', '(~bu gece)'],
  // Before 06:00 the day of yesterday still runs.
  ['2026-10-28T03:00:00+03:00', '2026-10-28T05:00:00+03:00', '(~bu gece)'],
  ['2026-10-28T03:00:00+03:00', '2026-10-28T09:00:00+03:00', '(~Çar sabah)'],
  ['2026-10-28T03:00:00+03:00', '2026-10-29T02:00:00+03:00', '(~Çar gece)'],
  // More than 24 hours away: the day alone, and the night belongs to the day before.
  ['2026-10-30T12:00:00+03:00', '2026-11-02T03:00:00+03:00', '(~Paz)'],
  ['2026-10-30T12:00:00+03:00', '2026-11-02T06:00:00+03:00', '(~Pzt)'],
]
for (const [now, then, text] of PARTS) {
  test(`arrival ${then.slice(5, 16)} seen at ${now.slice(5, 16)} reads ${text}`, async ($, on) => {
    expect(await arrival($, on, now, then)).toBe(text)
  })
}

test('the timer moves the words with the time and drops a forecast that has passed', async ($, on) => {
  const w = world(on, ENV, undefined, { [WEEKF]: lines(pointsOf([24, 50])) })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: false })
  await $.session.measure({ context: CONTEXT, rateLimits: [week(74)], changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('W 74% (~Çar sabah)')
  await w.clock.set(at('2026-10-28T06:30:00+03:00'))
  await w.clock.advance(60_000)
  expect(w.status.at(-1)).toBe('W 74% (~bugün sabah)')
  await w.clock.set(at('2026-10-28T09:46:00+03:00'))
  await w.clock.advance(60_000)
  expect(w.status.at(-1)).toBe('W 74%')
})

test('a bad line in the points file is skipped', async ($, on) => {
  const text = ['not json', '{"ts": 5}', 'null', '{"ts":"1","pct":2,"reset":3}', ...pointsOf([24, 26]).map(p => JSON.stringify(p))]
  const w = world(on, ENV, undefined, { [WEEKF]: text.join('\n') + '\n' })
  await $.session.measure({ context: CONTEXT, rateLimits: [week(50)], changed: ['rateLimits'] })
  expect(w.status.at(-1)).toBe('W 50% (~Per)')
  expect(savedPoints(w)).toEqual(pointsOf([24, 26], [0, 50]))
})

test('one point an hour is saved, also with two sessions', async ($, on) => {
  const w = world(on, ENV)
  const measure = (pct: number) =>
    $.session.measure({ context: CONTEXT, rateLimits: [week(pct)], changed: ['rateLimits'] })
  await measure(50)
  expect(w.points.map(p => p.path)).toEqual([WEEKF])
  await w.clock.advance(59 * 60_000)
  await measure(51)
  expect(savedPoints(w)).toEqual(pointsOf([0, 50]))
  // Another session saves the next point: this one reads it from disk and adds none.
  w.disk.set(WEEKF, lines([...pointsOf([0, 50]), { ts: NOW_S + H, pct: 52, reset: RESET_S }]))
  await w.clock.advance(2 * 60_000)
  await measure(52)
  expect(w.points.length).toBe(1)
  await w.clock.advance(60 * 60_000)
  await measure(53)
  expect(savedPoints(w).map(p => p.pct)).toEqual([50, 52, 53])
})

test('a reading without new figures saves no point', async ($, on) => {
  const w = world(on, ENV)
  await $.session.measure({ context: CONTEXT, rateLimits: [week(50)], changed: ['rateLimits'] })
  await w.clock.advance(2 * H * 1000)
  await $.session.measure({ context: CONTEXT, rateLimits: [week(50)], changed: ['context'] })
  expect(w.points.length).toBe(1)
})

test('figures older than the last saved point are not saved', async ($, on) => {
  const w = world(on, ENV, undefined, { [WEEKF]: lines([{ ts: NOW_S + 30, pct: 80, reset: RESET_S }]) })
  await $.session.measure({ context: CONTEXT, rateLimits: [week(50)], changed: ['rateLimits'] })
  expect(w.points.length).toBe(0)
})

test('a new window or a drop is saved at once', async ($, on) => {
  const w = world(on, ENV, undefined, { [WEEKF]: lines(pointsOf([0.5, 61])) })
  await $.session.measure({ context: CONTEXT, rateLimits: [week(4)], changed: ['rateLimits'] })
  expect(savedPoints(w).map(p => p.pct)).toEqual([61, 4])
  await w.clock.advance(60_000)
  const next = { kind: 'seven_day', percentUsed: 5, resetsAt: '2026-11-07T20:00:00Z' }
  await $.session.measure({ context: CONTEXT, rateLimits: [next], changed: ['rateLimits'] })
  expect(savedPoints(w).map(p => p.pct)).toEqual([61, 4, 5])
})

test('the points file keeps the last 48 points', async ($, on) => {
  const old = pointsOf(...Array.from({ length: 48 }, (_, i): [number, number] => [48 - i, i]))
  const w = world(on, ENV, undefined, { [WEEKF]: lines(old) })
  await $.session.measure({ context: CONTEXT, rateLimits: [week(50)], changed: ['rateLimits'] })
  const out = savedPoints(w)
  expect(out.length).toBe(48)
  expect(out[0]!.pct).toBe(1)
  expect(out.at(-1)!.pct).toBe(50)
})

test('a reading without a weekly window saves no point', async ($, on) => {
  const w = world(on, ENV)
  await $.session.measure({ context: CONTEXT, rateLimits: [WINDOWS[0]!], changed: ['rateLimits'] })
  await $.session.measure({ context: CONTEXT, rateLimits: [{ kind: 'seven_day', percentUsed: 9 }], changed: ['rateLimits'] })
  expect(w.points.length).toBe(0)
})

test('the stop comes from WEEK_STOP2_PCT of usage-limit.conf', async ($, on) => {
  // 76 % at one point an hour: 4 hours to 80 %, on the same afternoon.
  const { w, text } = await lineFor($, on, pointsOf([24, 52]), 76, '# WEEK_STOP2_PCT=60\nWEEK_STOP1_PCT=70\nWEEK_STOP2_PCT=80\n')
  expect(text).toBe('W 76% (~bugün öğlen)')
  // 101 means "no stop": the limit itself is at 100. 24 hours to it.
  w.disk.set(CONF, 'WEEK_STOP2_PCT=101\n')
  await $.session.measure({ context: CONTEXT, rateLimits: [week(76)], changed: ['context'] })
  expect(w.status.at(-1)).toBe('W 76% (~Çar öğlen)')
  // A value that is no number, or 0, counts as the default 95: 19 hours, Wednesday 07:45.
  for (const bad of ['WEEK_STOP2_PCT=abc\n', 'WEEK_STOP2_PCT=0\n', '']) {
    w.disk.set(CONF, bad)
    await $.session.measure({ context: CONTEXT, rateLimits: [week(76)], changed: ['context'] })
    expect(w.status.at(-1)).toBe('W 76% (~Çar sabah)')
  }
})

test('a reload shows the forecast of the last reading again', async ($, on) => {
  const last = { ts: NOW_S, mts: NOW_S, by: 'sid-test', source: 'mod', windows: [week(50)] }
  const w = world(on, ENV, { last }, { [WEEKF]: lines(pointsOf([24, 26])) })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: false })
  expect(w.status.at(-1)).toBe('W 50% (~Per)')
  expect(w.points.length).toBe(0)
})

test('a points file that cannot be written does not stop the reading', async ($, on) => {
  const w = world(on, ENV)
  w.locked.add(WEEKF)
  await $.session.measure({ context: CONTEXT, rateLimits: WINDOWS, changed: ['rateLimits'] })
  expect(w.writes.length).toBe(2)
  expect(w.ctx.length).toBe(1)
  expect(w.status.at(-1)).toBe('5h 22.5% (04:04) · W 91%')
  expect(w.logs.some(l => l.to === 'debug' && /weekly point/.test(l.text))).toBe(true)
})
