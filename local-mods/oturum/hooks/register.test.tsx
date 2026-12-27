import { expect, mock, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'
import type { On } from 'claude-code'

const PANE = {
  plugin: 'oturum',
  component: 'Pane',
  requestId: 'oturum',
  props: {
    title: 'Oturumlar',
    isFocused: false,
    bodyColumns: 60,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 30 },
    view: {},
  },
} as const

// 2026-11-23 09:05 UTC is 12:05 in Turkey.
const NOW = Date.parse('2026-11-23T09:05:00Z')
// 08:00 UTC is 11:00 in Turkey.
const ACTIVE = Date.parse('2026-11-23T08:00:00Z') / 1000
// 07:30 UTC is 10:30 in Turkey.
const WRITTEN = Date.parse('2026-11-23T07:30:00Z') / 1000

const file = (path: string, exists: boolean) => ({ path, exists })

// The first line of a transfer text (the oturum-tasi skill reads texts that start with it).
const TRANSFER_HEAD = "[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle."
// The transcript of "Notsuz oturum" in OUTPUT.
const TRANSCRIPT_N = '/cfg/projects/-w-none/cccccccc-3333.jsonl'

const OUTPUT = {
  generated: ACTIVE,
  text: 'ÖZET METNİ',
  machines: [
    {
      name: 'mac',
      ok: true,
      error: null,
      sessions: [
        {
          // 30 minutes of work after the handoff, a detail note, account "work".
          sessionId: 'aaaaaaaa-1111',
          title: 'Kart akışı',
          cwd: '/w/cards',
          project: 'cards',
          gitBranch: 'main',
          orgId: 'org-1',
          account: 'work',
          lastActivity: ACTIVE,
          sizeBytes: 100,
          cwdExists: true,
          handoff: {
            path: '/w/cards/.claude/x-handoff-aaaaaaaa-1111.md',
            prompt: 'Devam et: kart akışı testleri.',
            writtenAt: WRITTEN,
            title: 'Devir',
            readFirst: 'Önce migration testini çalıştır.',
            detail: file('/w/cards/.claude/x-handoff-aaaaaaaa-1111.detay.md', true),
            dump: file('/cfg/handoff-dumps/x.transcript.md', false),
          },
        },
        {
          // No title, no account, no detail note, no work after the handoff.
          sessionId: 'bbbbbbbb-2222',
          title: null,
          cwd: '/w/other',
          project: 'other',
          gitBranch: null,
          orgId: null,
          account: null,
          lastActivity: WRITTEN - 7200 + 300,
          sizeBytes: 5,
          cwdExists: true,
          handoff: {
            path: '/w/other/.claude/y-handoff-bbbbbbbb-2222.md',
            prompt: 'Başka oturum prompt.',
            writtenAt: WRITTEN - 7200,
            title: 'Devir',
            readFirst: null,
            detail: file('/w/other/.claude/y-handoff-bbbbbbbb-2222.detay.md', false),
            dump: file('/cfg/handoff-dumps/y.transcript.md', false),
          },
        },
        {
          // No handoff: counted in the footer, never listed.
          sessionId: 'cccccccc-3333',
          title: 'Notsuz oturum',
          cwd: '/w/none',
          project: 'none',
          gitBranch: null,
          orgId: null,
          account: null,
          lastActivity: ACTIVE,
          sizeBytes: 1,
          cwdExists: true,
          transcript: TRANSCRIPT_N,
          handoff: null,
        },
      ],
    },
    {
      name: 'ubuntu',
      ok: true,
      error: null,
      sessions: [
        {
          // 2 h 10 min of work after the handoff, account "personal".
          sessionId: 'dddddddd-4444',
          title: 'Zeta işi',
          cwd: '/srv/zeta',
          project: 'zeta',
          gitBranch: 'dev',
          orgId: 'org-2',
          account: 'personal',
          lastActivity: WRITTEN + 600 + 7800,
          sizeBytes: 9,
          cwdExists: true,
          handoff: {
            path: '/srv/zeta/.claude/z-handoff-dddddddd-4444.md',
            prompt: 'Zeta devam promptu.',
            writtenAt: WRITTEN + 600,
            title: 'Devir',
            readFirst: 'x',
            detail: file('/srv/zeta/.claude/z-handoff-dddddddd-4444.detay.md', true),
            dump: file('/cfg/handoff-dumps/z.transcript.md', true),
          },
        },
      ],
    },
    { name: 'broken', ok: false, error: 'Permission denied (publickey).', sessions: [] },
  ],
  notes: ['ubuntu eski sürüm'],
}

// The full input of command.run: the test's $ takes what the engine stamps itself.
const RUN = {
  command: 'oturum',
  args: '',
  origin: { kind: 'composer' },
  presentation: { isFullscreen: false, columns: 80 },
} as const

type Run ={ argv: readonly string[]; timeoutMs?: number }

// The engine beneath the mod: command and pane registration, the clock, and process.run.
// `outputs` is consumed one per run; the last one repeats.
// What the Desktop app's session list (mcp.call list_sessions) answers: a hook result.
const archiveOf = (rows: unknown) => () => ({
  value: { content: [{ type: 'text', text: JSON.stringify(rows) }], isError: false },
})
const NO_ARCHIVE = archiveOf([])

const world = (
  on: On,
  outputs: (() => { exitCode: number; stdout: string; stderr: string; isStdoutTruncated?: boolean })[],
  archive: () => unknown = NO_ARCHIVE,
) => {
  const registered: { name: string; description: string }[] = []
  const opened: { id: string; title?: string }[] = []
  const runs: Run[] = []
  const clock = mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => (registered.push(e), { value: { command: e.name } }))
  on('ui.open', (_, e) => (opened.push(e), { value: { isPlaced: true } }))
  on('ui.log', () => ({ value: undefined }))
  const mcpCalls: unknown[] = []
  on('mcp.call', (_, e) => (mcpCalls.push(e), (archive as (e: unknown) => unknown)(e) as never))
  const copied: { text: string; surface?: string }[] = []
  const toasts: string[] = []
  // What ui.copy answers; a test sets isCopied to false for a copy that does not take.
  const copyResult: { isCopied: boolean; reason?: string } = { isCopied: true }
  on('ui.copy', (_, e) => {
    if (!copyResult.isCopied) return { value: { isCopied: false, reason: copyResult.reason } }
    copied.push({ text: e.text, surface: e.surface })
    return { value: { isCopied: true } }
  })
  on('ui.toast', (_, e) => (toasts.push(e.text), { value: undefined }))
  // A run whose index (0 = first run) has a gate answers when the gate opens.
  const gates = new Map<number, Promise<void>>()
  on('process.run', (_, e) => {
    runs.push({ argv: e.argv, timeoutMs: e.init?.timeoutMs })
    const make = outputs[Math.min(runs.length - 1, outputs.length - 1)]!
    const result = { value: { isStdoutTruncated: false, isStderrTruncated: false, ...make() } }
    const gate = gates.get(runs.length - 1)
    return gate ? gate.then(() => result) : result
  })
  return { registered, opened, runs, copied, toasts, clock, mcpCalls, copyResult, gates }
}

// A promise and the function that resolves it: a gate for a handler that should wait.
const gateOf = (): { gate: Promise<void>; open: () => void } => {
  let open = () => {}
  const gate = new Promise<void>(resolve => {
    open = resolve
  })
  return { gate, open }
}

// Waits (real time, at most about 1 s) until cond is true.
const until = async (cond: () => boolean) => {
  for (let i = 0; i < 200 && !cond(); i++) await new Promise(resolve => setTimeout(resolve, 5))
}

const ok = (output: unknown) => () => ({ exitCode: 0, stdout: JSON.stringify(output), stderr: '' })

// The titles of the listed cards ("1. Title" without the number), in the order drawn.
// The titles of the rows, in the order drawn. Every row has a check box (2026-12-14).
const headings = async (ui: { findAll: (q: { type: 'Button'; text: RegExp }) => Promise<{ text?: string }[]> }) =>
  (await ui.findAll({ type: 'Button', text: /^[☐☑] \d+\. / })).map(f => f.text?.replace(/^[☐☑] \d+\. /, ''))

// The footer line under the cards.
const footerOf = async (ui: { find: (q: { type: 'Text'; text: RegExp }) => Promise<{ text?: string } | undefined> }) =>
  (await ui.find({ type: 'Text', text: /^Son \d+ gün · Gösterilen:/ }))?.text ?? ''

// 2026-11-22 11:22 UTC is 14:22 in Turkey.
const HIT_AT = Date.parse('2026-11-22T11:22:00Z') / 1000

const SEARCH_OUTPUT = {
  generated: ACTIVE,
  query: 'kart akışı',
  words: ['kart', 'akişi'],
  elapsedMs: 9800,
  more: false,
  results: [
    {
      kind: 'session',
      machine: 'mac',
      sessionId: 'aaaaaaaa-1111',
      title: 'Kart akışı',
      folder: '/w/cards',
      orgId: 'org-w',
      account: 'work',
      lastMatch: HIT_AT,
      matches: 5,
      sources: ['transcript', 'not'],
      excerpt: '… kart akışı kararı …',
      handoff: { path: '/w/cards/.claude/k-handoff-aaaaaaaa-1111.md', prompt: 'PROMPT A' },
    },
    {
      kind: 'memory',
      machine: 'ubuntu',
      title: 'kart-notu',
      path: '/h/.claude/projects/-w/memory/kart.md',
      folder: null,
      orgId: null,
      account: null,
      lastMatch: HIT_AT - 3600,
      matches: 1,
      sources: ['memory'],
      excerpt: 'kart akışı memory satırı',
      handoff: null,
    },
  ],
  machines: [
    { name: 'mac', ok: true, error: null, count: 1, unreadable: 2 },
    { name: 'far', ok: false, error: 'sessions.py eski, --search yok. Kurulumu güncelle.', count: 0, unreadable: 0 },
  ],
  notes: [],
  text: 'ARAMA METNİ',
}

const MEMORY_KEY = 'ubuntu:/h/.claude/projects/-w/memory/kart.md'

// The titles of the search cards ("1) Title"), in the order drawn.
const hitTitles = async (ui: { findAll: (q: { type: 'Text'; text: RegExp }) => Promise<{ text?: string }[]> }) =>
  (await ui.findAll({ type: 'Text', text: /^\d+\) / })).map(f => f.text)

test('the command registers on session.start', async ($, on) => {
  const w = world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect(w.registered.length).toBe(1)
  expect(w.registered[0]!.name).toBe('oturum')
  expect(w.registered[0]!.description).toMatch(/oturum/i)
})

test('/oturum runs the script with the flags, opens the pane and returns data.text', async ($, on) => {
  const w = world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const result = await $.command.run(RUN)

  expect(w.runs.length).toBe(1)
  const run = w.runs[0]!
  expect(run.argv[0]).toBe('python3')
  expect(run.argv[1]).toMatch(/\/bin\/sessions\.py$/)
  expect(run.argv.slice(2)).toEqual(['--all', '--json', '--days', '7'])
  expect(run.timeoutMs).toBe(90000)
  expect(w.opened).toEqual([{ id: 'oturum', title: 'Oturumlar' }])
  expect(result.text).toBe('ÖZET METNİ')
})

test('the command answers a short error when the output has no text', async ($, on) => {
  const { text: _text, ...noText } = OUTPUT
  world(on, [ok(noText)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const result = await $.command.run(RUN)

  expect(result.text).toContain('Oturumlar okunamadı')
})

test('the pane lists only sessions with a handoff: bold line, warnings, path, prompt', async ($, on) => {
  world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)

  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })

    expect((await ui.find({ type: 'Text', text: /^Son yenileme \d{4}-11-23 12:05 TR$/ }))?.text).toBeDefined()
    expect(await ui.find({ type: 'Button', key: 'refresh' })).toBeDefined()
    expect(await ui.find({ type: 'Input', key: 'q' })).toBeDefined()
    expect(await ui.find({ type: 'Select', key: 'account' })).toBeDefined()
    expect(await ui.find({ type: 'Select', key: 'machine' })).toBeDefined()
    expect(await ui.find({ type: 'Select', key: 'sort' })).toBeDefined()
    expect(await ui.find({ type: 'Select', key: 'days' })).toBeDefined()

    // Numbered titles, newest handoff first, and the small line under each.
    expect((await ui.findAll({ type: 'Button', text: /^[☐☑] \d+\. / })).map(f => f.text)).toEqual([
      '☐ 1. Zeta işi',
      '☐ 2. Kart akışı',
      '☐ 3. bbbbbbbb',
    ])
    expect(await ui.find({ type: 'Text', text: /^mac · work · son hareket 2026-11-23 11:00 · kapalı$/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 08:35 · kapalı$/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /^ubuntu · personal · / })).toBeDefined()
    // The handoff time is on its own line.
    expect(await ui.find({ type: 'Text', text: /^devir notu 2026-11-23 10:30$/ })).toBeDefined()
    expect(await ui.findAll({ type: 'Text', text: /^devir notu yok$/ })).toHaveLength(0)

    // The folder to open a new session in.
    expect((await ui.find({ type: 'Text', text: /^Klasör: \/w\/cards$/ }))?.text).toBe('Klasör: /w/cards')

    // A session without a handoff is not listed.
    expect(await ui.findAll({ type: 'Text', text: /Notsuz oturum/ })).toHaveLength(0)

    // Warnings: 30 min and 2 h 10 min of later work, one missing detail note.
    expect(await ui.find({ type: 'Text', text: /^⚠ nottan sonra 30 dk daha çalıştı$/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /^⚠ nottan sonra 2 sa 10 dk daha çalıştı$/ })).toBeDefined()
    expect(await ui.findAll({ type: 'Text', text: /nottan sonra/ })).toHaveLength(2)
    expect(await ui.findAll({ type: 'Text', text: /^⚠ detay notu yok$/ })).toHaveLength(1)

    // Path and prompt are not printed: buttons copy them.
    expect(await ui.findAll({ type: 'Text', text: /^Prompt: / })).toHaveLength(0)
    expect(await ui.find({ type: 'Button', key: 'prompt:aaaaaaaa-1111' })).toBeDefined()
    expect(await ui.find({ type: 'Button', key: 'path:aaaaaaaa-1111' })).toBeUndefined()
    expect(await ui.find({ type: 'Button', key: 'folder:aaaaaaaa-1111' })).toBeDefined()
    await ui.unmount()
  }
})

test('the copy buttons put the prompt and the folder on the clipboard', async ($, on) => {
  const w = world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.press({ key: 'prompt:aaaaaaaa-1111' })
  await ui.press({ key: 'folder:aaaaaaaa-1111' })
  expect(w.copied.map(c => c.text)).toEqual([
    'Devam et: kart akışı testleri.',
    '/w/cards',
  ])
  expect(w.toasts).toEqual(['Prompt kopyalandı', 'Klasör kopyalandı'])
  await ui.unmount()
})

test('cards are apart by a blank line, with no separator line', async ($, on) => {
  world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  // Three cards: a blank line between them, no line of "━".
  expect(await ui.findAll({ type: 'Text', text: /━/ })).toHaveLength(0)
  expect(await ui.findAll({ type: 'Text', text: /^ $/ })).toHaveLength(2)
  await ui.unmount()
})

test('the default order is the handoff time, newest first', async ($, on) => {
  world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  const list = await headings(ui)
  expect(list.map(t => t?.split(' · ')[0])).toEqual(['Zeta işi', 'Kart akışı', 'bbbbbbbb'])
  await ui.unmount()
})

test('the sort select changes the order: oldest first, and by name', async ($, on) => {
  world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  await ui.select({ key: 'sort', value: 'handoff-old' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['bbbbbbbb', 'Kart akışı', 'Zeta işi'])

  await ui.select({ key: 'sort', value: 'name' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['bbbbbbbb', 'Kart akışı', 'Zeta işi'])

  await ui.select({ key: 'sort', value: 'handoff-new' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Zeta işi', 'Kart akışı', 'bbbbbbbb'])
  await ui.unmount()
})

test('the search matches the title, the handoff path and the account, in Turkish case rules', async ($, on) => {
  world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  // Title, capital dotted İ and dotless I fold the Turkish way.
  await ui.input({ key: 'q', text: 'KART AKIŞI' })
  await ui.redraw()
  expect((await headings(ui)).length).toBe(1)
  expect(await headings(ui)).toEqual(['Kart akışı'])
  expect(await ui.find({ type: 'Text', text: /Gösterilen: 1 oturum · açık 0 ·/ })).toBeDefined()

  // Handoff path.
  await ui.input({ key: 'q', text: 'z-handoff-dddd' })
  await ui.redraw()
  expect((await headings(ui)).length).toBe(1)
  expect(await headings(ui)).toEqual(['Zeta işi'])

  // Account.
  await ui.input({ key: 'q', text: 'PERSONAL' })
  await ui.redraw()
  expect((await headings(ui)).length).toBe(1)
  expect(await headings(ui)).toEqual(['Zeta işi'])

  // No match, then cleared.
  await ui.input({ key: 'q', text: 'nothing-matches' })
  await ui.redraw()
  expect((await headings(ui)).length).toBe(0)
  expect(await ui.find({ type: 'Text', text: /Gösterilen: 0 oturum · açık 0 ·/ })).toBeDefined()

  await ui.input({ key: 'q', text: '' })
  await ui.redraw()
  expect((await headings(ui)).length).toBe(3)
  await ui.unmount()
})

test('by default the pane shows the account of the session that draws it, Tümü shows all (2026-12-21)', async ($, on) => {
  world(on, [ok(OUTPUT)])
  on('session.id', () => ({ value: 'dddddddd-4444' }))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Zeta işi'])

  await ui.select({ key: 'account', value: '__all' })
  await ui.redraw()
  expect((await headings(ui)).length).toBe(3)

  await ui.select({ key: 'account', value: '__current' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Zeta işi'])
  await ui.unmount()
})

test('without its own session in the list the default account is the one with the newest usage reading', async ($, on) => {
  const reading = (orgId: string, acc: string, measuredAt: number) => ({
    orgId, account: acc, fivePct: 10, fiveReset: null, weekPct: 20, weekReset: null, measuredAt,
  })
  world(on, [ok({ ...OUTPUT, usage: [reading('org-2', 'personal', 100), reading('org-1', 'work', 200)] })])
  on('session.id', () => ({ value: 'not-listed' }))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Kart akışı'])
  await ui.unmount()
})

test('the account and machine filters narrow the list', async ($, on) => {
  world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  await ui.select({ key: 'account', value: 'work' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Kart akışı'])

  // Sessions without an account.
  await ui.select({ key: 'account', value: '__none' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['bbbbbbbb'])

  await ui.select({ key: 'account', value: '__all' })
  await ui.select({ key: 'machine', value: 'ubuntu' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Zeta işi'])
  expect(await ui.find({ type: 'Text', text: /Gösterilen: 1 oturum · açık 0 ·/ })).toBeDefined()

  await ui.select({ key: 'machine', value: 'mac' })
  await ui.redraw()
  expect((await headings(ui)).length).toBe(2)
  await ui.unmount()
})

test('the footer shows the counts, a failed machine and the notes', async ($, on) => {
  world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toBe(
    'Son 7 gün · Gösterilen: 3 oturum · açık 0 · devir notu olmayan kapalı 1 oturum gösterilmedi',
  )
  expect(
    (await ui.find({ type: 'Text', text: /^Hata: broken:/ }))?.text,
  ).toBe('Hata: broken: Permission denied (publickey).')
  expect((await ui.find({ type: 'Text', text: /^Not: / }))?.text).toBe('Not: ubuntu eski sürüm')
  await ui.unmount()
})

test('the footer counts the bot sessions sessions.py left out, on all machines', async ($, on) => {
  const [mac, ubuntu, broken] = OUTPUT.machines
  world(on, [ok({ ...OUTPUT, machines: [{ ...mac, botsHidden: 3 }, { ...ubuntu, botsHidden: 2 }, broken] })])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toBe(
    'Son 7 gün · Gösterilen: 3 oturum · açık 0 · devir notu olmayan kapalı 1 oturum gösterilmedi · bot 5 gizli',
  )
  await ui.unmount()
})

test('the time select runs the script again with the chosen days and keeps them', async ($, on) => {
  const w = world(on, [ok(OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(w.runs.length).toBe(1)

  await ui.select({ key: 'days', value: '30' })
  await ui.redraw()
  expect(w.runs.length).toBe(2)
  expect(w.runs.at(-1)!.argv.slice(2)).toEqual(['--all', '--json', '--days', '30'])
  expect(w.toasts).toContain('Son 30 günün oturumları yükleniyor')
  expect((await ui.find({ type: 'Text', text: /^Son \d+ gün · Gösterilen:/ }))?.text).toBe(
    'Son 30 gün · Gösterilen: 3 oturum · açık 0 · devir notu olmayan kapalı 1 oturum gösterilmedi',
  )

  // The choice stays for the next /oturum.
  await $.command.run(RUN)
  expect(w.runs.at(-1)!.argv.slice(2)).toEqual(['--all', '--json', '--days', '30'])

  // A value that is not an option changes nothing and runs nothing.
  await ui.select({ key: 'days', value: '5' })
  await ui.redraw()
  expect(w.runs.length).toBe(3)
  await ui.unmount()
})

test('the pane without data asks for a refresh', async ($, on) => {
  world(on, [ok(OUTPUT)])
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  expect(await ui.find({ type: 'Text', text: /Henüz veri yok/ })).toBeDefined()
  expect(await ui.find({ type: 'Button', key: 'refresh' })).toBeDefined()
  await ui.unmount()
})

test('the refresh button runs the script again and redraws', async ($, on) => {
  const second = {
    ...OUTPUT,
    machines: [{ ...OUTPUT.machines[0]!, sessions: [{ ...OUTPUT.machines[0]!.sessions[0]!, title: 'Yeni ad' }] }],
  }
  const w = world(on, [ok(OUTPUT), ok(second)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  expect(w.runs.length).toBe(1)

  let expected = 1
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    await ui.press({ key: 'refresh' })
    await ui.redraw()

    expected += 1
    expect(w.runs.length).toBe(expected)
    expect(w.runs.at(-1)!.argv.slice(2)).toEqual(['--all', '--json', '--days', '7'])
    expect(await headings(ui)).toContain('Yeni ad')
    await ui.unmount()
  }
})

test('a process that exits with an error is shown in the pane and the command text', async ($, on) => {
  world(on, [() => ({ exitCode: 2, stdout: '', stderr: '\npython3: can\'t open file\nmore' })])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const result = await $.command.run(RUN)

  expect(result.text).toContain("python3 çıkış kodu 2: python3: can't open file")
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /Hata: python3 çıkış kodu 2/ })).toBeDefined()
  expect(await ui.find({ type: 'Button', key: 'refresh' })).toBeDefined()
  await ui.unmount()
})

test('a process that cannot start does not throw out of the hook', async ($, on) => {
  mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.log', () => ({ value: undefined }))
  // A hook that throws is skipped, so the refusal is spelled { deny }: the call rejects.
  on('process.run', () => ({ deny: 'spawn python3 ENOENT' }))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const result = await $.command.run(RUN)

  expect(result.text).toContain('Oturumlar okunamadı')
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /Hata: / })).toBeDefined()
  await ui.unmount()
})

test('output that is not JSON is an error, not a crash', async ($, on) => {
  world(on, [() => ({ exitCode: 0, stdout: 'hello', stderr: '' })])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const result = await $.command.run(RUN)

  expect(result.text).toContain('JSON değil')
})

test('a drawing for another pane goes to the engine', async ($, on) => {
  world(on, [ok(OUTPUT)])
  on('ui.render', ($, e) => {
    const { Text } = $.ui.resolve(e)

    return <Text>engine</Text>
  })
  const ui = await $.ui.mount({ ...PANE, requestId: 'other', surface: 'desktop' })

  expect((await ui.find({ type: 'Text', text: /engine/ }))?.text).toBe('engine')
  await ui.unmount()
})

// Live peers as ListAgents answers them. "Kart akışı" pairs with a session that has a handoff,
// "Notsuz oturum" with one that has none, "Yalnız peer" with no session. The offline "Zeta işi"
// is left out, so that session stays closed.
const AGENTS = {
  listing: 'x',
  sections: [
    {
      kind: 'peers',
      total: 4,
      rows: [
        { name: 'Kart akışı', ref: 'k1', type: 'remote_control', status: 'idle' },
        { name: 'Notsuz oturum', ref: 'n1', type: 'interactive', status: 'running' },
        { name: 'Zeta işi', ref: 'z1', type: 'interactive', status: 'offline' },
      ],
    },
    { kind: 'local', total: 1, rows: [{ name: 'Yalnız peer', ref: 'p1', status: 'idle' }] },
  ],
}

type Delivery = { isDelivered: true } | { isDelivered: false; reason: string }

// The bulk world: the base world, ListAgents answered by `agents`, and sends answered per target.
const bulkWorld = (
  on: On,
  agents: unknown,
  deliver: (
    to: string,
  ) => Delivery | Promise<Delivery> = () => ({ isDelivered: true }),
  output: unknown = OUTPUT,
  archive: () => unknown = NO_ARCHIVE,
) => {
  // An array of outputs answers one per sessions.py run; the last one repeats.
  const w = world(on, Array.isArray(output) ? output.map(ok) : [ok(output)], archive)
  const sends: { to: unknown; text: string }[] = []
  const calls = { agents: 0 }
  on('tool.call', () => {
    calls.agents += 1
    return typeof agents === 'string' ? { deny: agents } : { result: agents as never }
  })
  on('session.send', (_, e) => {
    sends.push({ to: e.to, text: e.text })
    return deliver(e.to)
  })
  return { ...w, sends, calls }
}

// /oturum loads the sessions and the live peers, then the pane is drawn.
const openBulk = async ($: Parameters<TestBody>[0], _on: On) => {
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  return $.ui.mount({ ...PANE, surface: 'desktop' })
}

// The labels of the check box buttons, in the order drawn.
const peerButtons = async (ui: { findAll: (q: { type: 'Button'; text: RegExp }) => Promise<{ text?: string }[]> }) =>
  (await ui.findAll({ type: 'Button', text: /^[☐☑] \d+\. / })).map(b => b.text)

const handoffOf = (written: number) => ({
  path: '/p/.claude/h.md',
  prompt: 'p',
  writtenAt: written,
  title: 'Devir',
  readFirst: null,
  detail: file('/p/.claude/h.detay.md', true),
  dump: file('/d/h.transcript.md', false),
})

const sessionOf = (id: string, title: string, last: number, written: number | null) => ({
  sessionId: id,
  title,
  cwd: '/w/x',
  project: 'x',
  gitBranch: null,
  orgId: null,
  account: null,
  lastActivity: last,
  sizeBytes: 1,
  cwdExists: true,
  handoff: written === null ? null : handoffOf(written),
})

const outputWith = (sessions: unknown[]) => ({
  ...OUTPUT,
  machines: [{ name: 'mac', ok: true, error: null, sessions }],
})

test('every row gets a check box: open, offline and closed (2026-12-14, for the copy)', async ($, on) => {
  bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  // Peer-only row first (newest), then the paired sessions and the closed ones.
  expect(await peerButtons(ui)).toEqual(['☐ 1. Yalnız peer', '☐ 2. Zeta işi', '☐ 3. Kart akışı', '☐ 4. Notsuz oturum', '☐ 5. bbbbbbbb'])
  // Zeta is offline without a Desktop session: its box goes by its transcript, not by a peer key.
  expect(await ui.find({ type: 'Button', key: 'pick:Zeta işi [z1]' })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /^Her satırda kutu var\. Devir isteği açık oturumlara/ })).toBeDefined()
  // Zeta is listed but offline: not "kapalı", and the hint says what to do.
  expect(await ui.find({ type: 'Text', text: /^ubuntu · personal · son hareket .* · bağlantı yok \(Yenile'yi dene\)$/ })).toBeDefined()
  await ui.unmount()
})

test('an offline peer makes the pane read ListAgents once more after 10 s, only once', async ($, on) => {
  const w = bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)
  const before = w.calls.agents

  await w.clock.advance(9_000)
  expect(w.calls.agents).toBe(before)
  await w.clock.advance(1_000)
  expect(w.calls.agents).toBe(before + 1)
  // Zeta is still offline at the second read, but no third read follows.
  await w.clock.advance(30_000)
  expect(w.calls.agents).toBe(before + 1)
  await ui.unmount()
})

test('without an offline peer the pane still reads ListAgents once more after 10 s, only once', async ($, on) => {
  const live = { sections: [{ kind: 'peers', total: 1, rows: [{ name: 'Kart akışı', ref: 'k1', type: 'remote_control', status: 'idle' }] }] }
  const w = bulkWorld(on, live)
  const ui = await openBulk($, on)
  const before = w.calls.agents

  await w.clock.advance(10_000)
  expect(w.calls.agents).toBe(before + 1)
  await w.clock.advance(30_000)
  expect(w.calls.agents).toBe(before + 1)
  await ui.unmount()
})

test('an open session where the user typed nothing is hidden and counted', async ($, on) => {
  const mac = OUTPUT.machines[0]!
  const empty = { ...mac.sessions[2]!, hasPrompt: false }
  const out = { ...OUTPUT, machines: [{ ...mac, sessions: [mac.sessions[0]!, mac.sessions[1]!, empty] }, ...OUTPUT.machines.slice(1)] }
  bulkWorld(on, AGENTS, undefined, out)
  const ui = await openBulk($, on)

  expect(await headings(ui)).not.toContain('Notsuz oturum')
  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toBe(
    'Son 7 gün · Gösterilen: 4 oturum · açık 2 · devir notu olmayan kapalı 0 oturum gösterilmedi · geçmişi olmayan açık 1 gizli',
  )
  await ui.unmount()
})

test('an offline peer without a Desktop session has a box for the copy and "Tümünü seç" leaves it out', async ($, on) => {
  bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  await ui.press({ key: 'all' })
  await ui.redraw()
  expect(await peerButtons(ui)).toEqual(['☑ 1. Yalnız peer', '☐ 2. Zeta işi', '☑ 3. Kart akışı', '☑ 4. Notsuz oturum', '☐ 5. bbbbbbbb'])
  expect(await ui.find({ type: 'Button', text: /Seçilenler için devir notu yazdır \(3\)/ })).toBeDefined()
  await ui.unmount()
})

test('a peer without a session shows its type and ref, and busy says meşgul', async ($, on) => {
  bulkWorld(on, {
    listing: 'x',
    sections: [
      {
        kind: 'peers',
        total: 3,
        rows: [
          { name: 'dba-e2', ref: 'e2', type: 'remote_control', status: 'busy' },
          { name: 'Bot işi', type: 'sdk', status: 'idle' },
          { name: 'Türsüz', status: 'idle' },
        ],
      },
    ],
  })
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Text', text: /^tür Remote Control · ref e2 · kaydı bulunamadı, ad eşleşmedi · meşgul$/ })).toBeDefined()
  // An unknown type is shown as it is. A row without a ref has no ref part.
  expect(await ui.find({ type: 'Text', text: /^tür sdk · kaydı bulunamadı, ad eşleşmedi · boşta$/ })).toBeDefined()
  // No type: the section kind is shown.
  expect(await ui.find({ type: 'Text', text: /^tür peers · kaydı bulunamadı, ad eşleşmedi · boşta$/ })).toBeDefined()
  await ui.unmount()
})

test('a closed session without a Desktop session has a box for the copy and says kapalı', async ($, on) => {
  bulkWorld(on, { listing: '', sections: [] })
  const ui = await openBulk($, on)

  expect(await peerButtons(ui)).toEqual(['☐ 1. Zeta işi', '☐ 2. Kart akışı', '☐ 3. bbbbbbbb'])
  expect(await ui.findAll({ type: 'Text', text: / · kapalı$/ })).toHaveLength(3)
  expect(await ui.findAll({ type: 'Text', text: / · (boşta|çalışıyor)$/ })).toHaveLength(0)
  await ui.unmount()
})

test('a deny from ListAgents shows an error text and the closed rows stay', async ($, on) => {
  bulkWorld(on, 'no access')
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Text', text: /^Oturum listesi alınamadı: no access$/ })).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: / · (boşta|çalışıyor|meşgul)$/ })).toHaveLength(0)
  expect((await headings(ui)).length).toBe(3)
  await ui.unmount()
})

test('a live peer is paired with the session of the same title and gets a box', async ($, on) => {
  bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Text', text: /^mac · work · son hareket 2026-11-23 11:00 · boşta$/ })).toBeDefined()
  // The paired row keeps its handoff data and buttons, and is not listed twice.
  expect(await ui.find({ type: 'Text', text: /^devir notu 2026-11-23 10:30$/ })).toBeDefined()
  expect(await ui.find({ type: 'Button', key: 'prompt:aaaaaaaa-1111' })).toBeDefined()
  expect((await headings(ui)).filter(t => t === 'Kart akışı')).toHaveLength(1)
  expect((await ui.find({ type: 'Button', key: 'pick:Kart akışı [k1]' }))?.text).toBe('☐ 3. Kart akışı')
  await ui.unmount()
})

test('a session without a handoff becomes a row when a live peer pairs with it', async ($, on) => {
  bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 11:00 · çalışıyor$/ })).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: /^devir notu yok$/ })).toHaveLength(1)
  // No handoff, so no copy buttons.
  expect(await ui.find({ type: 'Button', key: 'prompt:cccccccc-3333' })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen: 5 oturum · açık 3 · devir notu olmayan kapalı 0 oturum/ })).toBeDefined()
  await ui.unmount()
})

test('a live peer without a session is a row with an unknown last activity', async ($, on) => {
  bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  // No type on the row: the section kind names it.
  expect(await ui.find({ type: 'Text', text: /^tür yerel · ref p1 · kaydı bulunamadı, ad eşleşmedi · boşta$/ })).toBeDefined()
  expect(await ui.find({ type: 'Button', key: 'pick:Yalnız peer [p1]' })).toBeDefined()
  // Machine and account filters hide it: its machine and account are unknown.
  await ui.select({ key: 'machine', value: 'mac' })
  await ui.redraw()
  expect(await ui.find({ type: 'Button', key: 'pick:Yalnız peer [p1]' })).toBeUndefined()
  await ui.unmount()
})

test('two live peers with the same name pair with the two newest sessions', async ($, on) => {
  const two = outputWith([
    sessionOf('dd1', 'Çift', ACTIVE - 3600, null),
    sessionOf('dd2', 'Çift', ACTIVE, null),
    sessionOf('dd3', 'Çift', ACTIVE - 7200, null),
  ])
  const agents = {
    listing: '',
    sections: [
      {
        kind: 'peers',
        total: 2,
        rows: [
          { name: 'Çift', ref: 'a1', status: 'idle' },
          { name: 'Çift', ref: 'a2', status: 'running' },
        ],
      },
    ],
  }
  bulkWorld(on, agents, undefined, two)
  const ui = await openBulk($, on)

  // First peer (idle) pairs with the newest session (11:00), second (running) with 10:00.
  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 11:00 · boşta$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 10:00 · çalışıyor$/ })).toBeDefined()
  expect(await peerButtons(ui)).toEqual(['☐ 1. Çift', '☐ 2. Çift'])
  // The oldest session has no peer and no handoff: not shown.
  expect(await ui.find({ type: 'Text', text: /devir notu olmayan kapalı 1 oturum/ })).toBeDefined()
  await ui.unmount()
})

// A transcript that a running process holds (sessions.py live).
const liveAs = (name: string, host: string | null, updatedAt: number) => ({ live: { name, host, updatedAt } })
const peersNamed = (...rows: { name: string; ref: string }[]) => ({
  listing: '',
  sections: [{ kind: 'peers', total: rows.length, rows: rows.map(r => ({ ...r, status: 'idle' })) }],
})
const deskAt = (id: string, title: string, lastS: number) => ({
  sessionId: id,
  title,
  cwd: '/w/x',
  isArchived: false,
  lastActivityAt: new Date(lastS * 1000).toISOString(),
})

// Seen 2026-12-14: the peer went to a newer empty transcript of the same title, and the
// session's own row lost its box and said "eski kopya".
test('a live peer pairs with the transcript its process holds, not with a newer one of the same title', async ($, on) => {
  const out = outputWith([
    { ...sessionOf('k-live', 'Kurallar', ACTIVE - 7200, WRITTEN), ...liveAs('Kurallar', 'local_k', ACTIVE) },
    { ...sessionOf('k-empty', 'Kurallar', ACTIVE, null), hasPrompt: false },
    sessionOf('k-note', 'Kurallar', ACTIVE - 3600, WRITTEN - 86400),
  ])
  bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, out)
  const ui = await openBulk($, on)

  expect((await ui.find({ type: 'Button', key: 'pick:Kurallar [r1]' }))?.text).toBe('☐ 2. Kurallar')
  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 09:00 · boşta$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 10:00 · kapalı$/ })).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: / · eski kopya$/ })).toHaveLength(0)
  expect(await footerOf(ui)).not.toContain('eski kopya')
  await ui.unmount()
})

test('a transcript that went on after /clear is not taken first even when the registry still names it', async ($, on) => {
  const out = outputWith([
    { ...sessionOf('c-old', 'Kurallar', ACTIVE - 3600, WRITTEN), firstActivity: ACTIVE - 7200, ...liveAs('Kurallar', 'local_k', ACTIVE) },
    { ...sessionOf('c-new', 'Kurallar', ACTIVE, null), firstActivity: ACTIVE - 3600 + 30 },
  ])
  bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, out)
  const ui = await openBulk($, on)

  expect(await peerButtons(ui)).toEqual(['☐ 1. Kurallar'])
  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 11:00 · boşta$/ })).toBeDefined()
  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toContain('/clear öncesi 1 gizli')
  await ui.unmount()
})

// Seen 2026-12-14: a new Desktop session with the same title and folder started 4 min after
// the old one's last write, and the old one was hidden as "/clear öncesi".
test('two transcripts that processes of two Desktop sessions hold are not a /clear chain', async ($, on) => {
  const out = outputWith([
    { ...sessionOf('r-old', 'RDS', ACTIVE - 3600, WRITTEN - 3600), firstActivity: ACTIVE - 90000, ...liveAs('RDS', 'local_a', ACTIVE - 3600) },
    { ...sessionOf('r-new', 'RDS', ACTIVE, null), firstActivity: ACTIVE - 3600 + 250, ...liveAs('RDS', 'local_b', ACTIVE) },
  ])
  bulkWorld(on, peersNamed({ name: 'RDS', ref: 'r1' }), undefined, out)
  const ui = await openBulk($, on)

  expect((await ui.find({ type: 'Button', key: 'pick:RDS [r1]' }))?.text).toBe('☐ 1. RDS')
  expect(await headings(ui)).toEqual(['RDS', 'RDS'])
  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 10:00 · kapalı$/ })).toBeDefined()
  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).not.toContain('/clear öncesi')
  await ui.unmount()
})

test('a transcript whose process runs matches its own Desktop session by id, however far the times', async ($, on) => {
  const out = outputWith([{ ...sessionOf('r-old', 'RDS', ACTIVE - 3600, WRITTEN - 3600), ...liveAs('RDS', 'local_a', ACTIVE - 3600) }])
  const desk = archiveOf([deskAt('local_a', 'RDS', ACTIVE - 3 * 86400), deskAt('local_b', 'RDS', ACTIVE)])
  bulkWorld(on, peersNamed(), undefined, out, desk)
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_a' })).toBeDefined()
  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_b' })).toBeUndefined()
  await ui.unmount()
})

test('a closed row with a Desktop session of its own is not an old copy', async ($, on) => {
  const out = outputWith([sessionOf('o-old', 'Zeta', ACTIVE - 7200, WRITTEN - 7200), sessionOf('o-new', 'Zeta', ACTIVE, WRITTEN)])
  const desk = archiveOf([deskAt('local_o', 'Zeta', ACTIVE - 7200 + 30), deskAt('local_n', 'Zeta', ACTIVE + 30)])
  world(on, [ok(out)], desk)
  const ui = await openBulk($, on)

  expect(await ui.findAll({ type: 'Text', text: / · eski kopya$/ })).toHaveLength(0)
  expect(await footerOf(ui)).not.toContain('eski kopya')
  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_o' })).toBeDefined()
  await ui.unmount()
})

test('a running transcript with its own Desktop session leaves the other one to an older closed row', async ($, on) => {
  const out = outputWith([
    sessionOf('o-old', 'Zeta', ACTIVE - 7200, WRITTEN - 7200),
    { ...sessionOf('o-new', 'Zeta', ACTIVE, WRITTEN), ...liveAs('Zeta', 'local_n', ACTIVE) },
  ])
  const desk = archiveOf([deskAt('local_o', 'Zeta', ACTIVE - 3 * 86400), deskAt('local_n', 'Zeta', ACTIVE + 30)])
  world(on, [ok(out)], desk)
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_o' })).toBeDefined()
  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_n' })).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: / · eski kopya$/ })).toHaveLength(0)
  expect(await footerOf(ui)).not.toContain('eski kopya')
  await ui.unmount()
})

test('a running transcript whose Desktop session is not in the list takes no other one of its title', async ($, on) => {
  const out = outputWith([{ ...sessionOf('r-run', 'RDS', ACTIVE, WRITTEN), ...liveAs('RDS', 'local_gone', ACTIVE) }])
  bulkWorld(on, peersNamed(), undefined, out, archiveOf([deskAt('local_x', 'RDS', ACTIVE + 30)]))
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_x' })).toBeUndefined()
  await ui.unmount()
})

// ListAgents does not list the session that draws the pane.
test('the session that draws the pane says "bu oturum" and leaves a peer of its name to another row', async ($, on) => {
  const out = outputWith([
    { ...sessionOf('self-id', 'Kurallar', ACTIVE, null), hasPrompt: true },
    sessionOf('k-other', 'Kurallar', ACTIVE - 3600, WRITTEN),
  ])
  bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, out)
  on('session.id', () => ({ value: 'self-id' }))
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 11:00 · bu oturum$/ })).toBeDefined()
  expect((await ui.find({ type: 'Button', key: 'pick:Kurallar [r1]' }))?.text).toBe('☐ 2. Kurallar')
  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 10:00 · boşta$/ })).toBeDefined()
  await ui.unmount()
})

test('the pane still draws when the id of its own session cannot be read', async ($, on) => {
  const out = outputWith([
    { ...sessionOf('self-id', 'Kurallar', ACTIVE, null), hasPrompt: true },
    sessionOf('k-other', 'Kurallar', ACTIVE - 3600, WRITTEN),
  ])
  bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, out)
  on('session.id', () => {
    throw new Error('no id')
  })
  const ui = await openBulk($, on)

  expect((await ui.find({ type: 'Button', key: 'pick:Kurallar [r1]' }))?.text).toBe('☐ 1. Kurallar')
  expect(await ui.findAll({ type: 'Text', text: / · bu oturum$/ })).toHaveLength(0)
  await ui.unmount()
})

// What ListAgents answers can change between reads: the test changes `sections`.
type Agents = { listing: string; sections: unknown[] }
const peerSection = (name: string, ref: string) => ({ kind: 'peers', total: 1, rows: [{ name, ref, status: 'idle' }] })

// Seen 2026-12-14: 16 sessions were picked and the copy left some out.
test('a picked closed row stays picked when it wakes and gets a peer, and the copy keeps it', async ($, on) => {
  const ag: Agents = { listing: '', sections: [] }
  const out = outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)])
  const w = bulkWorld(on, ag, undefined, out, archiveOf([deskAt('local_k', 'Kurallar', ACTIVE + 30)]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:desk:local_k' })
  await ui.redraw()
  expect(await peerButtons(ui)).toEqual(['☑ 1. Kurallar'])

  ag.sections = [peerSection('Kurallar', 'r1')]
  await ui.press({ key: 'refresh' })
  await ui.redraw()
  expect((await ui.find({ type: 'Button', key: 'pick:Kurallar [r1]' }))?.text).toBe('☑ 1. Kurallar')
  expect(await ui.find({ type: 'Button', text: 'Seçilenlerin bilgilerini kopyala (1)' })).toBeDefined()
  await ui.press({ key: 'copy-picked' })
  expect(w.copied.at(-1)!.text).toContain('Oturum ismi: Kurallar')
  await ui.unmount()
})

test('a picked open row stays picked when a ListAgents read leaves its peer out', async ($, on) => {
  const ag: Agents = { listing: '', sections: [peerSection('Kurallar', 'r1')] }
  bulkWorld(on, ag, undefined, outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })

  ag.sections = []
  await ui.press({ key: 'refresh' })
  await ui.redraw()
  expect(await peerButtons(ui)).toEqual(['☑ 1. Kurallar'])
  expect(await ui.find({ type: 'Text', text: / · kapalı$/ })).toBeDefined()

  ag.sections = [peerSection('Kurallar', 'r1')]
  await ui.press({ key: 'refresh' })
  await ui.redraw()
  expect((await ui.find({ type: 'Button', key: 'pick:Kurallar [r1]' }))?.text).toBe('☑ 1. Kurallar')
  await ui.unmount()
})

test('the count is of picked rows: a pick whose row is gone does not count', async ($, on) => {
  const ag: Agents = { listing: '', sections: [peerSection('Yalnız', 'y1')] }
  const w = bulkWorld(on, ag, undefined, outputWith([sessionOf('a1', 'A işi', ACTIVE, WRITTEN)]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Yalnız [y1]' })
  await ui.redraw()
  expect(await ui.find({ type: 'Button', text: 'Seçilenlerin bilgilerini kopyala (1)' })).toBeDefined()

  ag.sections = []
  await ui.press({ key: 'refresh' })
  await ui.redraw()
  expect(await ui.find({ type: 'Button', text: 'Seçilenlerin bilgilerini kopyala (0)' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: "1 seçili oturum listede yok. Yenile'ye bas veya seçimi temizle." })).toBeDefined()
  // The copy reads the notes again before it says that the pick is gone.
  const runs = w.runs.length
  await w.clock.advance(16_000)
  await ui.press({ key: 'copy-picked' })
  expect(w.runs.length).toBe(runs + 1)
  expect(w.copied).toHaveLength(0)
  expect(w.toasts.at(-1)).toBe('Seçilen oturumlar listede yok (1). Kopyalanmadı.')
  await ui.press({ key: 'send' })
  expect(w.sends).toHaveLength(0)
  expect(w.toasts.at(-1)).toBe("Seçilen oturumlar listede yok (1). Yenile'ye bas.")
  await ui.unmount()
})

test('a picked row that no request reaches is listed as not sent, and no read follows', async ($, on) => {
  const out = outputWith([
    { ...sessionOf('self-id', 'Panel', ACTIVE, WRITTEN), hasPrompt: true },
    sessionOf('k-x', 'Kapalı iş', ACTIVE - 3600, WRITTEN),
  ])
  const w = bulkWorld(on, { listing: '', sections: [] }, undefined, out)
  on('session.id', () => ({ value: 'self-id' }))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:sess:mac:self-id' })
  await ui.press({ key: 'pick:sess:mac:k-x' })
  await ui.redraw()
  await ui.press({ key: 'send' })
  await ui.redraw()

  expect(w.sends).toHaveLength(0)
  expect(w.toasts.at(-1)).toBe('0 gönderildi, 2 gönderilemedi: "Panel", "Kapalı iş"')
  expect(await ui.find({ type: 'Text', text: 'gönderilemedi: paneli açan oturum, devir notunu bu oturumda iste' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'gönderilemedi: ulaşılamıyor: açık değil, Desktop listesinde de yok' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'Devir isteği hiçbir oturuma gönderilemedi (2): "Panel" (paneli açan oturum, devir notunu bu oturumda iste), "Kapalı iş" (ulaşılamıyor: açık değil, Desktop listesinde de yok)' })).toBeDefined()
  const runs = w.runs.length
  await w.clock.advance(60_000)
  expect(w.runs.length).toBe(runs)
  await ui.unmount()
})

test('the not-sent part names at most 3 sessions, then "+N daha" (2026-12-21)', async ($, on) => {
  const names = ['Bir', 'İki', 'Üç', 'Dört', 'Beş']
  const out = outputWith(names.map((t, i) => sessionOf(`k-${i}`, t, ACTIVE - 3600 * (i + 1), WRITTEN)))
  const w = bulkWorld(on, { listing: '', sections: [] }, undefined, out)
  const ui = await openBulk($, on)
  for (let i = 0; i < names.length; i++) await ui.press({ key: `pick:sess:mac:k-${i}` })
  await ui.redraw()
  await ui.press({ key: 'send' })
  await ui.redraw()

  expect(w.toasts.at(-1)).toBe('0 gönderildi, 5 gönderilemedi: "Bir", "İki", "Üç" +2 daha')
  const why = 'ulaşılamıyor: açık değil, Desktop listesinde de yok'
  expect(
    await ui.find({ type: 'Text', text: `Devir isteği hiçbir oturuma gönderilemedi (5): "Bir" (${why}), "İki" (${why}), "Üç" (${why}) +2 daha` }),
  ).toBeDefined()
  await ui.unmount()
})

// NOW is 12:05 in Turkey.
test('after a send the pane reads the notes every 10 s and says when all are written', async ($, on) => {
  const before = outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)])
  const after = outputWith([sessionOf('k1', 'Kurallar', NOW / 1000 + 40, NOW / 1000 + 30)])
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, [before, before, after])
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await ui.press({ key: 'send' })
  await ui.redraw()
  // 30 min of work after the note: the session may not only touch it.
  expect(w.sends[0]!.text).not.toContain('[oturum:not-guncel]')
  expect(w.sends[0]!.text).not.toContain("'touch -c'")
  expect(await ui.find({ type: 'Text', text: /^devir isteği gönderildi 12:05 TR · not bekleniyor$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: "Devir notu yazdırma sürüyor: 0/1 yazıldı. Panel notları 10 sn'de bir okuyor." })).toBeDefined()
  // A copy now says which note is not in yet.
  await ui.press({ key: 'copy-picked' })
  expect(w.toasts.at(-1)).toBe('Seçilenlerin bilgileri kopyalandı (1 oturum) · 1 oturumun notu henüz yazılmadı')

  await w.clock.advance(10_000)
  await ui.redraw()
  expect(w.runs.length).toBe(2)
  expect(w.toasts).not.toContain('Devir notu yazdırma bitti (1/1)')
  await w.clock.advance(10_000)
  await ui.redraw()
  expect(w.runs.length).toBe(3)
  expect(w.toasts.at(-1)).toBe('Devir notu yazdırma bitti (1/1)')
  expect(await ui.find({ type: 'Text', text: /^devir isteği gönderildi 12:05 TR · not yazıldı 12:05 TR$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'Devir notu yazdırma bitti: 1/1 yazıldı' })).toBeDefined()
  await w.clock.advance(120_000)
  expect(w.runs.length).toBe(3)
  await ui.unmount()
})

test('a note that does not come in 20 min ends the reads with a toast that says so', async ($, on) => {
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await ui.press({ key: 'send' })

  await w.clock.advance(20 * 60_000)
  await ui.redraw()
  expect(w.toasts.at(-1)).toBe('Devir notu yazdırma bitti: 0/1 yazıldı, 1 oturum 20 dk içinde yazmadı')
  expect(await ui.find({ type: 'Text', text: /^devir isteği gönderildi 12:05 TR · 20 dk içinde not yazılmadı$/ })).toBeDefined()
  const runs = w.runs.length
  await w.clock.advance(60_000)
  expect(w.runs.length).toBe(runs)
  await ui.unmount()
})

test('the copy reads the notes again first, unless the last read is new', async ($, on) => {
  const old = outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)])
  const fresh = outputWith([{ ...sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN), handoff: { ...handoffOf(WRITTEN + 60), prompt: 'yeni not' } }])
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, [old, fresh])
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await w.clock.advance(16_000)

  await ui.press({ key: 'copy-picked' })
  expect(w.runs.length).toBe(2)
  expect(w.toasts).toContain('Devir notları yeniden okunuyor')
  expect(w.copied.at(-1)!.text).toContain('Prompt: yeni not')
  expect(w.toasts.at(-1)).toBe('Seçilenlerin bilgileri kopyalandı (1 oturum)')
  // A second press right after copies at once.
  await ui.press({ key: 'copy-picked' })
  expect(w.runs.length).toBe(2)
  await ui.unmount()
})

test('a check box picks and unpicks, and the count follows', async ($, on) => {
  bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  expect(await peerButtons(ui)).toContain('☑ 3. Kart akışı')
  expect(await ui.find({ type: 'Button', text: /\(1\)$/ })).toBeDefined()

  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  expect(await peerButtons(ui)).toContain('☐ 3. Kart akışı')
  expect(await ui.find({ type: 'Button', text: /\(0\)$/ })).toBeDefined()
  await ui.unmount()
})

test('"Tümünü seç" picks only the live rows and "Seçimi temizle" clears', async ($, on) => {
  bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  await ui.press({ key: 'all' })
  await ui.redraw()
  const labels = await peerButtons(ui)
  expect(labels).toHaveLength(5)
  expect(labels.filter(l => l?.startsWith('☑'))).toHaveLength(3)
  // Three live rows, not the five rows shown.
  expect(await ui.find({ type: 'Button', text: /\(3\)$/ })).toBeDefined()

  await ui.press({ key: 'clear' })
  await ui.redraw()
  expect((await peerButtons(ui)).every(l => l?.startsWith('☐'))).toBe(true)
  await ui.unmount()
})

test('the send button is dim with nothing picked and not dim with one picked', async ($, on) => {
  bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  expect((await ui.find({ type: 'Button', key: 'send' }))?.props.dimColor).toBe(true)
  expect((await ui.find({ type: 'Button', key: 'send' }))?.text).toBe('Seçilenler için devir notu yazdır (0)')

  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  const after = await ui.find({ type: 'Button', key: 'send' })
  expect(after?.props.dimColor).toBeFalsy()
  expect(after?.props.variant).toBe('primary')
  await ui.unmount()
})

test('the send button sends to "Name [ref]" with the marker and the name', async ($, on) => {
  const w = bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.press({ key: 'pick:Yalnız peer [p1]' })
  await ui.redraw()
  await ui.press({ key: 'send' })
  await ui.redraw()

  // List order: the peer-only row is the newest, so it is first in the pane. Sends follow the
  // peers list order (ListAgents order).
  expect(w.sends.map(s => s.to)).toEqual(['Kart akışı [k1]', 'Yalnız peer [p1]'])
  expect(w.sends[0]!.text).toContain('[oturum:toplu-devir]')
  expect(w.sends[0]!.text).toContain('Kart akışı-handoff-')
  expect(w.sends[0]!.text).toContain('# Kart akışı — devir notu')
  expect(w.toasts.at(-1)).toBe('2 oturuma gönderildi')
  expect(await ui.findAll({ type: 'Text', text: /^devir isteği gönderildi \d{2}:\d{2} TR · not bekleniyor$/ })).toHaveLength(1)
  // The peer without a transcript: the pane cannot see its note.
  expect(await ui.findAll({ type: 'Text', text: /^devir isteği gönderildi \d{2}:\d{2} TR · not izlenemiyor$/ })).toHaveLength(1)
  await ui.unmount()
})

test('a failed send records the reason and the toast counts both', async ($, on) => {
  const w = bulkWorld(on, AGENTS, to =>
    to.startsWith('Notsuz') ? { isDelivered: false, reason: 'recipient gone' } : { isDelivered: true },
  )
  const ui = await openBulk($, on)

  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.press({ key: 'pick:Notsuz oturum [n1]' })
  await ui.redraw()
  await ui.press({ key: 'send' })
  await ui.redraw()

  expect(w.sends).toHaveLength(2)
  expect(w.toasts.at(-1)).toBe('1 gönderildi, 1 gönderilemedi: "Notsuz oturum"')
  expect(await ui.find({ type: 'Text', text: /^gönderilemedi: recipient gone$/ })).toBeDefined()
  await ui.unmount()
})

test('with nothing picked the send button sends nothing and says so', async ($, on) => {
  const w = bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  await ui.press({ key: 'send' })
  expect(w.sends).toHaveLength(0)
  expect(w.toasts.at(-1)).toBe('Önce oturum seç')
  await ui.unmount()
})

test('the copy button puts a transfer text of the picked sessions on the clipboard', async ($, on) => {
  const w = bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.press({ key: 'pick:Notsuz oturum [n1]' })
  await ui.redraw()
  expect(await ui.find({ type: 'Button', text: 'Seçilenlerin bilgilerini kopyala (2)' })).toBeDefined()
  await ui.press({ key: 'copy-picked' })

  const text = w.copied.at(-1)!.text
  const [head, ...blocks] = text.split('\n\n')
  expect(head).toBe(TRANSFER_HEAD)
  expect(blocks).toHaveLength(2)
  for (const block of blocks) {
    const lines = block.split('\n')
    expect(lines).toHaveLength(4)
    expect(lines[0]).toMatch(/^Oturum ismi: /)
    expect(lines[1]).toMatch(/^Makine: /)
    expect(lines[2]).toMatch(/^Klasör: /)
    expect(lines[3]).toMatch(/^Prompt: /)
  }
  expect(text).toContain('Oturum ismi: Kart akışı\nMakine: mac\nKlasör: /w/cards\n')
  expect(text).toContain('Oturum ismi: Notsuz oturum')
  expect(text).toContain(`Prompt: devir notu yok. Transcript: ${TRANSCRIPT_N}`)
  expect(w.toasts.at(-1)).toBe('Seçilenlerin bilgileri kopyalandı (2 oturum) · okunamayan makine: broken')
  await ui.unmount()
})

test('with nothing picked the copy button copies nothing, says so and is dim', async ($, on) => {
  const w = bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)

  const button = await ui.find({ type: 'Button', text: 'Seçilenlerin bilgilerini kopyala (0)' })
  expect(button?.props.dimColor).toBe(true)
  await ui.press({ key: 'copy-picked' })
  expect(w.copied).toHaveLength(0)
  expect(w.toasts.at(-1)).toBe('Önce oturum seç')
  await ui.unmount()
})

test('Yenile runs the script and lists the live peers again', async ($, on) => {
  const w = bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)
  expect(w.calls.agents).toBe(1)
  expect(w.runs.length).toBe(1)

  await ui.press({ key: 'refresh' })
  await ui.redraw()
  expect(w.calls.agents).toBe(2)
  expect(w.runs.length).toBe(2)
  await ui.unmount()
})

test('the list is sorted by last activity, not by handoff time', async ($, on) => {
  // A: newer handoff, older activity. B: older handoff, newer activity.
  const out = outputWith([
    sessionOf('sa', 'A işi', WRITTEN + 1100, WRITTEN + 1000),
    sessionOf('sb', 'B işi', WRITTEN + 5000, WRITTEN),
  ])
  bulkWorld(on, { listing: '', sections: [{ kind: 'peers', total: 1, rows: [{ name: 'Yalnız', ref: 'y1', status: 'idle' }] }] }, undefined, out)
  const ui = await openBulk($, on)

  // The peer-only row counts as the newest.
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Yalnız', 'B işi', 'A işi'])
  expect((await ui.find({ type: 'Button', key: 'pick:Yalnız [y1]' }))?.text).toBe('☐ 1. Yalnız')
  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 10:48 · kapalı$/ })).toBeDefined()

  await ui.select({ key: 'sort', value: 'handoff-old' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0]).filter(t => t !== 'Yalnız')).toEqual(['A işi', 'B işi'])
  await ui.unmount()
})

// Pairing by elimination: Remote Control peers whose name matches no session title.
const remotePeers = (...names: string[]) => ({
  sections: [
    {
      kind: 'peers',
      total: names.length,
      rows: names.map((name, i) => ({ name, ref: `r${i + 1}`, type: 'remote_control', status: 'idle' })),
    },
  ],
})
const KANBAN = () => sessionOf('sk', 'Kanban işi', WRITTEN + 1100, WRITTEN)
const remoteDeskRow = (id: string, title: string) => deskRow(id, title, '/w/x', { remoteControlActive: true })
const titlesOf = async (ui: Parameters<typeof headings>[0]) => (await headings(ui)).map(t => t?.split(' · ')[0])
// The candidate lines under the peer rows that no session matches, in the order drawn.
const candidateLines = async (ui: { findAll: (q: { type: 'Text'; text: RegExp }) => Promise<{ text?: string }[]> }) =>
  (await ui.findAll({ type: 'Text', text: /^(olası )?aday: / })).map(t => t.text)
// A session with the last prompts the user typed (sessions.py lastPrompts, oldest first).
const promptSession = (id: string, title: string, last: number, prompts: string[]) => ({
  ...sessionOf(id, title, last, WRITTEN),
  lastPrompts: prompts,
})
const METRIK = (prompts: string[] = []) => promptSession('sm', 'Metrik işi', WRITTEN + 2000, prompts)
const TWO_DESK = () => archiveOf([remoteDeskRow('local_kb', 'Kanban işi'), remoteDeskRow('local_m', 'Metrik işi')])

test('a Remote Control peer with another name pairs with the one Desktop session left', async ($, on) => {
  bulkWorld(on, remotePeers('Başka ad'), undefined, outputWith([KANBAN()]), archiveOf([remoteDeskRow('local_kb', 'Kanban işi')]))
  const ui = await openBulk($, on)

  expect(await titlesOf(ui)).toEqual(['Kanban işi'])
  expect(
    await ui.find({ type: 'Text', text: /^mac · .*son hareket 2026-11-23 10:48 · .*boşta.* · Remote Control adı farklı: Başka ad$/ }),
  ).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: /kaydı bulunamadı/ })).toHaveLength(0)
  // A pair has no candidate lines.
  expect(await candidateLines(ui)).toEqual([])
  await ui.unmount()
})

test('a peer of a Remote Control section without a type pairs by elimination too', async ($, on) => {
  const peers = { sections: [{ kind: 'remote_control', total: 1, rows: [{ name: 'Başka ad', ref: 'r1', status: 'idle' }] }] }
  bulkWorld(on, peers, undefined, outputWith([KANBAN()]), archiveOf([remoteDeskRow('local_kb', 'Kanban işi')]))
  const ui = await openBulk($, on)

  expect(await titlesOf(ui)).toEqual(['Kanban işi'])
  expect(await ui.findAll({ type: 'Text', text: / · Remote Control adı farklı: Başka ad$/ })).toHaveLength(1)
  await ui.unmount()
})

test('two unpaired Remote Control peers are not paired by elimination', async ($, on) => {
  bulkWorld(on, remotePeers('Başka ad', 'Üçüncü ad'), undefined, outputWith([KANBAN()]), archiveOf([remoteDeskRow('local_kb', 'Kanban işi')]))
  const ui = await openBulk($, on)

  const titles = await titlesOf(ui)
  expect(titles).toContain('Başka ad')
  expect(titles).toContain('Üçüncü ad')
  expect(await ui.findAll({ type: 'Text', text: /^tür Remote Control · ref r[12] · kaydı bulunamadı, ad eşleşmedi · boşta$/ })).toHaveLength(2)
  expect(await ui.findAll({ type: 'Text', text: /Remote Control adı farklı/ })).toHaveLength(0)
  // Each of the two rows lists the one Desktop session left.
  const line = 'aday: Kanban işi · mac · son hareket 2026-11-23 10:48'
  expect(await candidateLines(ui)).toEqual([line, line])
  await ui.unmount()
})

test('two Desktop sessions left are not paired by elimination', async ($, on) => {
  const out = outputWith([KANBAN(), sessionOf('sm', 'Metrik işi', WRITTEN + 2000, WRITTEN)])
  bulkWorld(on, remotePeers('Başka ad'), undefined, out, TWO_DESK())
  const ui = await openBulk($, on)

  expect(await titlesOf(ui)).toContain('Başka ad')
  expect(await ui.find({ type: 'Text', text: /^tür Remote Control · ref r1 · kaydı bulunamadı, ad eşleşmedi · boşta$/ })).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: /Remote Control adı farklı/ })).toHaveLength(0)
  await ui.unmount()
})

test('the Desktop sessions left are listed as candidates under the peer row, newest first', async ($, on) => {
  const out = outputWith([
    promptSession('sk', 'Kanban işi', WRITTEN + 1100, ['kanban kartını taşı', 'görseli upload ettin mi?']),
    METRIK(['cpu alarmı ekle']),
  ])
  bulkWorld(on, remotePeers('Başka ad'), undefined, out, TWO_DESK())
  const ui = await openBulk($, on)

  // No name shares a word with a candidate: the order is the last activity, and none is marked.
  expect(await candidateLines(ui)).toEqual([
    'aday: Metrik işi · mac · son hareket 2026-11-23 11:03 · son mesaj: cpu alarmı ekle',
    'aday: Kanban işi · mac · son hareket 2026-11-23 10:48 · son mesaj: görseli upload ettin mi?',
  ])
  // The lines are under the caption of the peer row, before the next row.
  const texts = (await ui.findAll({ type: 'Text', text: /./ })).map(t => t.text)
  const at = texts.indexOf('tür Remote Control · ref r1 · kaydı bulunamadı, ad eşleşmedi · boşta')
  expect(texts.slice(at + 1, at + 3)).toEqual(await candidateLines(ui))
  await ui.unmount()
})

test('the one candidate whose last prompts share a word with the peer name is first and marked', async ($, on) => {
  const out = outputWith([
    // The older session: the word is in a prompt before the last one, with a suffix.
    promptSession('sk', 'Kanban işi', WRITTEN + 1100, ["codex için premium seat'e geç", 'görseli upload ettin mi?']),
    METRIK(['cpu alarmı ekle']),
  ])
  bulkWorld(on, remotePeers('Codex Premium Seat talebi'), undefined, out, TWO_DESK())
  const ui = await openBulk($, on)

  expect(await candidateLines(ui)).toEqual([
    'olası aday: Kanban işi · mac · son hareket 2026-11-23 10:48 · son mesaj: görseli upload ettin mi?',
    'aday: Metrik işi · mac · son hareket 2026-11-23 11:03 · son mesaj: cpu alarmı ekle',
  ])
  // A mark is no pair: the row keeps its own name and no session takes the peer.
  expect(await titlesOf(ui)).toContain('Codex Premium Seat talebi')
  expect(await ui.findAll({ type: 'Text', text: /Remote Control adı farklı/ })).toHaveLength(0)
  await ui.unmount()
})

test('a candidate whose title shares a word with the peer name is marked', async ($, on) => {
  bulkWorld(on, remotePeers('Metriklerin alarmı'), undefined, outputWith([KANBAN(), METRIK()]), TWO_DESK())
  const ui = await openBulk($, on)

  expect(await candidateLines(ui)).toEqual([
    'olası aday: Metrik işi · mac · son hareket 2026-11-23 11:03',
    'aday: Kanban işi · mac · son hareket 2026-11-23 10:48',
  ])
  await ui.unmount()
})

test('two candidates that share a word with the peer name are not marked', async ($, on) => {
  const out = outputWith([
    promptSession('sk', 'Kanban işi', WRITTEN + 1100, ['premium hesabı aç']),
    METRIK(['premium limitini ölç']),
  ])
  bulkWorld(on, remotePeers('Premium seat talebi'), undefined, out, TWO_DESK())
  const ui = await openBulk($, on)

  expect((await candidateLines(ui)).map(t => t?.split(' · ')[0])).toEqual(['aday: Metrik işi', 'aday: Kanban işi'])
  await ui.unmount()
})

test('a word shorter than four letters does not mark a candidate', async ($, on) => {
  const out = outputWith([promptSession('sk', 'Kanban işi', WRITTEN + 1100, ['mcp bitti mi']), METRIK(['cpu alarmı ekle'])])
  bulkWorld(on, remotePeers('MCP ayarı'), undefined, out, TWO_DESK())
  const ui = await openBulk($, on)

  expect(await ui.findAll({ type: 'Text', text: /^olası aday: / })).toHaveLength(0)
  expect(await candidateLines(ui)).toHaveLength(2)
  await ui.unmount()
})

test('a capital I in the peer name matches a small i in a prompt', async ($, on) => {
  // Turkish lower case turns "I" into "ı": "Index" and "index" would not match without a fold.
  const out = outputWith([promptSession('sk', 'Kanban işi', WRITTEN + 1100, ['index rebuild et']), METRIK(['cpu alarmı ekle'])])
  bulkWorld(on, remotePeers('Index bakımı'), undefined, out, TWO_DESK())
  const ui = await openBulk($, on)

  expect((await candidateLines(ui)).map(t => t?.split(' · ')[0])).toEqual(['olası aday: Kanban işi', 'aday: Metrik işi'])
  await ui.unmount()
})

test('each peer row marks its own candidate', async ($, on) => {
  const out = outputWith([promptSession('sk', 'Kanban işi', WRITTEN + 1100, ['codex hesabını aç']), METRIK(['cpu alarmı ekle'])])
  bulkWorld(on, remotePeers('Codex talebi', 'Alarm eşiği'), undefined, out, TWO_DESK())
  const ui = await openBulk($, on)

  expect((await candidateLines(ui)).map(t => t?.split(' · ')[0])).toEqual([
    // The peer rows have no last activity, so they keep the ListAgents order.
    'olası aday: Kanban işi',
    'aday: Metrik işi',
    'olası aday: Metrik işi',
    'aday: Kanban işi',
  ])
  await ui.unmount()
})

test('a long last prompt is cut in the candidate line', async ($, on) => {
  const long = `${'kart '.repeat(30)}son`
  bulkWorld(on, remotePeers('Başka ad'), undefined, outputWith([promptSession('sk', 'Kanban işi', WRITTEN + 1100, [long]), METRIK()]), TWO_DESK())
  const ui = await openBulk($, on)

  const line = (await candidateLines(ui)).find(t => t?.startsWith('aday: Kanban işi'))
  const prompt = line?.split(' · son mesaj: ')[1] ?? ''
  expect(prompt).toHaveLength(80)
  expect(prompt.startsWith('kart kart kart')).toBe(true)
  expect(prompt.endsWith('…')).toBe(true)
  await ui.unmount()
})

test('last prompts that are not a list of texts count as none', async ($, on) => {
  const out = outputWith([
    { ...KANBAN(), lastPrompts: 'premium seat' },
    { ...sessionOf('sm', 'Metrik işi', WRITTEN + 2000, WRITTEN), lastPrompts: [7, null, 'cpu alarmı ekle'] },
  ])
  bulkWorld(on, remotePeers('Premium seat talebi'), undefined, out, TWO_DESK())
  const ui = await openBulk($, on)

  expect(await candidateLines(ui)).toEqual([
    'aday: Metrik işi · mac · son hareket 2026-11-23 11:03 · son mesaj: cpu alarmı ekle',
    'aday: Kanban işi · mac · son hareket 2026-11-23 10:48',
  ])
  await ui.unmount()
})

test('a candidate without a transcript shows the Desktop time and no machine', async ($, on) => {
  // The one Desktop session left has no transcript in the window: nothing to pair the peer with.
  bulkWorld(on, remotePeers('Başka ad'), undefined, outputWith([METRIK()]), archiveOf([remoteDeskRow('local_kb', 'Kanban işi')]))
  const ui = await openBulk($, on)

  expect(await titlesOf(ui)).toContain('Başka ad')
  expect(await candidateLines(ui)).toEqual(['aday: Kanban işi · makine bilinmiyor · son hareket 2026-11-23 11:00'])
  await ui.unmount()
})

test('a Desktop session whose transcript another peer took is no candidate', async ($, on) => {
  // The registry name of the process pairs Kanban işi with the peer "Kayıt adı".
  const live = { ...KANBAN(), live: { name: 'Kayıt adı', host: 'local_kb', updatedAt: WRITTEN + 1100 } }
  bulkWorld(on, remotePeers('Kayıt adı', 'Başka ad', 'Üçüncü ad'), undefined, outputWith([live, METRIK()]), TWO_DESK())
  const ui = await openBulk($, on)

  const line = 'aday: Metrik işi · mac · son hareket 2026-11-23 11:03'
  expect(await candidateLines(ui)).toEqual([line, line])
  await ui.unmount()
})

test('a Desktop session without Remote Control is not paired by elimination', async ($, on) => {
  bulkWorld(on, remotePeers('Başka ad'), undefined, outputWith([KANBAN()]), archiveOf([deskRow('local_kb', 'Kanban işi', '/w/x')]))
  const ui = await openBulk($, on)

  expect(await titlesOf(ui)).toEqual(['Başka ad', 'Kanban işi'])
  expect(await ui.find({ type: 'Text', text: /^tür Remote Control · ref r1 · kaydı bulunamadı, ad eşleşmedi · boşta$/ })).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: /Remote Control adı farklı/ })).toHaveLength(0)
  await ui.unmount()
})

test('a peer paired by elimination sorts by its last activity', async ($, on) => {
  const out = outputWith([KANBAN(), sessionOf('sy', 'Yeni iş', WRITTEN + 5000, WRITTEN)])
  // The newer session has no Desktop row, so only Kanban işi is left for the peer.
  bulkWorld(on, remotePeers('Başka ad'), undefined, out, archiveOf([remoteDeskRow('local_kb', 'Kanban işi')]))
  const ui = await openBulk($, on)

  expect(await titlesOf(ui)).toEqual(['Yeni iş', 'Kanban işi'])
  await ui.unmount()
})

// Rows as the Desktop app's list_sessions prints them (only the fields the mod reads).
const ZETA = { title: 'Zeta işi', cwd: '/srv/zeta' }

test('an archived closed session is hidden by default and counted in the footer', async ($, on) => {
  world(on, [ok(OUTPUT)], archiveOf([{ ...ZETA, isArchived: true }]))
  const ui = await openBulk($, on)

  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Kart akışı', 'bbbbbbbb'])
  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toBe(
    'Son 7 gün · Gösterilen: 2 oturum · açık 0 · devir notu olmayan kapalı 1 oturum gösterilmedi · arşivlenen 1 gizli',
  )
  expect(await ui.find({ type: 'Button', key: 'archived:toggle' })).toBeDefined()
  expect((await ui.find({ type: 'Button', key: 'archived:toggle' }))?.text).toBe('☐ Arşivlenenleri göster')
  expect(await ui.findAll({ type: 'Text', text: /^Arşiv listesi okunamadı/ })).toHaveLength(0)
  await ui.unmount()
})

test('the toggle shows the archived session with "arşivlendi"', async ($, on) => {
  world(on, [ok(OUTPUT)], archiveOf([{ ...ZETA, isArchived: true }]))
  const ui = await openBulk($, on)

  await ui.press({ key: 'archived:toggle' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Zeta işi', 'Kart akışı', 'bbbbbbbb'])
  expect(await ui.find({ type: 'Text', text: /^ubuntu · personal · son hareket 2026-11-23 12:50 · arşivlendi$/ })).toBeDefined()
  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toBe(
    'Son 7 gün · Gösterilen: 3 oturum · açık 0 · devir notu olmayan kapalı 1 oturum gösterilmedi',
  )
  expect((await ui.find({ type: 'Button', key: 'archived:toggle' }))?.text).toBe('☑ Arşivlenenleri göster')

  await ui.press({ key: 'archived:toggle' })
  await ui.redraw()
  expect((await headings(ui)).length).toBe(2)
  await ui.unmount()
})

test('the same title and folder with one archived and one not archived stays visible', async ($, on) => {
  world(on, [ok(OUTPUT)], archiveOf([
    { ...ZETA, isArchived: true },
    { ...ZETA, isArchived: false },
  ]))
  const ui = await openBulk($, on)

  expect((await headings(ui)).length).toBe(3)
  expect(await ui.find({ type: 'Text', text: / · kapalı$/ })).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: / · arşivlendi$/ })).toHaveLength(0)
  expect(await ui.find({ type: 'Text', text: /arşivlenen \d+ gizli/ })).toBeUndefined()
  await ui.unmount()
})

// A worktree session whose last cwd is a subfolder: the archive key uses the main repo folder on
// both sides (seen 2026-12-14: the row said "kapalı" instead of being hidden as archived).
test('an archived worktree session whose last cwd is a subfolder is hidden', async ($, on) => {
  const out = JSON.parse(JSON.stringify(OUTPUT))
  const zeta = out.machines.flatMap((m: { sessions: { title: string }[] }) => m.sessions).find(
    (s: { title: string }) => s.title === 'Zeta işi',
  )
  zeta.cwd = '/srv/zeta/.claude/worktrees/w1/.claude/sub'
  zeta.folder = '/srv/zeta'
  world(on, [ok(out)], archiveOf([{ ...ZETA, cwd: '/srv/zeta/.claude/worktrees/w1', isArchived: true }]))
  const ui = await openBulk($, on)

  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Kart akışı', 'bbbbbbbb'])
  expect(await ui.find({ type: 'Text', text: /arşivlenen 1 gizli/ })).toBeDefined()
  await ui.unmount()
})

// A second "Zeta işi" session on ubuntu, copied from OUTPUT with its own id and times.
// `older` puts it before the original; `cwd` moves it to another folder.
const withZetaCopy = (older: boolean, cwd?: string) => {
  const out = JSON.parse(JSON.stringify(OUTPUT))
  const ubuntu = out.machines.find((m: { name: string }) => m.name === 'ubuntu')
  const zeta = ubuntu.sessions.find((s: { title: string }) => s.title === 'Zeta işi')
  const copy = JSON.parse(JSON.stringify(zeta))
  copy.sessionId = 'eeeeeeee-5555'
  copy.lastActivity = zeta.lastActivity + (older ? -3600 : 3600)
  copy.handoff.writtenAt = zeta.handoff.writtenAt + (older ? -3600 : 3600)
  copy.handoff.path = '/srv/zeta/.claude/z2-handoff-eeeeeeee-5555.md'
  if (cwd) copy.cwd = cwd
  ubuntu.sessions.push(copy)
  return out
}

// Old copies are hidden by default (2026-12-18, user request): the toggle shows them.
test('an old copy is hidden by default and counted in the footer', async ($, on) => {
  world(on, [ok(withZetaCopy(true))])
  const ui = await openBulk($, on)

  expect(await ui.findAll({ type: 'Text', text: / · eski kopya$/ })).toHaveLength(0)
  expect((await headings(ui)).filter(t => t?.split(' · ')[0] === 'Zeta işi')).toHaveLength(1)
  expect(await ui.findAll({ type: 'Text', text: /^ubuntu · personal · .* · kapalı$/ })).toHaveLength(1)
  expect(await footerOf(ui)).toContain(' · eski kopya 1 gizli')
  expect((await ui.find({ type: 'Button', key: 'stale:toggle' }))?.text).toBe('☐ Eski kopyaları göster')
  await ui.unmount()
})

test('two closed sessions with the same title and folder: the toggle shows the older one with "eski kopya"', async ($, on) => {
  world(on, [ok(withZetaCopy(true))])
  const ui = await openBulk($, on)

  await ui.press({ key: 'stale:toggle' })
  await ui.redraw()
  expect(await ui.findAll({ type: 'Text', text: /^ubuntu · personal · .* · eski kopya$/ })).toHaveLength(1)
  expect(await ui.findAll({ type: 'Text', text: /^ubuntu · personal · .* · kapalı$/ })).toHaveLength(1)
  expect((await headings(ui)).filter(t => t?.split(' · ')[0] === 'Zeta işi')).toHaveLength(2)
  expect(await footerOf(ui)).not.toContain('eski kopya')
  expect((await ui.find({ type: 'Button', key: 'stale:toggle' }))?.text).toBe('☑ Eski kopyaları göster')

  await ui.press({ key: 'stale:toggle' })
  await ui.redraw()
  expect((await headings(ui)).filter(t => t?.split(' · ')[0] === 'Zeta işi')).toHaveLength(1)
  await ui.unmount()
})

test('a picked old copy stays drawn when old copies are hidden', async ($, on) => {
  world(on, [ok(withZetaCopy(true))])
  const ui = await openBulk($, on)

  await ui.press({ key: 'stale:toggle' })
  await ui.redraw()
  await ui.press({ key: 'pick:sess:ubuntu:eeeeeeee-5555' })
  await ui.redraw()
  await ui.press({ key: 'stale:toggle' })
  await ui.redraw()
  expect((await ui.find({ type: 'Button', key: 'stale:toggle' }))?.text).toBe('☐ Eski kopyaları göster')
  expect(await ui.findAll({ type: 'Text', text: /^ubuntu · personal · .* · eski kopya$/ })).toHaveLength(1)
  expect((await ui.find({ type: 'Button', key: 'pick:sess:ubuntu:eeeeeeee-5555' }))?.text).toMatch(/^☑ /)
  expect(await footerOf(ui)).not.toContain('eski kopya')
  await ui.unmount()
})

test('the archive toggle shows two archived copies of one title and folder, both "arşivlendi"', async ($, on) => {
  world(on, [ok(withZetaCopy(true))], archiveOf([{ ...ZETA, isArchived: true }]))
  const ui = await openBulk($, on)

  await ui.press({ key: 'archived:toggle' })
  await ui.redraw()
  expect((await headings(ui)).filter(t => t?.split(' · ')[0] === 'Zeta işi')).toHaveLength(2)
  expect(await ui.findAll({ type: 'Text', text: /^ubuntu · personal · .* · arşivlendi$/ })).toHaveLength(2)
  expect(await footerOf(ui)).not.toContain('eski kopya')
  await ui.unmount()
})

// A live peer takes the newer "Zeta işi", the offline one the older copy.
test('an offline row older than an open row of its title and folder stays drawn', async ($, on) => {
  const agents = {
    listing: '',
    sections: [{
      kind: 'peers',
      total: 2,
      rows: [
        { name: 'Zeta işi', ref: 'z2', type: 'interactive', status: 'idle' },
        { name: 'Zeta işi', ref: 'z1', type: 'interactive', status: 'offline' },
      ],
    }],
  }
  bulkWorld(on, agents, undefined, withZetaCopy(true))
  const ui = await openBulk($, on)

  expect((await headings(ui)).filter(t => t?.split(' · ')[0] === 'Zeta işi')).toHaveLength(2)
  expect(await ui.find({ type: 'Text', text: /^ubuntu · personal · son hareket .* · bağlantı yok/ })).toBeDefined()
  expect(await footerOf(ui)).not.toContain('eski kopya')
  await ui.unmount()
})

test('the same title in another folder is not an old copy', async ($, on) => {
  world(on, [ok(withZetaCopy(true, '/srv/zeta2'))])
  const ui = await openBulk($, on)

  expect(await ui.findAll({ type: 'Text', text: /^ubuntu · personal · .* · kapalı$/ })).toHaveLength(2)
  expect(await ui.findAll({ type: 'Text', text: / · eski kopya$/ })).toHaveLength(0)
  expect(await footerOf(ui)).not.toContain('eski kopya')
  await ui.unmount()
})

// Over the engine's MCP output limit, $.mcp.call gets a note that names the file holding the
// result (seen 2026-12-14: 137 Desktop sessions, 100,798 characters).
const SAVED_PATH = '/cfg/projects/p/s1/tool-results/mcp-ccd_session_mgmt-list_sessions-1-abc.txt'
const savedNote = (path: string) => () => ({
  value: {
    content: [{
      type: 'text',
      text: `Error: result (100,798 characters across 2,132 lines) exceeds maximum allowed tokens. Output has been saved to ${path}.\nFormat: Plain text\nUse offset and limit parameters to read specific portions of the file.`,
    }],
    isError: false,
  },
})

test('a long archive answer is read from the file the engine saved it to', async ($, on) => {
  world(on, [ok(OUTPUT)], savedNote(SAVED_PATH))
  const reads: string[] = []
  on('fs.read', (_, e) => (reads.push(e.path), { value: JSON.stringify([{ ...ZETA, isArchived: true }]) }))
  const ui = await openBulk($, on)

  expect(reads).toEqual([SAVED_PATH])
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Kart akışı', 'bbbbbbbb'])
  expect(await ui.find({ type: 'Text', text: /arşivlenen 1 gizli/ })).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: /^Arşiv listesi okunamadı/ })).toHaveLength(0)
  await ui.unmount()
})

test('a long archive answer whose file cannot be read shows everything and a caption', async ($, on) => {
  world(on, [ok(OUTPUT)], savedNote(SAVED_PATH))
  on('fs.read', () => ({ deny: 'no such file' }))
  const ui = await openBulk($, on)

  expect((await headings(ui)).length).toBe(3)
  expect((await ui.find({ type: 'Text', text: /^Arşiv listesi okunamadı: / }))?.text).toBe(
    'Arşiv listesi okunamadı: uzun cevabın dosyası okunamadı. Arşivlenenler de görünüyor. Kopyalanan metinde alt oturumlar yok.',
  )
  await ui.unmount()
})

test('a failed archive call shows everything and a caption', async ($, on) => {
  world(on, [ok(OUTPUT)], () => ({ deny: 'server not connected' }))
  const ui = await openBulk($, on)

  expect((await headings(ui)).length).toBe(3)
  expect(
    (await ui.find({ type: 'Text', text: /^Arşiv listesi okunamadı: / }))?.text,
  ).toMatch(/Arşivlenenler de görünüyor\. Kopyalanan metinde alt oturumlar yok\.$/)
  await ui.unmount()
})

test('an archive answer that is not a JSON array shows everything and a caption', async ($, on) => {
  world(on, [ok(OUTPUT)], () => ({ value: { content: [{ type: 'text', text: 'nope' }], isError: false } }))
  const ui = await openBulk($, on)

  expect((await headings(ui)).length).toBe(3)
  expect((await ui.find({ type: 'Text', text: /^Arşiv listesi okunamadı: / }))?.text).toBe(
    'Arşiv listesi okunamadı: cevap JSON liste değil. Arşivlenenler de görünüyor. Kopyalanan metinde alt oturumlar yok.',
  )
  await ui.unmount()
})

test('a live peer paired with an archived session stays visible', async ($, on) => {
  bulkWorld(on, AGENTS, undefined, OUTPUT, archiveOf([{ title: 'Kart akışı', cwd: '/w/cards', isArchived: true }]))
  const ui = await openBulk($, on)

  expect(await peerButtons(ui)).toContain('☐ 3. Kart akışı')
  expect(await ui.find({ type: 'Text', text: /^mac · work · son hareket 2026-11-23 11:00 · boşta$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /arşivlenen \d+ gizli/ })).toBeUndefined()
  await ui.unmount()
})

test('the pane shows the last usage reading of each account under the refresh line', async ($, on) => {
  const usage = [
    { orgId: 'o1', account: 'Acme2', fivePct: 15, fiveReset: NOW / 1000 + 3600, weekPct: 90,
      weekReset: NOW / 1000 + 86400, measuredAt: NOW / 1000 - 600 },
    { orgId: 'o2', account: null, fivePct: 29, fiveReset: NOW / 1000 - 60, weekPct: null,
      weekReset: null, measuredAt: null },
  ]
  world(on, [ok({ ...OUTPUT, usage })])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })

  expect((await ui.find({ type: 'Text', text: /^Acme2 · / }))?.text).toBe(
    'Acme2 · 5-hour limit 15% (13:05) · Weekly 90% (2026-11-24 12:05) · ölçüm 2026-11-23 11:55',
  )
  expect((await ui.find({ type: 'Text', text: /^hesap bilinmiyor · 5-hour/ }))?.text).toBe(
    'hesap bilinmiyor · 5-hour limit sıfırlandı · Weekly -',
  )
  await ui.unmount()
})

// A /clear chain: the Desktop app goes on in a new transcript in the same folder with the same
// title. `gap` is the seconds between the end of the old transcript (Kart akışı, ACTIVE) and the
// first record of the new one.
const withNext = (gap: number, cwd = '/w/cards') => {
  const mac = OUTPUT.machines[0]!
  const next = {
    ...mac.sessions[2]!,
    sessionId: 'eeeeeeee-5555',
    title: 'Kart akışı',
    cwd,
    lastActivity: ACTIVE + 600,
    firstActivity: ACTIVE + gap,
    handoff: null,
  }
  return { ...OUTPUT, machines: [{ ...mac, sessions: [...mac.sessions, next] }, ...OUTPUT.machines.slice(1)] }
}

test('a transcript that goes on after /clear in a newer one is hidden, and the newer one shows its note', async ($, on) => {
  world(on, [ok(withNext(5))])
  const ui = await openBulk($, on)

  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Zeta işi', 'Kart akışı', 'bbbbbbbb'])
  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toBe(
    'Son 7 gün · Gösterilen: 3 oturum · açık 0 · devir notu olmayan kapalı 1 oturum gösterilmedi · /clear öncesi 1 gizli',
  )
  // The newer transcript (no note of its own) shows the note of the old one, marked and warned.
  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket 2026-11-23 11:10 · kapalı$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^devir notu 2026-11-23 10:30 \(\/clear öncesi\)$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^⚠ not \/clear öncesinden, güncel değil \(nottan sonra 40 dk daha çalıştı\)$/ })).toBeDefined()
  expect((await ui.find({ type: 'Button', key: 'cleared:toggle' }))?.text).toBe('☐ /clear öncesini göster')
  await ui.unmount()
})

test('the /clear toggle shows the old transcript with "/clear öncesi"', async ($, on) => {
  world(on, [ok(withNext(5))])
  const ui = await openBulk($, on)

  await ui.press({ key: 'cleared:toggle' })
  await ui.redraw()
  expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Zeta işi', 'Kart akışı', 'Kart akışı', 'bbbbbbbb'])
  expect(await ui.find({ type: 'Text', text: /^mac · work · son hareket 2026-11-23 11:00 · \/clear öncesi$/ })).toBeDefined()
  expect((await ui.find({ type: 'Button', key: 'cleared:toggle' }))?.text).toBe('☑ /clear öncesini göster')
  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toBe(
    'Son 7 gün · Gösterilen: 4 oturum · açık 0 · devir notu olmayan kapalı 1 oturum gösterilmedi',
  )
  await ui.unmount()
})

for (const [name, out] of [
  ['a start more than 10 min later', withNext(601)],
  ['an overlap', withNext(-5)],
  ['another folder', withNext(5, '/w/elsewhere')],
] as const) {
  test(`${name} is not a /clear chain`, async ($, on) => {
    world(on, [ok(out)])
    const ui = await openBulk($, on)
    expect((await headings(ui)).map(t => t?.split(' · ')[0])).toEqual(['Zeta işi', 'Kart akışı', 'bbbbbbbb'])
    expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).not.toContain('/clear')
    await ui.unmount()
  })
}

test('a /clear chain holds when the newer transcript is in a subfolder of the same worktree folder', async ($, on) => {
  world(on, [ok(withNext(5, '/w/cards/.claude/worktrees/k/sub'))])
  const ui = await openBulk($, on)

  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toContain('/clear öncesi 1 gizli')
  expect(await ui.find({ type: 'Text', text: /^devir notu 2026-11-23 10:30 \(\/clear öncesi\)$/ })).toBeDefined()
  await ui.unmount()
})

// The Desktop app's list: Zeta is a closed Desktop session (last activity as in OUTPUT).
const ZETA_LAST = WRITTEN + 600 + 7800
const desktopList = (lastS: number) => (e: unknown) => {
  if (JSON.stringify(e).includes('send_message')) {
    return { value: { content: [{ type: 'text', text: 'Message delivered (delivery: delivered; message_id: m1)' }], isError: false } }
  }
  return {
    value: {
      content: [
        {
          type: 'text',
          text: JSON.stringify([
            { sessionId: 'local_z', title: 'Zeta işi', cwd: '/srv/zeta', isArchived: false, lastActivityAt: new Date(lastS * 1000).toISOString() },
          ]),
        },
      ],
      isError: false,
    },
  }
}
const LIVE_KART = { sections: [{ kind: 'peers', total: 1, rows: [{ name: 'Kart akışı', ref: 'k1', type: 'remote_control', status: 'idle' }] }] }

test('a closed session in the Desktop list gets a box, and the send wakes it with send_message', async ($, on) => {
  const w = bulkWorld(on, LIVE_KART, undefined, OUTPUT, desktopList(ZETA_LAST + 30))
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_z' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^ubuntu · personal · son hareket .* · kapalı$/ })).toBeDefined()
  await ui.press({ key: 'pick:desk:local_z' })
  await ui.redraw()
  await ui.press({ key: 'send' })
  await ui.redraw()

  const sendCalls = w.mcpCalls.filter(c => JSON.stringify(c).includes('send_message'))
  expect(sendCalls).toHaveLength(1)
  expect(JSON.stringify(sendCalls[0])).toContain('local_z')
  expect(JSON.stringify(sendCalls[0])).toContain('[oturum:toplu-devir]')
  expect(w.sends).toHaveLength(0)
  expect(w.toasts).toContain('1 oturuma gönderildi')
  expect(await ui.find({ type: 'Text', text: /^devir isteği gönderildi / })).toBeDefined()
  await ui.unmount()
})

test('the only Desktop session of a title and folder matches the newest row, however far its time', async ($, on) => {
  bulkWorld(on, LIVE_KART, undefined, OUTPUT, desktopList(ZETA_LAST + 9 * 3600))
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_z' })).toBeDefined()
  await ui.unmount()
})

test('two Desktop sessions of one title and folder: only a close last activity matches', async ($, on) => {
  const two = (e: unknown) => {
    const far = (id: string, lastS: number) => ({
      sessionId: id,
      title: 'Zeta işi',
      cwd: '/srv/zeta',
      isArchived: false,
      lastActivityAt: new Date(lastS * 1000).toISOString(),
    })
    void e
    return {
      value: {
        content: [{ type: 'text', text: JSON.stringify([far('local_a', ZETA_LAST + 3600), far('local_b', ZETA_LAST + 7200)]) }],
        isError: false,
      },
    }
  }
  bulkWorld(on, LIVE_KART, undefined, OUTPUT, two)
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_a' })).toBeUndefined()
  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_b' })).toBeUndefined()
  await ui.unmount()
})

test('a start 3 min after the end of the old transcript is still a /clear chain', async ($, on) => {
  world(on, [ok(withNext(180))])
  const ui = await openBulk($, on)

  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toContain('/clear öncesi 1 gizli')
  await ui.unmount()
})

test('the last record time is the last activity: no warning for a note at the last record', async ($, on) => {
  const mac = OUTPUT.machines[0]!
  // The file changed at ACTIVE (a cost record), the last real record is the handoff time.
  const kart = { ...mac.sessions[0]!, lastRecord: WRITTEN }
  const out = { ...OUTPUT, machines: [{ ...mac, sessions: [kart, mac.sessions[1]!, mac.sessions[2]!] }, ...OUTPUT.machines.slice(1)] }
  world(on, [ok(out)])
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Text', text: /^mac · work · son hareket 2026-11-23 10:30 · kapalı$/ })).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: /^⚠ nottan sonra 30 dk daha çalıştı$/ })).toHaveLength(0)
  await ui.unmount()
})

test('the copy button also copies a picked closed Desktop session', async ($, on) => {
  const w = bulkWorld(on, LIVE_KART, undefined, OUTPUT, desktopList(ZETA_LAST + 30))
  const ui = await openBulk($, on)

  await ui.press({ key: 'pick:desk:local_z' })
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied).toHaveLength(1)
  expect(w.copied[0]!.text).toContain('Oturum ismi: Zeta işi')
  expect(w.copied[0]!.text).toContain('Oturum ismi: Kart akışı')
  expect(w.copied[0]!.text).toContain('Prompt: Zeta devam promptu.')
  await ui.unmount()
})

test('the search box runs the content search and draws the result cards', async ($, on) => {
  const w = world(on, [ok(OUTPUT), ok(SEARCH_OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Input', key: 'search' })).toBeDefined()

  await ui.input({ key: 'search', text: '  kart akışı ' })
  await ui.redraw()

  expect(w.runs.length).toBe(2)
  expect(w.runs[1]!.argv.slice(2)).toEqual(['--all', '--search=kart akışı', '--json'])
  expect(w.runs[1]!.timeoutMs).toBe(150000)
  expect(await ui.find({ type: 'Text', text: /^Arama "kart akışı": 2 sonuç · 9,8 sn$/ })).toBeDefined()
  expect(await hitTitles(ui)).toEqual(['1) Kart akışı', '2) kart-notu'])
  expect(
    await ui.find({ type: 'Text', text: /^mac · work · son eşleşme 2026-11-22 14:22 TR · 5 eşleşme · transcript, not$/ }),
  ).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^ubuntu · son eşleşme 2026-11-22 13:22 TR · 1 eşleşme · memory$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^… kart akışı kararı …$/ })).toBeDefined()
  expect(
    await ui.find({ type: 'Text', text: /^Hata: far: sessions\.py eski, --search yok\. Kurulumu güncelle\.$/ }),
  ).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^okunamayan 2 dosya$/ })).toBeDefined()
  // The session list under the search is still drawn.
  expect((await headings(ui)).length).toBeGreaterThan(0)
})

test('the result cards copy the prompt, the folder and the memory path', async ($, on) => {
  const w = world(on, [ok(OUTPUT), ok(SEARCH_OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.input({ key: 'search', text: 'kart akışı' })
  await ui.redraw()

  expect(await ui.find({ type: 'Button', key: 'hit:path:mac:aaaaaaaa-1111' })).toBeUndefined()
  expect(await ui.find({ type: 'Button', key: `hit:prompt:${MEMORY_KEY}` })).toBeUndefined()
  expect(await ui.find({ type: 'Button', key: `hit:folder:${MEMORY_KEY}` })).toBeUndefined()
  await ui.press({ key: 'hit:prompt:mac:aaaaaaaa-1111' })
  await ui.press({ key: 'hit:folder:mac:aaaaaaaa-1111' })
  await ui.press({ key: `hit:path:${MEMORY_KEY}` })
  expect(w.copied.map(c => c.text)).toEqual(['PROMPT A', '/w/cards', '/h/.claude/projects/-w/memory/kart.md'])
  expect(w.toasts).toEqual(['Prompt kopyalandı', 'Klasör kopyalandı', 'Yol kopyalandı'])
})

test('"Aramayı kapat" hides the search section and keeps the box', async ($, on) => {
  world(on, [ok(OUTPUT), ok(SEARCH_OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run(RUN)
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  await ui.input({ key: 'search', text: 'kart akışı' })
  await ui.redraw()

  await ui.press({ key: 'search:close' })
  await ui.redraw()
  expect(await ui.findAll({ type: 'Text', text: /^Arama "/ })).toHaveLength(0)
  expect(await hitTitles(ui)).toEqual([])
  expect(await ui.find({ type: 'Input', key: 'search' })).toBeDefined()
})

test('/oturum ara runs only the search, opens the pane and answers the text', async ($, on) => {
  const w = world(on, [ok(SEARCH_OUTPUT)])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const result = await $.command.run({ ...RUN, args: 'ara kart akışı' })

  expect(w.runs.length).toBe(1)
  expect(w.runs[0]!.argv.slice(2)).toEqual(['--all', '--search=kart akışı', '--json'])
  expect(w.opened).toEqual([{ id: 'oturum', title: 'Oturumlar' }])
  expect(result.text).toBe('ARAMA METNİ')
  // No session data yet: the pane still shows the search.
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /^Henüz veri yok/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Arama "kart akışı": 2 sonuç/ })).toBeDefined()
  expect(await hitTitles(ui)).toEqual(['1) Kart akışı', '2) kart-notu'])
})

test('/oturum ara without a query only opens the pane and a failed run shows its error', async ($, on) => {
  const w = world(on, [() => ({ exitCode: 1, stdout: '', stderr: 'Traceback\nboom' })])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  const empty = await $.command.run({ ...RUN, args: 'ara  ' })
  expect(empty.text).toBe("Arama kutusu panelde: sözcüğü yaz ve Enter'a bas.")
  expect(w.runs.length).toBe(0)
  expect(w.opened).toEqual([{ id: 'oturum', title: 'Oturumlar' }])
  const before = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await before.find({ type: 'Text', text: /^Hata:/ })).toBeUndefined()
  await before.unmount()

  const broken = await $.command.run({ ...RUN, args: 'ara kart' })
  expect(broken.text).toBe('Arama yapılamadı: python3 çıkış kodu 1: Traceback')
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /^Hata: python3 çıkış kodu 1: Traceback$/ })).toBeDefined()
})

test('the pane shows the query while the search runs', async ($, on) => {
  let release: () => void = () => undefined
  const gate = new Promise<void>(resolve => (release = resolve))
  let started: () => void = () => undefined
  const searchStarted = new Promise<void>(resolve => (started = resolve))
  mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.log', () => ({ value: undefined }))
  on('process.run', async (_, e) => {
    if (e.argv.some(a => a.startsWith('--search='))) {
      started()
      await gate
    }
    return {
      value: {
        exitCode: 0,
        stdout: JSON.stringify(SEARCH_OUTPUT),
        stderr: '',
        isStdoutTruncated: false,
        isStderrTruncated: false,
      },
    }
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  const run = $.command.run({ ...RUN, args: 'ara kart akışı' })
  await searchStarted
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /^Aranıyor: kart akışı…$/ })).toBeDefined()
  release()
  await run
})

test('an older search that ends late does not replace the newer one', async ($, on) => {
  let release: () => void = () => undefined
  const gate = new Promise<void>(resolve => (release = resolve))
  mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.log', () => ({ value: undefined }))
  const first = SEARCH_OUTPUT.results[0]!
  const older = { ...SEARCH_OUTPUT, query: 'eski', results: [{ ...first, title: 'Eski sonuç' }] }
  const newer = { ...SEARCH_OUTPUT, query: 'yeni', results: [{ ...first, title: 'Yeni sonuç' }] }
  on('process.run', async (_, e) => {
    const isOld = e.argv.includes('--search=eski')
    if (isOld) await gate
    return {
      value: {
        exitCode: 0,
        stdout: JSON.stringify(isOld ? older : newer),
        stderr: '',
        isStdoutTruncated: false,
        isStderrTruncated: false,
      },
    }
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  const oldRun = $.command.run({ ...RUN, args: 'ara eski' })
  const newRun = $.command.run({ ...RUN, args: 'ara yeni' })
  release()
  await Promise.all([oldRun, newRun])

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await hitTitles(ui)).toEqual(['1) Yeni sonuç'])
})

test('an older run of the same query that ends late does not replace the newer run', async ($, on) => {
  let release: () => void = () => undefined
  const gate = new Promise<void>(resolve => (release = resolve))
  let started: () => void = () => undefined
  const oldStarted = new Promise<void>(resolve => (started = resolve))
  const clock = mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.log', () => ({ value: undefined }))
  const first = SEARCH_OUTPUT.results[0]!
  const older = { ...SEARCH_OUTPUT, query: 'kart', results: [{ ...first, title: 'Eski sonuç' }] }
  const newer = { ...SEARCH_OUTPUT, query: 'kart', results: [{ ...first, title: 'Yeni sonuç' }] }
  let searches = 0
  on('process.run', async (_, e) => {
    const isOld = e.argv.includes('--search=kart') && ++searches === 1
    if (isOld) {
      started()
      await gate
    }
    return {
      value: {
        exitCode: 0,
        stdout: JSON.stringify(isOld ? older : newer),
        stderr: '',
        isStdoutTruncated: false,
        isStderrTruncated: false,
      },
    }
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  // Same query twice: only the start time tells the two runs apart.
  const oldRun = $.command.run({ ...RUN, args: 'ara kart' })
  await oldStarted
  await clock.advance(1_000)
  await $.command.run({ ...RUN, args: 'ara kart' })
  release()
  await oldRun

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await hitTitles(ui)).toEqual(['1) Yeni sonuç'])
})

test('a result whose folder is not on its machine says so in the caption', async ($, on) => {
  const copyRow = { ...SEARCH_OUTPUT.results[0]!, cwdExists: false }
  world(on, [ok({ ...SEARCH_OUTPUT, results: [copyRow] })])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.command.run({ ...RUN, args: 'ara kart akışı' })
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(
    await ui.find({
      type: 'Text',
      text: /^mac · klasör bu makinede yok · work · son eşleşme 2026-11-22 14:22 TR · 5 eşleşme · transcript, not$/,
    }),
  ).toBeDefined()
})

test('a script error without results shows the error of the script', async ($, on) => {
  world(on, [ok({ host: 'mac', generated: 0, sessions: [], error: 'boom' })])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const result = await $.command.run({ ...RUN, args: 'ara kart' })
  expect(result.text).toBe('Arama yapılamadı: boom')
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /^Hata: boom$/ })).toBeDefined()
})

// A Desktop list row (list_sessions) for the transfer tests.
const deskRow = (id: string, title: string, cwd: string, extra: Record<string, unknown> = {}) => ({
  sessionId: id,
  title,
  cwd,
  isArchived: false,
  lastActivityAt: new Date(ACTIVE * 1000).toISOString(),
  ...extra,
})
const DESK_KART = deskRow('local_k', 'Kart akışı', '/w/cards')
// Kart akışı (mac) started Notsuz oturum (mac). Notsuz oturum started Zeta işi (ubuntu).
const FAMILY = [
  DESK_KART,
  deskRow('local_n', 'Notsuz oturum', '/w/none', { startedBy: 'local_k' }),
  deskRow('local_z', 'Zeta işi', '/srv/zeta', { startedBy: 'local_n' }),
]
// OUTPUT with the Kart akışı session changed by `change`.
const withKart = (change: Record<string, unknown>) => {
  const mac = OUTPUT.machines[0]!
  const kart = { ...mac.sessions[0]!, ...change }
  return { ...OUTPUT, machines: [{ ...mac, sessions: [kart, mac.sessions[1]!, mac.sessions[2]!] }, ...OUTPUT.machines.slice(1)] }
}
// Picks the closed Kart akışı row (its Desktop session local_k) and presses the copy button.
const copyKart = async (ui: Awaited<ReturnType<typeof openBulk>>) => {
  await ui.press({ key: 'pick:desk:local_k' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })
}

// Kart akışı (mac) started Zeta işi (ubuntu).
const KART_ZETA = [DESK_KART, deskRow('local_z', 'Zeta işi', '/srv/zeta', { startedBy: 'local_k' })]

// Shows the row of Zeta işi with a search (its parent row is drawn, so it has no row), picks
// it and clears the search: a picked row stays drawn.
const pickZetaBySearch = async (ui: Awaited<ReturnType<typeof openBulk>>) => {
  await ui.input({ key: 'q', text: 'Zeta' })
  await ui.redraw()
  await ui.press({ key: 'pick:desk:local_z' })
  await ui.input({ key: 'q', text: '' })
  await ui.redraw()
}

test('a picked child session whose parent is picked too is written once, under the parent', async ($, on) => {
  const w = world(on, [ok(OUTPUT)], archiveOf(KART_ZETA))
  const ui = await openBulk($, on)
  await pickZetaBySearch(ui)
  await copyKart(ui)

  const text = w.copied.at(-1)!.text
  expect(text.match(/Oturum ismi: Zeta işi/g)).toHaveLength(1)
  expect(text).toContain('\nAlt oturumlar:\n  Oturum ismi: Zeta işi\n  Makine: ubuntu\n  Klasör: /srv/zeta\n  Prompt: Zeta devam promptu.')
  expect(text).not.toContain('\n\nOturum ismi: Zeta işi')
  // Zeta is a picked row, not a child session that the copy adds.
  expect(w.toasts.at(-1)).toBe('Seçilenlerin bilgileri kopyalandı (2 oturum) · okunamayan makine: broken')
  await ui.unmount()
})

test('a child session whose parent row is drawn has no row of its own, and the parent row counts it', async ($, on) => {
  world(on, [ok(OUTPUT)], archiveOf(KART_ZETA))
  const ui = await openBulk($, on)

  expect(await headings(ui)).toEqual(['Kart akışı', 'bbbbbbbb'])
  expect(await ui.find({ type: 'Text', text: /^mac · work · son hareket .* · kapalı · 1 alt oturum$/ })).toBeDefined()
  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toMatch(
    /^Son 7 gün · Gösterilen: 2 oturum · .* · ana oturumu listede olan alt oturum 1 gizli/,
  )
  expect(await ui.find({ type: 'Text', text: /Ana oturumu listede olan alt oturum ayrı satırda çıkmaz\./ })).toBeDefined()
  await ui.unmount()
})

test('a child session has its own row when the search leaves its parent out', async ($, on) => {
  world(on, [ok(OUTPUT)], archiveOf(KART_ZETA))
  const ui = await openBulk($, on)
  await ui.input({ key: 'q', text: 'Zeta' })
  await ui.redraw()

  expect(await headings(ui)).toEqual(['Zeta işi'])
  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).not.toContain('alt oturum')
  await ui.unmount()
})

test('a picked child session keeps its row; unpicked, it has no row again', async ($, on) => {
  world(on, [ok(OUTPUT)], archiveOf(KART_ZETA))
  const ui = await openBulk($, on)
  await pickZetaBySearch(ui)

  expect(await peerButtons(ui)).toEqual(['☑ 1. Zeta işi', '☐ 2. Kart akışı', '☐ 3. bbbbbbbb'])
  await ui.press({ key: 'pick:desk:local_z' })
  await ui.redraw()
  expect(await headings(ui)).toEqual(['Kart akışı', 'bbbbbbbb'])
  await ui.unmount()
})

test('a session too deep for the text of a drawn row has its own row, also under a row that has none', async ($, on) => {
  // Ana started Alt bir, Alt bir started Alt iki, Alt iki started Alt üç. The text of Ana writes
  // Alt bir and Alt iki. Alt iki has no row, so Alt üç is not under a drawn row.
  const out = outputWith([
    sessionOf('s-a', 'Ana', ACTIVE, WRITTEN),
    sessionOf('s-b', 'Alt bir', ACTIVE - 60, WRITTEN),
    sessionOf('s-c', 'Alt iki', ACTIVE - 120, WRITTEN),
    sessionOf('s-d', 'Alt üç', ACTIVE - 180, WRITTEN),
  ])
  const chain = [
    deskRow('local_a', 'Ana', '/w/x'),
    deskRow('local_b', 'Alt bir', '/w/x', { startedBy: 'local_a' }),
    deskRow('local_c', 'Alt iki', '/w/x', { startedBy: 'local_b' }),
    deskRow('local_d', 'Alt üç', '/w/x', { startedBy: 'local_c' }),
  ]
  world(on, [ok(out)], archiveOf(chain))
  const ui = await openBulk($, on)

  expect(await headings(ui)).toEqual(['Ana', 'Alt üç'])
  expect(await ui.find({ type: 'Text', text: /^mac · hesap bilinmiyor · son hareket .* · kapalı · 2 alt oturum$/ })).toBeDefined()
  expect((await ui.find({ type: 'Text', text: /^Son 7 gün · Gösterilen:/ }))?.text).toContain(
    '· ana oturumu listede olan alt oturum 2 gizli',
  )
  await ui.unmount()
})

// The Desktop list `rows`, and send_message delivers.
const deskWith = (rows: unknown[]) => (e: unknown) =>
  JSON.stringify(e).includes('send_message')
    ? { value: { content: [{ type: 'text', text: 'Message delivered (delivery: delivered; message_id: m1)' }], isError: false } }
    : { value: { content: [{ type: 'text', text: JSON.stringify(rows) }], isError: false } }

// OUTPUT after Notsuz oturum and Zeta işi wrote their notes for a request sent at NOW.
const NOTES_IN = (() => {
  const note = (prompt: string, path: string) => ({ ...handoffOf(NOW / 1000 + 30), prompt, path })
  const [mac, ubuntu, broken] = OUTPUT.machines
  const [kart, other, none] = mac!.sessions
  return {
    ...OUTPUT,
    machines: [
      { ...mac!, sessions: [kart, other, { ...none!, lastActivity: NOW / 1000 + 40, handoff: note('Notsuz yeni prompt.', '/w/none/.claude/n.md') }] },
      { ...ubuntu!, sessions: [{ ...ubuntu!.sessions[0]!, lastActivity: NOW / 1000 + 40, handoff: note('Zeta yeni prompt.', '/srv/zeta/.claude/z.md') }] },
      broken,
    ],
  }
})()

test('the bulk request to a picked parent goes to its child sessions too, and the counter follows their notes', async ($, on) => {
  // FAMILY: Kart akışı (open) started Notsuz oturum (closed, no note, so no row), which started
  // Zeta işi (closed, a row under Kart akışı).
  const w = bulkWorld(on, LIVE_KART, undefined, [OUTPUT, NOTES_IN], deskWith(FAMILY))
  const ui = await openBulk($, on)
  expect(await headings(ui)).toEqual(['Kart akışı', 'bbbbbbbb'])
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  expect((await ui.find({ type: 'Button', key: 'send' }))?.text).toBe('Seçilenler için devir notu yazdır (1 + 2 alt oturum)')
  expect((await ui.find({ type: 'Button', key: 'copy-picked' }))?.text).toBe('Seçilenlerin bilgilerini kopyala (1 + 2 alt oturum)')

  await ui.press({ key: 'send' })
  await ui.redraw()
  expect(w.sends.map(s => s.to)).toEqual(['Kart akışı [k1]'])
  const wakes = w.mcpCalls.map(c => JSON.stringify(c)).filter(c => c.includes('send_message'))
  expect(wakes).toHaveLength(2)
  expect(wakes[0]).toContain('"local_n"')
  expect(wakes[1]).toContain('"local_z"')
  expect(wakes.every(c => c.includes('[oturum:toplu-devir]'))).toBe(true)
  expect(w.toasts.at(-1)).toBe('3 oturuma gönderildi (2 alt oturum dahil)')
  expect(await ui.find({ type: 'Text', text: "Devir notu yazdırma sürüyor: 0/3 yazıldı. Panel notları 10 sn'de bir okuyor." })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'alt oturumlara devir isteği: 2 gönderildi · 0/2 not yazıldı' })).toBeDefined()
  // A copy now counts the notes of the child sessions that are not in yet.
  await ui.press({ key: 'copy-picked' })
  expect(w.toasts.at(-1)).toBe(
    'Seçilenlerin bilgileri kopyalandı (1 oturum, 2 alt oturum) · 3 oturumun notu henüz yazılmadı · okunamayan makine: broken',
  )

  // The two child sessions write their notes; Kart akışı does not yet.
  await w.clock.advance(10_000)
  await ui.redraw()
  expect(w.runs.length).toBe(2)
  expect(await ui.find({ type: 'Text', text: "Devir notu yazdırma sürüyor: 2/3 yazıldı. Panel notları 10 sn'de bir okuyor." })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'alt oturumlara devir isteği: 2 gönderildi · 2/2 not yazıldı' })).toBeDefined()

  // The copy carries the new notes of the child sessions and says which note is not in yet.
  await ui.press({ key: 'copy-picked' })
  const text = w.copied.at(-1)!.text
  expect(text).toContain('\n  Prompt: Notsuz yeni prompt.\n')
  expect(text).toContain('\n    Prompt: Zeta yeni prompt.')
  expect(w.toasts.at(-1)).toBe('Seçilenlerin bilgileri kopyalandı (1 oturum, 2 alt oturum) · 1 oturumun notu henüz yazılmadı · okunamayan makine: broken')
  await ui.unmount()
})

test('the bulk request to a picked parent wakes neither the session that draws the pane nor a child where nothing was typed', async ($, on) => {
  // Panel draws the pane. Two Desktop sessions are named Panel and neither is close in time, so
  // its row has no Desktop session. Boş is closed, without a note, and nobody typed in it.
  const out = outputWith([
    sessionOf('s-a', 'Ana', ACTIVE, WRITTEN),
    { ...sessionOf('self-id', 'Panel', ACTIVE, null), hasPrompt: true },
    { ...sessionOf('s-e', 'Boş', ACTIVE - 60, null), hasPrompt: false },
  ])
  const far = (s: number) => new Date(s * 1000).toISOString()
  const desk = [
    deskRow('local_a', 'Ana', '/w/x'),
    deskRow('local_p', 'Panel', '/w/x', { startedBy: 'local_a', lastActivityAt: far(ACTIVE - 7200) }),
    deskRow('local_q', 'Panel', '/w/x', { lastActivityAt: far(ACTIVE - 9000) }),
    deskRow('local_e', 'Boş', '/w/x', { startedBy: 'local_a' }),
  ]
  const w = bulkWorld(on, { listing: '', sections: [] }, undefined, out, deskWith(desk))
  on('session.id', () => ({ value: 'self-id' }))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:desk:local_a' })
  await ui.redraw()
  expect((await ui.find({ type: 'Button', key: 'send' }))?.text).toBe('Seçilenler için devir notu yazdır (1 + 1 alt oturum)')
  await ui.press({ key: 'send' })
  await ui.redraw()

  const wakes = w.mcpCalls.map(c => JSON.stringify(c)).filter(c => c.includes('send_message'))
  expect(wakes).toHaveLength(1)
  expect(wakes[0]).toContain('"local_a"')
  expect(w.toasts.at(-1)).toBe('1 gönderildi, 1 gönderilemedi: "Panel" (1 alt oturum dahil)')
  expect(await ui.find({ type: 'Text', text: 'gönderilemedi: paneli açan oturum, devir notunu bu oturumda iste' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'alt oturumlara devir isteği: 0 gönderildi · 0/0 not yazıldı · 1 oturuma gönderilemedi' })).toBeDefined()
  await ui.unmount()
})

// Zeta işi (a child session of Kart akışı) is open.
const ZETA_OPEN = (kartOpen: boolean) => ({
  listing: '',
  sections: [
    {
      kind: 'peers',
      total: 2,
      rows: [
        ...(kartOpen ? [{ name: 'Kart akışı', ref: 'k1', type: 'remote_control', status: 'idle' }] : []),
        { name: 'Zeta işi', ref: 'z1', type: 'remote_control', status: 'idle' },
      ],
    },
  ],
})

test('"Tümünü seç" picks an open child session whose parent row is not open, and its row shows', async ($, on) => {
  const w = bulkWorld(on, ZETA_OPEN(false), undefined, OUTPUT, deskWith(KART_ZETA))
  const ui = await openBulk($, on)
  expect(await headings(ui)).toEqual(['Kart akışı', 'bbbbbbbb'])
  await ui.press({ key: 'all' })
  await ui.redraw()

  expect(await peerButtons(ui)).toEqual(['☑ 1. Zeta işi', '☐ 2. Kart akışı', '☐ 3. bbbbbbbb'])
  await ui.press({ key: 'send' })
  expect(w.sends.map(s => s.to)).toEqual(['Zeta işi [z1]'])
  expect(w.mcpCalls.filter(c => JSON.stringify(c).includes('send_message'))).toHaveLength(0)
  await ui.unmount()
})

test('"Tümünü seç" does not pick an open child session under an open parent row; the request reaches it', async ($, on) => {
  const w = bulkWorld(on, ZETA_OPEN(true), undefined, OUTPUT, deskWith(KART_ZETA))
  const ui = await openBulk($, on)
  await ui.press({ key: 'all' })
  await ui.redraw()

  expect(await peerButtons(ui)).toEqual(['☑ 1. Kart akışı', '☐ 2. bbbbbbbb'])
  await ui.press({ key: 'send' })
  expect(w.sends.map(s => s.to)).toEqual(['Kart akışı [k1]', 'Zeta işi [z1]'])
  expect(w.toasts.at(-1)).toBe('2 oturuma gönderildi (1 alt oturum dahil)')
  await ui.unmount()
})

// OUTPUT without the transcripts of ubuntu: its machine could not be read.
const UBUNTU_DOWN = {
  ...OUTPUT,
  machines: [OUTPUT.machines[0]!, { name: 'ubuntu', ok: false, error: 'timeout', sessions: [] }, OUTPUT.machines[2]!],
}

for (const [name, pick] of [
  ['a picked parent', ['pick:Kart akışı [k1]']],
  ['"Tümünü seç"', ['all']],
] as const) {
  test(`${name}: an open child session without a transcript gets the request once, by its peer key`, async ($, on) => {
    const w = bulkWorld(on, ZETA_OPEN(true), undefined, UBUNTU_DOWN, deskWith(KART_ZETA))
    const ui = await openBulk($, on)
    // Zeta işi has only its peer: no Desktop session, so its row shows.
    expect(await headings(ui)).toEqual(['Zeta işi', 'Kart akışı', 'bbbbbbbb'])
    for (const key of pick) await ui.press({ key })
    await ui.redraw()
    await ui.press({ key: 'send' })

    expect(w.sends.map(s => s.to).sort()).toEqual(['Kart akışı [k1]', 'Zeta işi [z1]'])
    expect(w.mcpCalls.filter(c => JSON.stringify(c).includes('send_message'))).toHaveLength(0)
    await ui.redraw()
    expect(await ui.find({ type: 'Text', text: 'alt oturumlara devir isteği: 1 gönderildi · 0/0 not yazıldı · 1 oturumun notu izlenemiyor' })).toBeDefined()
    await ui.unmount()
  })
}

test('two open child sessions of one title without transcripts get one request each', async ($, on) => {
  const desk = [
    DESK_KART,
    deskRow('local_z1', 'Zeta işi', '/srv/zeta', { startedBy: 'local_k' }),
    deskRow('local_z2', 'Zeta işi', '/srv/zeta', { startedBy: 'local_k' }),
  ]
  const agents = peersNamed({ name: 'Kart akışı', ref: 'k1' }, { name: 'Zeta işi', ref: 'z1' }, { name: 'Zeta işi', ref: 'z2' })
  const w = bulkWorld(on, agents, undefined, UBUNTU_DOWN, deskWith(desk))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'send' })

  expect(w.sends.map(s => s.to).sort()).toEqual(['Kart akışı [k1]', 'Zeta işi [z1]', 'Zeta işi [z2]'])
  expect(w.mcpCalls.filter(c => JSON.stringify(c).includes('send_message'))).toHaveLength(0)
  await ui.unmount()
})

test('an open session whose process names another Desktop session is not the closed child session of its title', async ($, on) => {
  // X is open in another login: its Desktop session is not in this list. The child session X
  // of this login is closed and has no note.
  const out = outputWith([
    sessionOf('s-a', 'Ana', ACTIVE, WRITTEN),
    { ...sessionOf('s-x-new', 'X', ACTIVE, null), hasPrompt: true, ...liveAs('X', 'local_elsewhere', ACTIVE) },
    { ...sessionOf('s-x-old', 'X', ACTIVE - 600, null), hasPrompt: true },
  ])
  const desk = [deskRow('local_a', 'Ana', '/w/x'), deskRow('local_x', 'X', '/w/x', { startedBy: 'local_a' })]
  const w = bulkWorld(on, peersNamed({ name: 'X', ref: 'x1' }), undefined, out, deskWith(desk))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:desk:local_a' })
  await ui.redraw()
  await ui.press({ key: 'send' })

  expect(w.sends).toHaveLength(0)
  const wakes = w.mcpCalls.map(c => JSON.stringify(c)).filter(c => c.includes('send_message'))
  expect(wakes.map(c => (c.includes('"local_a"') ? 'a' : c.includes('"local_x"') ? 'x' : '?'))).toEqual(['a', 'x'])
  expect(w.toasts.at(-1)).toBe('2 oturuma gönderildi (1 alt oturum dahil)')
  await ui.unmount()
})

test('a loop of two sessions in startedBy (a broken list) leaves one of its rows drawn', async ($, on) => {
  const out = outputWith([sessionOf('s-a', 'Ana', ACTIVE, WRITTEN), sessionOf('s-b', 'Alt bir', ACTIVE - 60, WRITTEN), sessionOf('s-c', 'Kendi', ACTIVE - 120, WRITTEN)])
  const loop = [
    deskRow('local_a', 'Ana', '/w/x', { startedBy: 'local_b' }),
    deskRow('local_b', 'Alt bir', '/w/x', { startedBy: 'local_a' }),
    deskRow('local_c', 'Kendi', '/w/x', { startedBy: 'local_c' }),
  ]
  world(on, [ok(out)], archiveOf(loop))
  const ui = await openBulk($, on)

  const shown = await headings(ui)
  expect(shown).toContain('Kendi')
  expect(shown.filter(t => t === 'Ana' || t === 'Alt bir')).toHaveLength(1)
  await ui.unmount()
})

test('a failed Desktop list gives a transfer text without child sessions and says so', async ($, on) => {
  const w = bulkWorld(on, LIVE_KART, undefined, OUTPUT, () => ({ deny: 'server not connected' }))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text).toBe(
    [TRANSFER_HEAD, '', 'Oturum ismi: Kart akışı', 'Makine: mac', 'Klasör: /w/cards', 'Prompt: Devam et: kart akışı testleri.'].join('\n'),
  )
  expect((await ui.find({ type: 'Text', text: /^Arşiv listesi okunamadı: / }))?.text).toMatch(
    /Kopyalanan metinde alt oturumlar yok\.$/,
  )
  await ui.unmount()
})

test('a block of this machine carries its host name, not "(bu makine)"', async ($, on) => {
  const out = { ...OUTPUT, machines: [{ ...OUTPUT.machines[0]!, name: 'Mac (bu makine)', host: 'mbp' }, ...OUTPUT.machines.slice(1)] }
  const w = bulkWorld(on, LIVE_KART, undefined, out)
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text).toContain('\nOturum ismi: Kart akışı\nMakine: mbp\n')
  expect(w.copied.at(-1)!.text).not.toContain('bu makine')
  await ui.unmount()
})

test('a peer without a session is a block with unknown machine, folder and transcript', async ($, on) => {
  const w = bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Yalnız peer [p1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text).toBe(
    [TRANSFER_HEAD, '', 'Oturum ismi: Yalnız peer', 'Makine: bilinmiyor', 'Klasör: bilinmiyor', 'Prompt: devir notu yok. Transcript: bilinmiyor'].join('\n'),
  )
  await ui.unmount()
})

test('a child session without a transcript row takes the machine of its parent and an unknown transcript', async ($, on) => {
  const w = world(on, [ok(OUTPUT)], archiveOf([DESK_KART, deskRow('local_l', 'Kayıp oturum', '/w/lost', { startedBy: 'local_k' })]))
  const ui = await openBulk($, on)
  await copyKart(ui)

  expect(w.copied.at(-1)!.text).toContain(
    '\n  Oturum ismi: Kayıp oturum\n  Makine: mac\n  Klasör: /w/lost\n  Prompt: devir notu yok. Transcript: bilinmiyor',
  )
  await ui.unmount()
})

test('a session deeper than 3 levels is not written and the text counts it', async ($, on) => {
  const deep = [...FAMILY, deskRow('local_d', 'Derin oturum', '/w/deep', { startedBy: 'local_z' })]
  const w = world(on, [ok(OUTPUT)], archiveOf(deep))
  const ui = await openBulk($, on)
  await copyKart(ui)

  const text = w.copied.at(-1)!.text
  expect(text).toContain('\n    Oturum ismi: Zeta işi\n')
  expect(text).not.toContain('Derin oturum')
  expect(text.endsWith('\n\nyazılmayan 1 oturum (3 seviyeden derin)')).toBe(true)
  await ui.unmount()
})

test('a prompt with line breaks is one line in the block', async ($, on) => {
  const handoff = { ...OUTPUT.machines[0]!.sessions[0]!.handoff!, prompt: 'Satır bir.\n  Satır iki.' }
  const w = bulkWorld(on, LIVE_KART, undefined, withKart({ handoff }))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text.endsWith('\nPrompt: Satır bir. Satır iki.')).toBe(true)
  await ui.unmount()
})

const WORKTREE = '/w/cards/.claude/worktrees/k'

test('a picked session in a worktree that is gone carries the main repo folder', async ($, on) => {
  const w = bulkWorld(on, LIVE_KART, undefined, withKart({ cwd: WORKTREE, startCwd: WORKTREE, folder: '/w/cards', cwdExists: false }))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text).toContain('\nKlasör: /w/cards\n')
  await ui.unmount()
})

test('a picked session in a worktree that is still there carries the worktree folder', async ($, on) => {
  const w = bulkWorld(on, LIVE_KART, undefined, withKart({ cwd: WORKTREE, startCwd: WORKTREE, folder: '/w/cards', cwdExists: true }))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kart akışı [k1]' })
  await ui.redraw()
  await ui.press({ key: 'copy-picked' })

  expect(w.copied.at(-1)!.text).toContain(`\nKlasör: ${WORKTREE}\n`)
  await ui.unmount()
})

// The transfer text of Kart akışı with FAMILY: two levels of child sessions.
const TRANSFER_KART = [
  TRANSFER_HEAD,
  '',
  'Oturum ismi: Kart akışı',
  'Makine: mac',
  'Klasör: /w/cards',
  'Prompt: Devam et: kart akışı testleri.',
  'Alt oturumlar:',
  '  Oturum ismi: Notsuz oturum',
  '  Makine: mac',
  '  Klasör: /w/none',
  `  Prompt: devir notu yok. Transcript: ${TRANSCRIPT_N}`,
  '  Alt oturumlar:',
  '    Oturum ismi: Zeta işi',
  '    Makine: ubuntu',
  '    Klasör: /srv/zeta',
  '    Prompt: Zeta devam promptu.',
].join('\n')

test('the copy button of a closed session with child sessions copies the transfer text', async ($, on) => {
  const w = world(on, [ok(OUTPUT)], archiveOf(FAMILY))
  const ui = await openBulk($, on)
  await ui.press({ key: 'prompt:aaaaaaaa-1111' })

  expect(w.copied.map(c => c.text)).toEqual([TRANSFER_KART])
  expect(w.toasts.at(-1)).toBe('Taşıma metni kopyalandı')
  await ui.unmount()
})

test('the copy button of an open session also carries its child sessions', async ($, on) => {
  const w = bulkWorld(on, LIVE_KART, undefined, OUTPUT, archiveOf(FAMILY))
  const ui = await openBulk($, on)
  await ui.press({ key: 'prompt:aaaaaaaa-1111' })

  expect(w.copied.map(c => c.text)).toEqual([TRANSFER_KART])
  await ui.unmount()
})

test('the copy button of a session without child sessions copies only the prompt', async ($, on) => {
  const w = world(on, [ok(OUTPUT)], archiveOf(FAMILY))
  const ui = await openBulk($, on)
  // Zeta işi is under Kart akışı: the search leaves Kart akışı out, so Zeta işi has a row.
  await ui.input({ key: 'q', text: 'Zeta' })
  await ui.redraw()
  await ui.press({ key: 'prompt:dddddddd-4444' })

  expect(w.copied.map(c => c.text)).toEqual(['Zeta devam promptu.'])
  expect(w.toasts.at(-1)).toBe('Prompt kopyalandı')
  await ui.unmount()
})

test('an archived child session does not count: the copy button copies only the prompt', async ($, on) => {
  const archivedChild = deskRow('local_n', 'Notsuz oturum', '/w/none', { startedBy: 'local_k', isArchived: true })
  const w = world(on, [ok(OUTPUT)], archiveOf([DESK_KART, archivedChild]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'prompt:aaaaaaaa-1111' })

  expect(w.copied.map(c => c.text)).toEqual(['Devam et: kart akışı testleri.'])
  expect(w.toasts.at(-1)).toBe('Prompt kopyalandı')
  await ui.unmount()
})

test('a picked session deeper than 3 levels under another picked session is its own block', async ($, on) => {
  const chain = [
    deskRow('local_z', 'Zeta işi', '/srv/zeta'),
    deskRow('local_x', 'Ara bir', '/w/x', { startedBy: 'local_z' }),
    deskRow('local_y', 'Ara iki', '/w/y', { startedBy: 'local_x' }),
    { ...DESK_KART, startedBy: 'local_y' },
  ]
  const w = world(on, [ok(OUTPUT)], archiveOf(chain))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:desk:local_z' })
  await copyKart(ui)

  const text = w.copied.at(-1)!.text
  expect(text).toContain('\n    Oturum ismi: Ara iki\n')
  expect(text).toContain('\n\nOturum ismi: Kart akışı\nMakine: mac\nKlasör: /w/cards\n')
  expect(text).not.toContain('yazılmayan')
  await ui.unmount()
})

test('an offline session in the Desktop list gets a box, and the send reaches it with send_message', async ($, on) => {
  const w = bulkWorld(on, AGENTS, undefined, OUTPUT, desktopList(ZETA_LAST + 30))
  const ui = await openBulk($, on)

  expect(await ui.find({ type: 'Text', text: /^ubuntu · personal · son hareket .* · bağlantı yok/ })).toBeDefined()
  expect(await ui.find({ type: 'Button', key: 'pick:desk:local_z' })).toBeDefined()
  await ui.press({ key: 'pick:desk:local_z' })
  await ui.redraw()
  await ui.press({ key: 'send' })
  await ui.redraw()

  const sendCalls = w.mcpCalls.filter(c => JSON.stringify(c).includes('send_message'))
  expect(sendCalls).toHaveLength(1)
  expect(JSON.stringify(sendCalls[0])).toContain('local_z')
  expect(w.sends).toHaveLength(0)
  expect(w.toasts).toContain('1 oturuma gönderildi')
  await ui.unmount()
})

// Fable review of ec0b754 (2026-12-14): picks, sends and reads.

test('a press while a request goes out sends nothing, and the request shows from its start', async ($, on) => {
  const { gate, open } = gateOf()
  const out = outputWith([sessionOf('a1', 'A işi', ACTIVE, WRITTEN), sessionOf('b1', 'B işi', ACTIVE - 60, WRITTEN)])
  const w = bulkWorld(
    on,
    peersNamed({ name: 'A işi', ref: 'a' }, { name: 'B işi', ref: 'b' }),
    to => (to.startsWith('B') ? gate.then(() => ({ isDelivered: true as const })) : { isDelivered: true }),
    out,
  )
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:A işi [a]' })
  await ui.press({ key: 'pick:B işi [b]' })
  const first = ui.press({ key: 'send' })
  await until(() => w.sends.length === 2)
  expect(w.sends).toHaveLength(2)

  await ui.press({ key: 'send' })
  expect(w.toasts.at(-1)).toBe('Gönderim sürüyor, bitmesini bekle')
  // The first item is in the request already.
  await ui.redraw()
  expect(await ui.find({ type: 'Text', text: 'Devir notu yazdırma sürüyor: 0/1 yazıldı · 1 oturum sırada. Gönderim sürüyor.' })).toBeDefined()

  open()
  await first
  expect(w.sends).toHaveLength(2)
  expect(w.toasts.at(-1)).toBe('2 oturuma gönderildi')
  await ui.unmount()
})

test('a new request while a read of the old one runs gives one chain of reads and one toast', async ($, on) => {
  const before = outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)])
  const after = outputWith([sessionOf('k1', 'Kurallar', NOW / 1000 + 200, NOW / 1000 + 100)])
  // The read of the old request sees the note too: without a stop it would say "bitti" as well.
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, [before, after, after])
  const { gate, open } = gateOf()
  // The first read after the first request (run 2) waits.
  w.gates.set(1, gate)
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await ui.press({ key: 'send' })
  await w.clock.advance(10_000)
  expect(w.runs.length).toBe(2)

  // A second request while that read runs.
  await ui.press({ key: 'send' })
  expect(w.sends).toHaveLength(2)
  open()
  await until(() => false)
  // The old read stops: no toast from it, and no read of its own follows.
  expect(w.toasts.filter(t => t.startsWith('Devir notu yazdırma bitti'))).toHaveLength(0)

  await w.clock.advance(10_000)
  expect(w.runs.length).toBe(3)
  expect(w.toasts.filter(t => t.startsWith('Devir notu yazdırma bitti'))).toEqual(['Devir notu yazdırma bitti (1/1)'])
  await w.clock.advance(120_000)
  expect(w.runs.length).toBe(3)
  expect(w.toasts.filter(t => t.startsWith('Devir notu yazdırma bitti'))).toHaveLength(1)
  await ui.unmount()
})

test('an unpicked row stays unpicked when its peer comes back after a read without it', async ($, on) => {
  const ag: Agents = { listing: '', sections: [peerSection('Kurallar', 'r1')] }
  const w = bulkWorld(on, ag, undefined, outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })

  ag.sections = []
  await ui.press({ key: 'refresh' })
  await ui.redraw()
  expect((await ui.find({ type: 'Button', key: 'pick:sess:mac:k1' }))?.text).toBe('☑ 1. Kurallar')
  await ui.press({ key: 'pick:sess:mac:k1' })

  ag.sections = [peerSection('Kurallar', 'r1')]
  await ui.press({ key: 'refresh' })
  await ui.redraw()
  expect((await ui.find({ type: 'Button', key: 'pick:Kurallar [r1]' }))?.text).toBe('☐ 1. Kurallar')
  await ui.press({ key: 'send' })
  expect(w.sends).toHaveLength(0)
  expect(w.toasts.at(-1)).toBe('Önce oturum seç')
  await ui.unmount()
})

test('two peers of one name that swap their sessions leave the pick on its transcript', async ($, on) => {
  const ag: Agents = {
    listing: '',
    sections: [{ kind: 'peers', total: 2, rows: [{ name: 'Kurallar', ref: 'r1', status: 'idle' }, { name: 'Kurallar', ref: 'r2', status: 'idle' }] }],
  }
  const out = outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN), sessionOf('k2', 'Kurallar', ACTIVE - 3600, WRITTEN)])
  const w = bulkWorld(on, ag, undefined, out)
  const ui = await openBulk($, on)
  // r1 takes the newest session (k1).
  expect((await ui.find({ type: 'Button', key: 'pick:Kurallar [r1]' }))?.text).toBe('☐ 1. Kurallar')
  await ui.press({ key: 'pick:Kurallar [r1]' })

  // The next read lists r2 first: r2 takes k1 and r1 takes k2.
  ag.sections = [{ kind: 'peers', total: 2, rows: [{ name: 'Kurallar', ref: 'r2', status: 'idle' }, { name: 'Kurallar', ref: 'r1', status: 'idle' }] }]
  await ui.press({ key: 'refresh' })
  await ui.redraw()
  expect((await ui.find({ type: 'Button', key: 'pick:Kurallar [r2]' }))?.text).toBe('☑ 1. Kurallar')
  expect((await ui.find({ type: 'Button', key: 'pick:Kurallar [r1]' }))?.text).toBe('☐ 2. Kurallar')
  expect(await ui.find({ type: 'Button', text: 'Seçilenlerin bilgilerini kopyala (1)' })).toBeDefined()
  await ui.press({ key: 'send' })
  expect(w.sends.map(s => s.to)).toEqual(['Kurallar [r2]'])
  await ui.unmount()
})

test('a copy that does not take: a press within 1 min copies at once, with no new read', async ($, on) => {
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await w.clock.advance(16_000)
  w.copyResult.isCopied = false
  w.copyResult.reason = 'no focus'

  await ui.press({ key: 'copy-picked' })
  expect(w.runs.length).toBe(2)
  expect(w.copied).toHaveLength(0)
  expect(w.toasts.slice(-2)).toEqual([
    'Seçilenlerin bilgileri kopyalanamadı (no focus)',
    'Notlar okundu. Kopyalamak için 1 dk içinde düğmeye tekrar bas.',
  ])

  w.copyResult.isCopied = true
  await w.clock.advance(30_000)
  await ui.press({ key: 'copy-picked' })
  expect(w.runs.length).toBe(2)
  expect(w.copied.at(-1)!.text).toContain('Oturum ismi: Kurallar')
  expect(w.toasts.at(-1)).toBe('Seçilenlerin bilgileri kopyalandı (1 oturum)')
  // After a copy that took, the next press reads first again.
  await w.clock.advance(16_000)
  await ui.press({ key: 'copy-picked' })
  expect(w.runs.length).toBe(3)
  await ui.unmount()
})

// NOW is 12:05:00 in Turkey; the request goes out at NOW.
test('a note counts for the request from 10 s before the send, not from 11 s', async ($, on) => {
  const before = outputWith([sessionOf('a1', 'A işi', ACTIVE, WRITTEN), sessionOf('b1', 'B işi', ACTIVE - 60, WRITTEN)])
  const after = outputWith([sessionOf('a1', 'A işi', ACTIVE, NOW / 1000 - 10), sessionOf('b1', 'B işi', ACTIVE - 60, NOW / 1000 - 11)])
  const w = bulkWorld(on, peersNamed({ name: 'A işi', ref: 'a' }, { name: 'B işi', ref: 'b' }), undefined, [before, after])
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:A işi [a]' })
  await ui.press({ key: 'pick:B işi [b]' })
  await ui.press({ key: 'send' })
  await w.clock.advance(10_000)
  await ui.redraw()
  expect(await ui.find({ type: 'Text', text: 'devir isteği gönderildi 12:05 TR · not yazıldı 12:04 TR' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'devir isteği gönderildi 12:05 TR · not bekleniyor' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Devir notu yazdırma sürüyor: 1\/2 yazıldı/ })).toBeDefined()
  await ui.unmount()
})

test('a note written for the request before /clear counts, and the pick goes on to the new transcript', async ($, on) => {
  const before = outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)])
  const after = outputWith([
    { ...sessionOf('k1', 'Kurallar', NOW / 1000 + 5, NOW / 1000 + 5), firstActivity: ACTIVE - 3600 },
    { ...sessionOf('k1b', 'Kurallar', NOW / 1000 + 30, null), firstActivity: NOW / 1000 + 20, hasPrompt: true },
  ])
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, [before, after])
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await ui.press({ key: 'send' })
  await w.clock.advance(10_000)
  await ui.redraw()
  expect(await peerButtons(ui)).toEqual(['☑ 1. Kurallar'])
  expect(await ui.find({ type: 'Text', text: 'devir notu 2026-11-23 12:05 (/clear öncesi)' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'devir isteği gönderildi 12:05 TR · not yazıldı 12:05 TR' })).toBeDefined()
  expect(w.toasts.at(-1)).toBe('Devir notu yazdırma bitti (1/1)')
  await ui.unmount()
})

test('a note time a read saw stays when a later read cannot read the machine', async ($, on) => {
  const before = outputWith([sessionOf('a1', 'A işi', ACTIVE, WRITTEN), sessionOf('b1', 'B işi', ACTIVE - 60, WRITTEN)])
  const mid = outputWith([sessionOf('a1', 'A işi', ACTIVE, NOW / 1000 + 30), sessionOf('b1', 'B işi', ACTIVE - 60, WRITTEN)])
  const broken = { ...OUTPUT, machines: [{ name: 'mac', ok: false, error: 'ssh: timeout', sessions: [] }] }
  const w = bulkWorld(on, peersNamed({ name: 'A işi', ref: 'a' }, { name: 'B işi', ref: 'b' }), undefined, [before, mid, broken])
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:A işi [a]' })
  await ui.press({ key: 'pick:B işi [b]' })
  await ui.press({ key: 'send' })
  await w.clock.advance(10_000)
  await w.clock.advance(10_000)
  await ui.redraw()
  expect(w.runs.length).toBe(3)
  expect(await ui.find({ type: 'Text', text: "Devir notu yazdırma sürüyor: 1/2 yazıldı. Panel notları 10 sn'de bir okuyor." })).toBeDefined()

  // At the limit the toast names the machine that could not be read.
  await w.clock.advance(20 * 60_000)
  expect(w.toasts.at(-1)).toBe('Devir notu yazdırma bitti: 1/2 yazıldı, 1 oturum 20 dk içinde yazmadı · okunamayan makine: mac')
  await ui.unmount()
})

test('a request older than 24 h is not shown', async ($, on) => {
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await ui.press({ key: 'send' })
  await w.clock.advance(20 * 60_000)
  await ui.redraw()
  expect(await ui.find({ type: 'Text', text: /^Devir notu yazdırma bitti: 0\/1 yazıldı/ })).toBeDefined()

  await w.clock.advance(24 * 3_600_000)
  await ui.redraw()
  expect(await ui.findAll({ type: 'Text', text: /^Devir notu yazdırma/ })).toHaveLength(0)
  expect(await ui.findAll({ type: 'Text', text: /^devir isteği gönderildi/ })).toHaveLength(0)
  await ui.unmount()
})

test('a peer without a transcript: its note cannot be followed, and no read waits for it', async ($, on) => {
  const w = bulkWorld(on, AGENTS)
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Yalnız peer [p1]' })
  await ui.press({ key: 'send' })
  await ui.redraw()
  expect(w.toasts.at(-1)).toBe('1 oturuma gönderildi')
  expect(await ui.find({ type: 'Text', text: /^devir isteği gönderildi 12:05 TR · not izlenemiyor$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'Devir isteği 1 oturuma gönderildi, notları izlenemiyor' })).toBeDefined()
  const runs = w.runs.length
  await w.clock.advance(60_000)
  expect(w.runs.length).toBe(runs)
  await ui.unmount()
})

test('the request allows a touch only for a current note with a detail note of an idle session, read in the last 5 min', async ($, on) => {
  const out = outputWith([
    sessionOf('a1', 'A işi', ACTIVE, ACTIVE - 120),
    sessionOf('b1', 'B işi', ACTIVE, ACTIVE - 121),
    { ...sessionOf('c1', 'C işi', ACTIVE, null), handoff: { ...handoffOf(ACTIVE - 60), detail: file('/p/.claude/h.detay.md', false) } },
    sessionOf('d1', 'D işi', ACTIVE, ACTIVE - 60),
  ])
  const ag = peersNamed({ name: 'A işi', ref: 'a' }, { name: 'B işi', ref: 'b' }, { name: 'C işi', ref: 'c' })
  ag.sections[0]!.rows.push({ name: 'D işi', ref: 'd', status: 'running' })
  const w = bulkWorld(on, ag, undefined, out)
  const ui = await openBulk($, on)
  for (const key of ['pick:A işi [a]', 'pick:B işi [b]', 'pick:C işi [c]', 'pick:D işi [d]']) await ui.press({ key })
  await ui.press({ key: 'send' })

  const textTo = (to: string) => w.sends.find(s => s.to === to)!.text
  // The marker names the session id of the row.
  expect(textTo('A işi [a]')).toContain('[oturum:not-guncel a1]')
  expect(textTo('A işi [a]')).toContain("'touch -c'")
  expect(textTo('A işi [a]')).toContain("'zaten güncel'")
  // 121 s of work after the note.
  expect(textTo('B işi [b]')).not.toContain('oturum:not-guncel')
  expect(textTo('B işi [b]')).not.toContain("'touch -c'")
  // No detail note.
  expect(textTo('C işi [c]')).not.toContain('oturum:not-guncel')
  // A running turn.
  expect(textTo('D işi [d]')).not.toContain('oturum:not-guncel')
  await ui.unmount()
})

test('a request 6 min after the last read of the notes allows no touch', async ($, on) => {
  const out = outputWith([sessionOf('a1', 'A işi', ACTIVE, ACTIVE - 60)])
  const w = bulkWorld(on, peersNamed({ name: 'A işi', ref: 'a' }), undefined, out)
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:A işi [a]' })
  await w.clock.advance(6 * 60_000)
  await ui.press({ key: 'send' })
  expect(w.sends[0]!.text).not.toContain('oturum:not-guncel')
  expect(w.sends[0]!.text).not.toContain("'touch -c'")
  await ui.unmount()
})

// Second Fable review (2026-12-14).

test('a second press within 10 s after a send ends sends nothing and says so', async ($, on) => {
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await ui.press({ key: 'send' })
  await ui.press({ key: 'send' })
  expect(w.sends).toHaveLength(1)
  expect(w.toasts.at(-1)).toBe('Devir isteği az önce gönderildi. Yeniden göndermek için 10 sn bekle.')
  await w.clock.advance(10_000)
  await ui.press({ key: 'send' })
  expect(w.sends).toHaveLength(2)
  await ui.unmount()
})

test('a note of a same-named session on another machine does not count for the request', async ($, on) => {
  const before = outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)])
  const after = {
    ...OUTPUT,
    machines: [
      { name: 'mac', ok: false, error: 'ssh: timeout', sessions: [] },
      { name: 'ubuntu', ok: true, error: null, sessions: [sessionOf('k9', 'Kurallar', NOW / 1000 + 60, NOW / 1000 + 30)] },
    ],
  }
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, [before, after])
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await ui.press({ key: 'send' })
  await w.clock.advance(10_000)
  await ui.redraw()
  expect(await ui.find({ type: 'Text', text: /^Devir notu yazdırma sürüyor: 0\/1 yazıldı/ })).toBeDefined()
  await ui.unmount()
})

test('a pick found by its peer key while its machine cannot be read is still followed', async ($, on) => {
  const before = outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)])
  const broken = { ...OUTPUT, machines: [{ name: 'mac', ok: false, error: 'ssh: timeout', sessions: [] }] }
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, [before, broken, before])
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await w.clock.advance(16_000)
  await ui.press({ key: 'refresh' })
  await ui.press({ key: 'send' })
  await ui.redraw()
  expect(w.sends).toHaveLength(1)
  expect(await ui.find({ type: 'Text', text: "Devir notu yazdırma sürüyor: 0/1 yazıldı. Panel notları 10 sn'de bir okuyor." })).toBeDefined()
  await ui.unmount()
})

test('presses in the retry window do not move it: the first press after it reads again', async ($, on) => {
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)]))
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  await w.clock.advance(16_000)
  w.copyResult.isCopied = false
  await ui.press({ key: 'copy-picked' })
  expect(w.runs.length).toBe(2)
  await w.clock.advance(40_000)
  await ui.press({ key: 'copy-picked' })
  expect(w.runs.length).toBe(2)
  // 65 s after the first failure.
  await w.clock.advance(25_000)
  await ui.press({ key: 'copy-picked' })
  expect(w.runs.length).toBe(3)
  await ui.unmount()
})

test('the copy judges the notes by the end of the last read, not by its start', async ($, on) => {
  const w = bulkWorld(on, peersNamed({ name: 'Kurallar', ref: 'r1' }), undefined, outputWith([sessionOf('k1', 'Kurallar', ACTIVE, WRITTEN)]))
  const { gate, open } = gateOf()
  w.gates.set(1, gate)
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:Kurallar [r1]' })
  // A read that takes 20 s.
  const read = ui.press({ key: 'refresh' })
  await until(() => w.runs.length === 2)
  await w.clock.advance(10_000)
  open()
  await read
  // 10 s after the end of the read (30 s after its start): no new read.
  await w.clock.advance(10_000)
  await ui.press({ key: 'copy-picked' })
  expect(w.runs.length).toBe(2)
  expect(w.toasts.at(-1)).toBe('Seçilenlerin bilgileri kopyalandı (1 oturum)')
  await ui.unmount()
})

// ---------------------------------------------------------------- title lock

// A session made long before NOW, and one made a minute before it.
const OLD_SESSION = '2026-11-10T21:12:24.448Z'
const NEW_SESSION = new Date(NOW - 60_000).toISOString()

// What get_session answers for this session. The label names the source of the title, as the
// Desktop app writes it (2026-12-18): "(auto-generated title)", "(title set by an agent)", or
// nothing for a title the user typed. 'none' is a session that has no title yet.
const sessionInfo = (
  title: string,
  source: 'auto' | 'agent' | 'user' | 'none',
  createdAt = OLD_SESSION,
  quoted = `"${title}"`,
) =>
  source === 'none'
    ? { sessionId: 'local_t1', label: 'folder /w, last active 2026-12-18 (self)', createdAt }
    : {
        sessionId: 'local_t1',
        title,
        label: `${quoted}${source === 'auto' ? ' (auto-generated title)' : source === 'agent' ? ' (title set by an agent)' : ''}, folder /w, last active 2026-12-18 (self)`,
        createdAt,
      }

// The engine beneath the title lock. `app.info` is what get_session answers: an Error makes the
// call reject, a string is sent as the text as it is. A set_session_title answers isError from
// `app.setError`; when it is kept (`app.keeps`), the title becomes the agent's. A get_session
// waits for `app.gate` when one is set.
const titleWorld = (on: On, info: unknown) => {
  const clock = mock.clock(on, { now: NOW })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('command.register', (_, e) => ({ value: { command: e.name } }))
  on('ui.log', () => ({ value: undefined }))
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  const app: { info: unknown; setError: boolean; keeps: boolean; gate?: Promise<void>; isError?: boolean } = {
    info,
    setError: false,
    keeps: true,
  }
  const gets: unknown[] = []
  const sets: unknown[] = []
  const answer = (text: string, isError = false) => ({
    value: { content: [{ type: 'text' as const, text }], isError },
  })
  on('mcp.call', async (_, e) => {
    if (e.server === 'ccd_session_mgmt' && e.tool === 'get_session') {
      gets.push(e.args)
      if (app.gate) await app.gate
      const v = app.info
      if (v instanceof Error) return { deny: v.message }
      return answer(typeof v === 'string' ? v : JSON.stringify(v), app.isError === true)
    }
    if (e.server === 'ccd_session_mgmt' && e.tool === 'set_session_title') {
      sets.push(e.args)
      if (app.setError) return answer('refused', true)
      const title = String((e.args as { title?: unknown }).title)
      if (app.keeps) app.info = { ...sessionInfo(title, 'agent'), createdAt: (app.info as { createdAt?: string }).createdAt }
      return answer(`Renamed this session to "${title}"`)
    }
    return { deny: `unexpected call ${e.server} ${e.tool}` }
  })
  return { clock, gets, sets, app }
}

const mainTurn = (turnId: string) => ({ text: 'merhaba', turnId })
const turnEnd = (turnId: string, agentId?: string) => ({
  answer: 'tamam',
  durationMs: 1_000,
  isAborted: false,
  turnId,
  reason: 'answer' as const,
  ...(agentId ? { agentId } : {}),
})

const TWO_MINUTES = 2 * 60_000

const startTitled = async ($: Parameters<TestBody>[0]) =>
  $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

// One main turn: its start, a second, its end and the look 20 s after it.
const fullTurn = async ($: Parameters<TestBody>[0], w: ReturnType<typeof titleWorld>, id: string) => {
  await $.turn.start(mainTurn(id))
  await w.clock.advance(1_000)
  await $.turn.complete(turnEnd(id))
  await w.clock.advance(20_000)
}

test('the auto title of an older session is written back at the first look, as it is', async ($, on) => {
  const w = titleWorld(on, sessionInfo('Yedek planı', 'auto'))
  await startTitled($)
  await $.turn.start(mainTurn('t1'))
  await w.clock.advance(1_000)
  expect(w.gets).toEqual([{ session_id: 'self' }])
  expect(w.sets).toEqual([{ session_id: 'self', title: 'Yedek planı' }])
  // The look after the turn sees that the app kept it. Then the looks stop.
  await $.turn.complete(turnEnd('t1'))
  await w.clock.advance(20_000)
  expect(w.gets.length).toBe(2)
  await fullTurn($, w, 't2')
  expect(w.gets.length).toBe(2)
  expect(w.sets.length).toBe(1)
})

for (const source of ['user', 'agent'] as const) {
  test(`a title the ${source} set is never written, and one look is enough`, async ($, on) => {
    const w = titleWorld(on, sessionInfo('Benim adım', source))
    await startTitled($)
    await fullTurn($, w, 't1')
    await fullTurn($, w, 't2')
    expect(w.sets).toEqual([])
    expect(w.gets.length).toBe(1)
  })
}

test('a user title that holds the auto words is not taken for an auto title', async ($, on) => {
  const w = titleWorld(on, sessionInfo('Not" (auto-generated title)', 'user'))
  await startTitled($)
  await fullTurn($, w, 't1')
  expect(w.sets).toEqual([])
})

test('an auto title with a quote mark is written, raw or JSON-quoted in the label', async ($, on) => {
  const name = 'Rapor "Q4" özeti'
  const w = titleWorld(on, sessionInfo(name, 'auto', OLD_SESSION, JSON.stringify(name)))
  await startTitled($)
  await $.turn.start(mainTurn('t1'))
  await w.clock.advance(1_000)
  expect(w.sets).toEqual([{ session_id: 'self', title: name }])
})

test('an auto title with a quote mark is written when the label quotes it raw', async ($, on) => {
  const name = 'Rapor "Q4" özeti'
  const w = titleWorld(on, sessionInfo(name, 'auto'))
  await startTitled($)
  await $.turn.start(mainTurn('t1'))
  await w.clock.advance(1_000)
  expect(w.sets).toEqual([{ session_id: 'self', title: name }])
})

test('a stuck look that ends late does not free the place of the look that runs now', async ($, on) => {
  const w = titleWorld(on, sessionInfo('', 'none'))
  const stale = gateOf()
  w.app.gate = stale.gate
  await startTitled($)
  await $.turn.start(mainTurn('t1'))
  void w.clock.advance(1_000)
  await until(() => w.gets.length === 1)
  void w.clock.advance(TWO_MINUTES)
  await until(() => false)
  // The second look waits too; then the first one ends.
  const running = gateOf()
  w.app.gate = running.gate
  await $.turn.start(mainTurn('t2'))
  void w.clock.advance(1_000)
  await until(() => w.gets.length === 2)
  stale.open()
  await until(() => false)
  await $.turn.start(mainTurn('t3'))
  void w.clock.advance(1_000)
  await until(() => false)
  expect(w.gets.length).toBe(2)
  running.open()
})

test('a new session: a passing title is not written; the title two looks agree on is', async ($, on) => {
  const w = titleWorld(on, sessionInfo('merhaba bu bir', 'auto', NEW_SESSION))
  await startTitled($)
  await $.turn.start(mainTurn('t1'))
  await w.clock.advance(1_000)
  expect(w.gets.length).toBe(1)
  // The app gives the real title a few seconds later.
  w.app.info = sessionInfo('Yedek planı', 'auto', NEW_SESSION)
  await $.turn.complete(turnEnd('t1'))
  await w.clock.advance(20_000)
  expect(w.gets.length).toBe(2)
  expect(w.sets).toEqual([])
  // A look 1 s later is too soon to call the title settled.
  await $.turn.start(mainTurn('t2'))
  await w.clock.advance(1_000)
  expect(w.gets.length).toBe(3)
  expect(w.sets).toEqual([])
  await $.turn.complete(turnEnd('t2'))
  await w.clock.advance(20_000)
  expect(w.gets.length).toBe(4)
  expect(w.sets).toEqual([{ session_id: 'self', title: 'Yedek planı' }])
})

test('a session with no title yet is asked again after each turn, until its title comes', async ($, on) => {
  const w = titleWorld(on, sessionInfo('', 'none'))
  await startTitled($)
  await $.turn.start(mainTurn('t1'))
  await w.clock.advance(1_000)
  expect(w.gets.length).toBe(1)
  w.app.info = sessionInfo('Yeni rapor', 'auto')
  await $.turn.complete(turnEnd('t1'))
  await w.clock.advance(19_000)
  expect(w.gets.length).toBe(1)
  await w.clock.advance(1_000)
  expect(w.gets.length).toBe(2)
  expect(w.sets).toEqual([{ session_id: 'self', title: 'Yeni rapor' }])
})

test('an empty title is not written', async ($, on) => {
  const w = titleWorld(on, sessionInfo('  ', 'auto'))
  await startTitled($)
  await fullTurn($, w, 't1')
  expect(w.sets).toEqual([])
})

test("a subagent's turns ask nothing", async ($, on) => {
  const w = titleWorld(on, sessionInfo('', 'none'))
  await startTitled($)
  // The look of the session start.
  await w.clock.advance(1_000)
  expect(w.gets.length).toBe(1)
  await $.turn.start({ ...mainTurn('a1'), agentId: 'agent-1' })
  await $.turn.complete(turnEnd('a1', 'agent-1'))
  await w.clock.advance(60_000)
  expect(w.gets.length).toBe(1)
})

test('the session start looks too: after a /clear the new process writes the title before the first message', async ($, on) => {
  const w = titleWorld(on, sessionInfo('Yedek planı', 'auto'))
  await startTitled($)
  await w.clock.advance(1_000)
  expect(w.sets).toEqual([{ session_id: 'self', title: 'Yedek planı' }])
})

test('a session without createdAt counts as new: its first auto title is not written', async ($, on) => {
  const { createdAt: _, ...info } = sessionInfo('Yedek planı', 'auto')
  const w = titleWorld(on, info)
  await startTitled($)
  await $.turn.start(mainTurn('t1'))
  await w.clock.advance(1_000)
  expect(w.gets.length).toBe(1)
  expect(w.sets).toEqual([])
})

for (const [minutes, isWritten] of [
  [9, false],
  [11, true],
] as const) {
  test(`a session ${minutes} minutes old: the first look ${isWritten ? 'writes' : 'does not write'} its auto title`, async ($, on) => {
    const w = titleWorld(on, sessionInfo('Yedek planı', 'auto', new Date(NOW - minutes * 60_000).toISOString()))
    await startTitled($)
    await $.turn.start(mainTurn('t1'))
    await w.clock.advance(1_000)
    expect(w.sets.length).toBe(isWritten ? 1 : 0)
  })
}

test('three stuck looks pause the looks like three failed ones', async ($, on) => {
  const w = titleWorld(on, sessionInfo('Yedek planı', 'auto'))
  w.app.gate = gateOf().gate
  await startTitled($)
  const settle = () => new Promise(resolve => setTimeout(resolve, 50))
  for (const [i, id] of ['t1', 't2', 't3'].entries()) {
    await $.turn.start(mainTurn(id))
    void w.clock.advance(1_000)
    await until(() => w.gets.length === i + 1)
    void w.clock.advance(TWO_MINUTES)
    await settle()
  }
  await $.turn.start(mainTurn('t4'))
  void w.clock.advance(1_000)
  await settle()
  expect(w.gets.length).toBe(3)
  expect(w.sets).toEqual([])
})

test('a look given up as stuck writes nothing when it ends late', async ($, on) => {
  const w = titleWorld(on, sessionInfo('Yedek planı', 'auto'))
  const late = gateOf()
  w.app.gate = late.gate
  await startTitled($)
  void w.clock.advance(1_000)
  await until(() => w.gets.length === 1)
  void w.clock.advance(TWO_MINUTES)
  await until(() => false)
  late.open()
  await until(() => false)
  expect(w.sets).toEqual([])
})

test('six refused renames in all stop the writes for good', async ($, on) => {
  const w = titleWorld(on, sessionInfo('Yedek planı', 'auto'))
  w.app.setError = true
  await startTitled($)
  for (let round = 0; round < 3; round++) {
    for (const id of ['a', 'b', 'c']) {
      await $.turn.start(mainTurn(`${round}${id}`))
      await w.clock.advance(1_000)
    }
    await w.clock.advance(30 * 60_000)
  }
  expect(w.sets.length).toBe(6)
  expect(w.gets.length).toBe(6)
})

test('a turn start replaces the pending look after a turn end: one look, not two', async ($, on) => {
  const w = titleWorld(on, sessionInfo('', 'none'))
  await startTitled($)
  await $.turn.complete(turnEnd('t1'))
  await $.turn.start(mainTurn('t2'))
  await w.clock.advance(1_000)
  expect(w.gets.length).toBe(1)
  await w.clock.advance(60_000)
  expect(w.gets.length).toBe(1)
})

test('a look the app does not answer holds up no turn and starts no second look', async ($, on) => {
  const w = titleWorld(on, sessionInfo('Yedek planı', 'auto'))
  const { gate, open } = gateOf()
  w.app.gate = gate
  await startTitled($)
  expect(await $.turn.start(mainTurn('t1'))).toEqual({ turnId: 't1' })
  const first = w.clock.advance(1_000)
  await until(() => w.gets.length === 1)
  expect(await $.turn.start(mainTurn('t2'))).toEqual({ turnId: 't2' })
  const second = w.clock.advance(1_000)
  await until(() => false)
  expect(w.gets.length).toBe(1)
  w.app.gate = undefined
  open()
  await first
  await second
  await until(() => w.sets.length === 1)
  expect(w.sets).toEqual([{ session_id: 'self', title: 'Yedek planı' }])
})

test('a look stuck for two minutes no longer holds back the next one', async ($, on) => {
  const w = titleWorld(on, sessionInfo('Yedek planı', 'auto'))
  const { gate } = gateOf()
  w.app.gate = gate
  await startTitled($)
  await $.turn.start(mainTurn('t1'))
  void w.clock.advance(1_000)
  await until(() => w.gets.length === 1)
  void w.clock.advance(TWO_MINUTES)
  await until(() => false)
  w.app.gate = undefined
  await $.turn.start(mainTurn('t2'))
  void w.clock.advance(1_000)
  await until(() => w.sets.length === 1)
  expect(w.gets.length).toBe(2)
  expect(w.sets).toEqual([{ session_id: 'self', title: 'Yedek planı' }])
})

test('three failed looks in a row pause the looks for 30 minutes; it does not throw out of the turn', async ($, on) => {
  const w = titleWorld(on, new Error('no such server: ccd_session_mgmt'))
  await startTitled($)
  for (const id of ['t1', 't2', 't3', 't4']) {
    expect(await $.turn.start(mainTurn(id))).toEqual({ turnId: id })
    await w.clock.advance(1_000)
  }
  expect(w.gets.length).toBe(3)
  await w.clock.advance(30 * 60_000)
  w.app.info = sessionInfo('Yedek planı', 'auto')
  await $.turn.start(mainTurn('t5'))
  await w.clock.advance(1_000)
  expect(w.gets.length).toBe(4)
  expect(w.sets).toEqual([{ session_id: 'self', title: 'Yedek planı' }])
})

test('only failures in a row count: a good look between them starts the count again', async ($, on) => {
  const w = titleWorld(on, new Error('timeout'))
  await startTitled($)
  const look = async (id: string) => {
    await $.turn.start(mainTurn(id))
    await w.clock.advance(1_000)
  }
  await look('t1')
  await look('t2')
  w.app.info = sessionInfo('', 'none')
  await look('t3')
  w.app.info = new Error('timeout')
  await look('t4')
  await look('t5')
  await look('t6')
  expect(w.gets.length).toBe(6)
  await look('t7')
  expect(w.gets.length).toBe(6)
})

for (const [what, info, isError] of [
  ['an error answer', sessionInfo('Yedek planı', 'auto'), true],
  ['text that is not JSON', 'Error: no session', false],
  ['JSON that is not a session', { error: 'not found' }, false],
] as const) {
  test(`${what} from get_session counts as a failure`, async ($, on) => {
    const w = titleWorld(on, info)
    w.app.isError = isError
    await startTitled($)
    for (const id of ['t1', 't2', 't3', 't4']) {
      await $.turn.start(mainTurn(id))
      await w.clock.advance(1_000)
    }
    expect(w.gets.length).toBe(3)
    expect(w.sets).toEqual([])
  })
}

test('a rename the app refuses is tried again; three refusals in a row pause the looks', async ($, on) => {
  const w = titleWorld(on, sessionInfo('Yedek planı', 'auto'))
  w.app.setError = true
  await startTitled($)
  for (const id of ['t1', 't2', 't3', 't4']) {
    await $.turn.start(mainTurn(id))
    await w.clock.advance(1_000)
  }
  expect(w.sets.length).toBe(3)
  expect(w.gets.length).toBe(3)
})

test('a title the app keeps setting back to auto is written three times, then left', async ($, on) => {
  const w = titleWorld(on, sessionInfo('Yedek planı', 'auto'))
  w.app.keeps = false
  await startTitled($)
  for (const id of ['t1', 't2', 't3', 't4', 't5']) await fullTurn($, w, id)
  expect(w.sets.length).toBe(3)
  expect(w.gets.length).toBe(3)
})

// ---------------------------------------------------------------- repo analysis D (2026-12-27)

// OUTPUT with another text and only one session of this title.
const oneSession = (title: string) => ({ ...outputWith([sessionOf('o1', title, ACTIVE, WRITTEN)]), text: title })

test('a read of the notes that ends after a newer one does not replace it', async ($, on) => {
  const w = world(on, [ok(OUTPUT), ok(oneSession('Eski okuma')), ok(oneSession('Yeni okuma'))])
  const ui = await openBulk($, on)
  const { gate, open } = gateOf()
  w.gates.set(1, gate)

  const slow = $.command.run(RUN)
  await until(() => w.runs.length === 2)
  await ui.press({ key: 'refresh' })
  await ui.redraw()
  expect(await headings(ui)).toEqual(['Yeni okuma'])

  open()
  await slow
  await ui.redraw()
  expect(await headings(ui)).toEqual(['Yeni okuma'])
  await ui.unmount()
})

test('a read that ends before a newer one is drawn, and the newer one replaces it', async ($, on) => {
  const w = world(on, [ok(OUTPUT), ok(oneSession('İlk okuma')), ok(oneSession('Son okuma'))])
  const ui = await openBulk($, on)
  const { gate, open } = gateOf()
  w.gates.set(2, gate)

  await ui.press({ key: 'refresh' })
  const second = $.command.run(RUN)
  await until(() => w.runs.length === 3)
  await ui.redraw()
  expect(await headings(ui)).toEqual(['İlk okuma'])

  open()
  await second
  await ui.redraw()
  expect(await headings(ui)).toEqual(['Son okuma'])
  await ui.unmount()
})

test('the last-resort output of the script shows its error', async ($, on) => {
  world(on, [ok({ host: 'x', generated: 0, sessions: [], error: 'disk dolu' })])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect((await $.command.run(RUN)).text).toBe('Oturumlar okunamadı: disk dolu')
})

test('an output over the limit of the engine says so, for the list and for the search', async ($, on) => {
  const cutOff = () => ({ exitCode: 0, stdout: '{"machines": [', stderr: '', isStdoutTruncated: true })
  world(on, [cutOff])
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect((await $.command.run(RUN)).text).toBe(
    'Oturumlar okunamadı: sessions.py çıktısı 4 MB sınırını aştı. Zaman menüsünden daha kısa bir süre seç.',
  )
  expect((await $.command.run({ ...RUN, args: 'ara kart' })).text).toBe(
    'Arama yapılamadı: sessions.py çıktısı 4 MB sınırını aştı.',
  )
})

test('a send without an answer ends after 2 min and the next session gets its request', async ($, on) => {
  const never = new Promise<Delivery>(() => undefined)
  const out = outputWith([sessionOf('a1', 'A işi', ACTIVE, WRITTEN), sessionOf('b1', 'B işi', ACTIVE - 60, WRITTEN)])
  const w = bulkWorld(
    on,
    peersNamed({ name: 'A işi', ref: 'a' }, { name: 'B işi', ref: 'b' }),
    to => (to.startsWith('A') ? never : { isDelivered: true }),
    out,
  )
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:A işi [a]' })
  await ui.press({ key: 'pick:B işi [b]' })
  const press = ui.press({ key: 'send' })
  await until(() => w.sends.length === 1)

  await w.clock.advance(119_000)
  expect(w.sends).toHaveLength(1)
  await w.clock.advance(1_000)
  await press
  expect(w.sends.map(x => x.to)).toEqual(['A işi [a]', 'B işi [b]'])
  await ui.redraw()
  expect(await ui.find({ type: 'Text', text: 'gönderilemedi: 2 dk cevap gelmedi, istek gitmiş olabilir' })).toBeDefined()
  expect(w.toasts.at(-1)).toBe('1 gönderildi, 1 gönderilemedi: "A işi"')
  await ui.unmount()
})

test('a wake that the Desktop app does not answer ends after 2 min', async ($, on) => {
  const list = desktopList(ZETA_LAST + 30)
  const w = bulkWorld(on, LIVE_KART, undefined, OUTPUT, ((e: unknown) =>
    JSON.stringify(e).includes('send_message') ? new Promise(() => undefined) : list(e)) as () => unknown)
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:desk:local_z' })
  const press = ui.press({ key: 'send' })
  await until(() => w.mcpCalls.some(c => JSON.stringify(c).includes('send_message')))

  await w.clock.advance(120_000)
  await press
  await ui.redraw()
  expect(await ui.find({ type: 'Text', text: 'gönderilemedi: 2 dk cevap gelmedi, istek gitmiş olabilir' })).toBeDefined()
  await ui.unmount()
})

test('/oturum answers when the Desktop list and ListAgents give no answer in 1 min', async ($, on) => {
  const w = world(on, [ok(OUTPUT)], () => new Promise(() => undefined))
  on('tool.call', () => new Promise<never>(() => undefined))
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const run = $.command.run(RUN)
  await until(() => w.runs.length === 1 && w.mcpCalls.some(c => JSON.stringify(c).includes('list_sessions')))

  await w.clock.advance(60_000)
  expect((await run).text).toBe('ÖZET METNİ')
  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /^Arşiv listesi okunamadı: 1 dk cevap gelmedi\./ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: 'Oturum listesi alınamadı: 1 dk cevap gelmedi' })).toBeDefined()
  await ui.unmount()
})

test('a request shows the sessions that wait for their turn', async ($, on) => {
  const { gate, open } = gateOf()
  const names = ['A işi', 'B işi', 'C işi']
  const out = outputWith(names.map((t, i) => sessionOf(`s${i}`, t, ACTIVE - i * 60, WRITTEN)))
  const w = bulkWorld(
    on,
    peersNamed(...names.map((name, i) => ({ name, ref: `r${i}` }))),
    to => (to.startsWith('B') ? gate.then(() => ({ isDelivered: true as const })) : { isDelivered: true }),
    out,
  )
  const ui = await openBulk($, on)
  for (let i = 0; i < 3; i++) await ui.press({ key: `pick:${names[i]} [r${i}]` })
  const press = ui.press({ key: 'send' })
  await until(() => w.sends.length === 2)
  await ui.redraw()
  expect(
    await ui.find({ type: 'Text', text: 'Devir notu yazdırma sürüyor: 0/1 yazıldı · 2 oturum sırada. Gönderim sürüyor.' }),
  ).toBeDefined()
  expect(await ui.findAll({ type: 'Text', text: 'devir isteği sırada' })).toHaveLength(2)

  open()
  await press
  await ui.redraw()
  expect(await ui.findAll({ type: 'Text', text: 'devir isteği sırada' })).toHaveLength(0)
  await ui.unmount()
})

test('a request that was cut names the sessions it did not reach', async ($, on) => {
  const out = outputWith([sessionOf('a1', 'A işi', ACTIVE, WRITTEN), sessionOf('b1', 'B işi', ACTIVE - 60, WRITTEN)])
  // Every value the mod writes for the request. After the cut the state answers the one from
  // the middle of the send, as after a reload: A is sent, B still waits, nothing sends.
  const writes: unknown[] = []
  let cut = false
  on('state.set', (_, e, next) => {
    if (e.key === 'sent') writes.push(e.value)
    return next(e)
  })
  on('state.get', (_, e, next) =>
    cut && e.key === 'sent' ? ({ value: { value: writes[1], version: 99 } } as never) : next(e),
  )
  bulkWorld(on, peersNamed({ name: 'A işi', ref: 'a' }, { name: 'B işi', ref: 'b' }), undefined, out)
  const ui = await openBulk($, on)
  await ui.press({ key: 'pick:A işi [a]' })
  await ui.press({ key: 'pick:B işi [b]' })
  await ui.press({ key: 'send' })

  cut = true
  await ui.redraw()
  expect(await ui.find({ type: 'Text', text: 'gönderilemedi: gönderim yarıda kaldı' })).toBeDefined()
  expect(
    await ui.find({ type: 'Text', text: /^Devir notu yazdırma sürüyor: 0\/1 yazıldı · 1 oturuma gönderilemedi: "B işi" \(gönderim yarıda kaldı\)/ }),
  ).toBeDefined()
  await ui.unmount()
})

// One session moved to the other login: the same title and folder, the newer transcript has the
// other account. `gap` is the seconds from the end of the old transcript to the start of the new one.
const movedSession = (gap: number) => {
  const old = { ...sessionOf('w1', 'Taşınan iş', ACTIVE - 7200, ACTIVE - 7200), account: 'work', cwd: '/w/t', firstActivity: ACTIVE - 9000 }
  const moved = { ...sessionOf('p1', 'Taşınan iş', ACTIVE, ACTIVE), account: 'personal', cwd: '/w/t', firstActivity: ACTIVE - 7200 + gap }
  const self = (id: string, account: string) => ({ ...sessionOf(id, `Panel ${account}`, ACTIVE + 60, null), account, cwd: '/w/self' })
  return outputWith([moved, old, self('self-w', 'work'), self('self-p', 'personal')])
}
const MOVED_DESK = archiveOf([
  { sessionId: 'local_w', title: 'Taşınan iş', cwd: '/w/t', isArchived: false, lastActivityAt: new Date(ACTIVE * 1000).toISOString() },
])

test('the Desktop session belongs to the transcript of the current account, not to the newer one of the other login', async ($, on) => {
  on('session.id', () => ({ value: 'self-w' }))
  const w = bulkWorld(on, { sections: [] }, undefined, movedSession(3600), MOVED_DESK)
  const ui = await openBulk($, on)

  expect(await headings(ui)).toEqual(['Panel work', 'Taşınan iş'])
  expect(await ui.find({ type: 'Text', text: /^mac · work · .* · kapalı$/ })).toBeDefined()
  await ui.press({ key: 'pick:desk:local_w' })
  await ui.redraw()
  await ui.press({ key: 'send' })
  // The request holds the transcript of this account, so its note is the one that is followed.
  const call = JSON.stringify(w.mcpCalls.find(c => JSON.stringify(c).includes('send_message')))
  expect(call).toContain('local_w')
  await ui.select({ key: 'account', value: '__all' })
  await ui.redraw()
  expect(await ui.find({ type: 'Button', key: 'pick:sess:mac:p1' })).toBeDefined()
  await ui.unmount()
})

test('an archived session hides only the transcript of the current account', async ($, on) => {
  on('session.id', () => ({ value: 'self-w' }))
  world(on, [ok(movedSession(3600))], archiveOf([
    { sessionId: 'local_w', title: 'Taşınan iş', cwd: '/w/t', isArchived: true, lastActivityAt: new Date(ACTIVE * 1000).toISOString() },
  ]))
  const ui = await openBulk($, on)
  expect(await headings(ui)).toEqual(['Panel work'])

  await ui.select({ key: 'account', value: '__all' })
  await ui.redraw()
  expect((await headings(ui)).filter(t => t === 'Taşınan iş')).toHaveLength(1)
  expect(await ui.find({ type: 'Text', text: /^mac · personal · .* · kapalı$/ })).toBeDefined()
  await ui.unmount()
})

test('an old copy stays drawn while the filters leave its newer copy out', async ($, on) => {
  on('session.id', () => ({ value: 'self-w' }))
  world(on, [ok(movedSession(3600))])
  const ui = await openBulk($, on)
  expect(await headings(ui)).toEqual(['Panel work', 'Taşınan iş'])
  expect(await ui.find({ type: 'Text', text: /^mac · work · .* · eski kopya$/ })).toBeDefined()
  expect(await footerOf(ui)).not.toContain('eski kopya')

  await ui.select({ key: 'account', value: '__all' })
  await ui.redraw()
  expect((await headings(ui)).filter(t => t === 'Taşınan iş')).toHaveLength(1)
  expect(await footerOf(ui)).toContain(' · eski kopya 1 gizli')
  await ui.unmount()
})

test('a move to the other login within 10 min is a /clear chain only for that login', async ($, on) => {
  let me = 'self-w'
  on('session.id', () => ({ value: me }))
  world(on, [ok(movedSession(180))])
  const ui = await openBulk($, on)
  expect(await headings(ui)).toEqual(['Panel work', 'Taşınan iş'])
  expect(await footerOf(ui)).not.toContain('/clear öncesi')

  me = 'self-p'
  await ui.press({ key: 'refresh' })
  await ui.redraw()
  expect(await headings(ui)).toEqual(['Panel personal', 'Taşınan iş'])
  expect(await footerOf(ui)).toContain(' · /clear öncesi 1 gizli')
  await ui.unmount()
})

test('a peer takes the session of the current account before a newer one of the other login', async ($, on) => {
  on('session.id', () => ({ value: 'self-w' }))
  bulkWorld(on, peersNamed({ name: 'Taşınan iş', ref: 't' }), undefined, movedSession(3600))
  const ui = await openBulk($, on)
  expect(await ui.find({ type: 'Text', text: /^mac · work · .* · boşta$/ })).toBeDefined()
  await ui.unmount()
})
