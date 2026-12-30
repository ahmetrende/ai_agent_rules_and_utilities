import { expect, mock, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'
import type { On } from 'claude-code'

// The test's own $: its session noun raises session.end, the $ of a hook has no such call.
type Kit = Parameters<TestBody>[0]

const SID = 'aaaaaaaa-0000-4000-8000-000000000001'
const NEW = 'bbbbbbbb-0000-4000-8000-000000000002'
const FLAG = `/home/u/.claude/hooks/state/${SID}.ready`
// What the Stop hook writes when the notes are ready and running background work holds the clear back.
const HELD = `/home/u/.claude/hooks/state/${SID}.held`
const HELD_ROW = 'Clear düğmesi yok: arka planda iş sürüyor (subagent:running). İş bitince /devam yaz. Beklemeden temizlemek için /clear, sonra "devam" yaz.'
// 2026-12-27 11:42 UTC is 14:42 in Turkey.
const READY = { handoff: '/p/.claude/x-handoff.md', written: Date.parse('2026-12-27T11:42:00Z') / 1000, tokens: 349_600, ts: 1 }
const GO = 'devam (kullanıcı "Clear yap ve devam et" düğmesine bastı)'
const DEVAM = 'devam (kullanıcı /devam yazdı)'
// What the mod sends when /devam finds no ready notes. hooks/context-pressure.sh takes the first
// words for a handoff ask (CLEAR_ASK_RE) in a prompt of at most 400 characters.
const ASK = "clear'a hazırlan (kullanıcı /devam yazdı). Yalnız devir notlarını yaz: not hazır olunca oturum kendiliğinden temizlenir ve iş sürer."

const BAND = {
  plugin: 'clear-flow',
  component: 'AbovePrompt',
  props: {
    hasSurvey: false,
    isCollapsed: false,
    isWorking: false,
    maxRows: 10,
    bodyColumns: 100,
    scroll: { offset: 0, bodyRows: 10 },
    view: {},
  },
} as const

// The engine beneath the mod. A clear raises session.end and gives the session a new id, as
// Claude Code does. `clear` changes that: it can fail or do nothing.
const world = ($: Kit, on: On, options: { flag?: unknown; env?: Record<string, string>; clear?: 'fail' | 'nothing'; reload?: 'fail'; place?: 'undrawn' | 'fail'; saved?: string; ask?: 'fail' | 'drop' } = {}) => {
  const disk = new Map<string, string>()
  if (options.flag !== undefined) {
    disk.set(FLAG, typeof options.flag === 'string' ? options.flag : JSON.stringify(options.flag))
  }
  const calls: string[] = []
  const toasts: string[] = []
  const reads: string[] = []
  const rows: string[] = [] // the ids that $.ui.place got
  const notes: string[] = [] // the rows for the model
  let sid = SID
  // What $.session.info says: busy while a turn runs.
  const state: { status: 'idle' | 'busy' } = { status: 'idle' }
  mock.env(on, options.env ?? { HOME: '/home/u' })
  const clock = mock.clock(on, { now: Date.parse('2026-12-27T12:00:00Z') })
  on('session.id', () => ({ value: sid }))
  on('session.info', () => ({ value: { state: { status: state.status } } }) as never)
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.end', (_, e) => {
    if (e.reason === 'clear') {
      sid = NEW
      disk.delete(FLAG) // the note loader removes it
    }
    return { sessionId: e.sessionId }
  })
  on('command.register', (_, e) => (calls.push(`register ${e.name}`), { value: { command: e.name } }))
  on('command.run', async (_, e) => {
    if (e.command === 'reload-skills') {
      calls.push('reload-skills')
      if (options.reload === 'fail') throw new Error('no reload')
    }
    if (e.command !== 'clear') return { text: '' }
    calls.push('clear')
    if (options.clear === 'fail') throw new Error('no clear')
    if (options.clear !== 'nothing') await $.session.end({ reason: 'clear', sessionId: sid, resume: { id: sid } } as never)
    return { text: '' }
  })
  on('prompt.submit', (_, e) => {
    calls.push(`prompt ${e.text}`)
    if (e.text === ASK && options.ask === 'fail') throw new Error('no prompt')
    if (e.text === ASK && options.ask === 'drop') return { drop: 'held' }
    return { text: e.text }
  })
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.complete', (_, e) => ({ text: e.answer }))
  on('fs.read', (_, e) => {
    reads.push(e.path)
    const text = disk.get(e.path)
    if (text === undefined) throw new Error(`ENOENT: ${e.path}`)
    return { value: text }
  })
  on('ui.toast', (_, e) => (toasts.push(String(e.text)), { value: undefined }))
  on('ui.log', () => ({ value: undefined }))
  on('ui.place', (_, e) => {
    if (options.place === 'fail') throw new Error('no place')
    calls.push('place')
    rows.push(e.id)
    const requestId = `row:${e.id}`
    return { value: options.place === 'undrawn' ? { isPlaced: false, requestId, reason: 'no app' } : { isPlaced: true, requestId } }
  })
  on('session.append', (_, e, next) => {
    const message = e.message as unknown as { type: string; content: { text: string }[] }
    notes.push(`${message.type}: ${message.content.map(b => b.text).join('')}`)
    return next(e)
  })
  on('session.messages', () => ({
    value: options.saved === undefined ? [] : [
      { role: 'assistant', text: options.saved, toolUses: [] },
      { role: 'assistant', text: '', toolUses: [] },
      { role: 'user', text: 'x', toolUses: [] },
    ],
  }) as never)
  return { disk, calls, toasts, reads, clock, rows, notes, state }
}

const end = (extra: object = {}) =>
  ({ answer: 'ok', durationMs: 1, isAborted: false, turnId: 't1', reason: 'answer', ...extra }) as never
const typed = (text: string, extra: object = {}) =>
  ({ text, wait: false, origin: { kind: 'composer' }, ...extra }) as never

const mount = ($: any, props: object = {}, surface = 'desktop') =>
  $.ui.mount({ ...BAND, props: { ...BAND.props, ...props }, surface })
const labels = async (ui: any) => {
  const out: string[] = []
  for (const key of ['go', 'wait']) if (await ui.find({ key })) out.push(key)
  return out
}
// True when the row says what holds the clear back.
const hasReason = async (ui: any, text = /arka planda/) => Boolean(await ui.find({ type: 'Text', text }))

test('ready notes: the row has the size, the write time and two buttons, on every surface', async ($, on) => {
  world($, on, { flag: READY })
  await $.turn.complete(end())
  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile']) {
    const ui = await mount($, {}, surface)
    expect((await ui.find({ type: 'Text', text: /350K/ }))?.text).toBe('~350K · not 14:42 · /devam da olur')
    expect(await labels(ui)).toEqual(['go', 'wait'])
    await ui.unmount()
  }
})

test('no flag: no row', async ($, on) => {
  world($, on)
  await $.turn.complete(end())
  const ui = await mount($)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
})

test('a broken flag or one without a handoff: no row', async ($, on) => {
  const w = world($, on, { flag: '{"handoff": "/p/x' })
  await $.turn.complete(end())
  let ui = await mount($)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
  w.disk.set(FLAG, JSON.stringify({ written: 1, tokens: 1 }))
  await $.turn.complete(end())
  ui = await mount($)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
})

test('an unknown size is left out', async ($, on) => {
  world($, on, { flag: { ...READY, tokens: null } })
  await $.turn.complete(end())
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: /not 14:42/ }))?.text).toBe('not 14:42 · /devam da olur')
  await ui.unmount()
})

test('a survey, a running turn or the transcript of an agent: no row', async ($, on) => {
  world($, on, { flag: READY })
  await $.turn.complete(end())
  for (const props of [{ hasSurvey: true }, { isWorking: true }, { view: { agentId: 'a1' } }]) {
    const ui = await mount($, props)
    expect(await labels(ui)).toEqual([])
    await ui.unmount()
  }
})

// Ready notes that running background work holds back: the row says so, where the buttons would
// be (2026-12-30: no button came and nothing on the screen said why).
test('a held file and no flag: the row gives the reason, without buttons', async ($, on) => {
  const w = world($, on)
  w.disk.set(HELD, JSON.stringify({ kinds: 'subagent:running', ts: 1 }))
  await $.turn.complete(end())
  for (const surface of ['terminal', 'desktop']) {
    const ui = await mount($, {}, surface)
    expect((await ui.find({ type: 'Text', text: /arka planda/ }))?.text).toBe(HELD_ROW)
    expect(await labels(ui)).toEqual([])
    await ui.unmount()
  }
})

test('a held file without kinds or a broken one: a reason without brackets, or no row', async ($, on) => {
  const w = world($, on)
  w.disk.set(HELD, JSON.stringify({ ts: 1 }))
  await $.turn.complete(end())
  let ui = await mount($)
  expect((await ui.find({ type: 'Text', text: /arka planda/ }))?.text).toBe('Clear düğmesi yok: arka planda iş sürüyor. İş bitince /devam yaz. Beklemeden temizlemek için /clear, sonra "devam" yaz.')
  await ui.unmount()
  w.disk.set(HELD, '{"kinds": "sub')
  await $.turn.complete(end())
  ui = await mount($)
  expect(await hasReason(ui)).toBe(false)
  await ui.unmount()
})

test('a flag wins over a held file: the buttons, not the reason', async ($, on) => {
  const w = world($, on, { flag: READY })
  w.disk.set(HELD, JSON.stringify({ kinds: 'subagent:running', ts: 1 }))
  await $.turn.complete(end())
  const ui = await mount($)
  expect(await labels(ui)).toEqual(['go', 'wait'])
  expect(await hasReason(ui)).toBe(false)
  await ui.unmount()
})

test('the reason goes away with a prompt, a new turn, a survey and a running turn', async ($, on) => {
  const w = world($, on)
  w.disk.set(HELD, JSON.stringify({ kinds: 'monitor:running', ts: 1 }))
  await $.turn.complete(end())
  for (const props of [{ hasSurvey: true }, { isWorking: true }, { view: { agentId: 'a1' } }]) {
    const ui = await mount($, props)
    expect(await hasReason(ui)).toBe(false)
    await ui.unmount()
  }
  let ui = await mount($)
  expect(await hasReason(ui, /monitor:running/)).toBe(true)
  await ui.unmount()
  await $.prompt.submit(typed('soru'))
  ui = await mount($)
  expect(await hasReason(ui)).toBe(false)
  await ui.unmount()
  await $.turn.complete(end())
  await $.turn.start({ text: '', turnId: 't2' })
  await w.clock.advance(5_000)
  ui = await mount($)
  expect(await hasReason(ui)).toBe(false)
  await ui.unmount()
})

test('the work ended and the hook wrote the flag: the buttons replace the reason', async ($, on) => {
  const w = world($, on)
  w.disk.set(HELD, JSON.stringify({ kinds: 'subagent:running', ts: 1 }))
  await $.turn.complete(end())
  await $.turn.start({ text: '', turnId: 't2' })
  w.disk.delete(HELD)
  w.disk.set(FLAG, JSON.stringify(READY))
  await $.turn.complete(end({ turnId: 't2' }))
  const ui = await mount($)
  expect(await labels(ui)).toEqual(['go', 'wait'])
  expect(await hasReason(ui)).toBe(false)
  await ui.unmount()
})

test('the Stop hook writes the flag late: the row comes with a later look', async ($, on) => {
  const w = world($, on)
  await $.turn.complete(end())
  w.disk.set(FLAG, JSON.stringify(READY))
  await w.clock.advance(1_100)
  const ui = await mount($)
  expect(await labels(ui)).toEqual(['go', 'wait'])
  await ui.unmount()
})

test('the end of a subagent turn is no reason to look', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end({ agentId: 'a1' }))
  expect(w.reads).toEqual([])
})

test('a prompt or a new turn takes the row away', async ($, on) => {
  world($, on, { flag: READY })
  await $.turn.complete(end())
  await $.prompt.submit(typed('soru'))
  let ui = await mount($)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
  await $.turn.complete(end())
  await $.turn.start({ text: '', turnId: 't2' })
  ui = await mount($)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
})

test('a turn of a subagent or a slash command keeps the row', async ($, on) => {
  world($, on, { flag: READY })
  await $.turn.complete(end())
  await $.turn.start({ text: '', turnId: 't2', agentId: 'a1' })
  await $.prompt.submit(typed('/oturum', { command: { name: 'oturum', args: '' } }))
  const ui = await mount($)
  expect(await labels(ui)).toEqual(['go', 'wait'])
  await ui.unmount()
})

test('a late look of the last turn does not bring the row back into a new turn', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end())
  await $.turn.start({ text: '', turnId: 't2' })
  await w.clock.advance(5_000)
  const ui = await mount($)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
})

test('"Clear yap ve devam et": clear, then one message after the clear', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end())
  const ui = await mount($)
  await ui.press({ key: 'go' })
  await w.clock.advance(100)
  expect(w.calls).toEqual(['clear', 'reload-skills', 'place'])
  await w.clock.advance(5_000)
  expect(w.calls).toEqual(['clear', 'reload-skills', 'place', `prompt ${GO}`])
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
})

test('"Clear yap, bekle": clear and no message', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end())
  const ui = await mount($)
  await ui.press({ key: 'wait' })
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['clear', 'reload-skills', 'place'])
  expect(w.toasts).toEqual([])
  await ui.unmount()
})

test('two presses: one clear', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end())
  const ui = await mount($)
  await ui.press({ key: 'go' })
  await ui.press({ key: 'go' })
  await ui.press({ key: 'wait' })
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['clear', 'reload-skills', 'place', `prompt ${GO}`])
  await ui.unmount()
})

test('the flag is gone at the press: no clear, a toast, and the row goes away', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end())
  const ui = await mount($)
  w.disk.delete(FLAG)
  await ui.press({ key: 'go' })
  await w.clock.advance(10_000)
  expect(w.calls).toEqual([])
  expect(w.toasts.length).toBe(1)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
})

test('a clear that fails sends no message, and the next press works again', async ($, on) => {
  const w = world($, on, { flag: READY, clear: 'fail' })
  await $.turn.complete(end())
  const ui = await mount($)
  await ui.press({ key: 'go' })
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['clear'])
  expect(w.toasts.length).toBe(1)
  await ui.press({ key: 'go' })
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['clear', 'clear'])
  await ui.unmount()
})

test('a clear that ends no session sends no message', async ($, on) => {
  const w = world($, on, { flag: READY, clear: 'nothing' })
  await $.turn.complete(end())
  const ui = await mount($)
  await ui.press({ key: 'go' })
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['clear'])
  expect(w.toasts.length).toBe(1)
  await ui.unmount()
})

test('a message of the user after the clear wins over the message of the mod', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end())
  const ui = await mount($)
  await ui.press({ key: 'go' })
  await w.clock.advance(300)
  await $.prompt.submit(typed('başka iş'))
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['clear', 'reload-skills', 'place', 'prompt başka iş'])
  await ui.unmount()
})

test('/devam: registered, clears and goes on', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  expect(w.calls).toEqual(['register devam'])
  const r = await $.command.run({ command: 'devam', args: '' } as never)
  expect(r.text).toMatch(/temizleniyor/)
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['register devam', 'clear', 'reload-skills', 'prompt devam (kullanıcı /devam yazdı)'])
})

test('/devam with a text: the text goes along', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.command.run({ command: 'devam', args: '  önce testleri çalıştır ' } as never)
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['clear', 'reload-skills', 'prompt devam (kullanıcı /devam yazdı). Kullanıcının eklediği metin: önce testleri çalıştır'])
})

test('/devam twice: one clear, one message', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.command.run({ command: 'devam', args: '' } as never)
  await $.command.run({ command: 'devam', args: '' } as never)
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['clear', 'reload-skills', 'prompt devam (kullanıcı /devam yazdı)'])
})

test('skills that cannot be reloaded do not stop the message', async ($, on) => {
  const w = world($, on, { flag: READY, reload: 'fail' })
  await $.command.run({ command: 'devam', args: '' } as never)
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['clear', 'reload-skills', 'prompt devam (kullanıcı /devam yazdı)'])
  expect(w.toasts).toEqual([])
})

test('a typed /clear inside the process goes on when the notes are ready', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.session.end({ reason: 'clear', sessionId: SID, resume: { id: SID } } as never)
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['prompt devam (kullanıcı /clear yazdı)'])
})

test('a typed /clear without ready notes, or another end: no message', async ($, on) => {
  const w = world($, on)
  await $.session.end({ reason: 'clear', sessionId: SID, resume: { id: SID } } as never)
  w.disk.set(FLAG, JSON.stringify(READY))
  for (const reason of ['resume', 'logout', 'prompt_input_exit', 'other']) {
    await $.session.end({ reason, sessionId: SID, resume: { id: SID } } as never)
  }
  await w.clock.advance(10_000)
  expect(w.calls).toEqual([])
})

test('after a reload the row comes back from the flag', async ($, on) => {
  world($, on, { flag: READY })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const ui = await mount($)
  expect(await labels(ui)).toEqual(['go', 'wait'])
  await ui.unmount()
})

test('the state folder: CTX_PRESSURE_STATE_DIR, then CLAUDE_CONFIG_DIR, then HOME', async ($, on) => {
  const w = world($, on, { env: { HOME: '/home/u', CLAUDE_CONFIG_DIR: '/cfg' } })
  await $.turn.complete(end())
  expect(w.reads).toEqual([`/cfg/hooks/state/${SID}.ready`, `/cfg/hooks/state/${SID}.held`])
})

test('the state folder of the hook tests', async ($, on) => {
  const w = world($, on, { env: { HOME: '/home/u', CLAUDE_CONFIG_DIR: '/cfg', CTX_PRESSURE_STATE_DIR: '/st' } })
  await $.turn.complete(end())
  expect(w.reads).toEqual([`/st/${SID}.ready`, `/st/${SID}.held`])
})

// The last answer after a clear: the old conversation leaves the screen, and the answer that the
// user was reading must not leave with it.
const ANSWER = '🎯 Kod yazıldı.\n\n- **Bulgu:** `dms_user`\n\nSenden:\n1. Ticket numarasını yaz.'
const placed = ($: any, id: string, surface = 'desktop', plugin = 'clear-flow') =>
  $.ui.mount({ plugin: 'clear-flow', component: 'Placed', requestId: `row:${id}`, props: { id, plugin }, surface })

const clearWith = async ($: any, w: ReturnType<typeof world>, key: 'go' | 'wait') => {
  const ui = await mount($)
  await ui.press({ key })
  await w.clock.advance(10_000)
  await ui.unmount()
}

test('after a clear the last answer stands in the conversation word for word, on every surface', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end({ answer: ANSWER }))
  await clearWith($, w, 'go')
  expect(w.rows.length).toBe(1)
  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile']) {
    const ui = await placed($, w.rows[0]!, surface)
    expect((await ui.find({ type: 'Markdown' }))?.text).toBe(ANSWER)
    expect((await ui.find({ type: 'Text', text: /son cevap/ })) !== undefined).toBe(true)
    await ui.unmount()
  }
})

test('the model gets the last answer too, and "Clear yap, bekle" shows it as well', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end({ answer: ANSWER }))
  await clearWith($, w, 'wait')
  expect(w.rows.length).toBe(1)
  expect(w.notes.length).toBe(1)
  expect(w.notes[0]!.startsWith('user: ')).toBe(true)
  expect(w.notes[0]!).toContain(ANSWER)
  expect(w.notes[0]!).toContain('sees it on the screen')
})

for (const place of ['undrawn', 'fail'] as const) {
  test(`nothing draws the row (${place}): the model is asked to write the answer out`, async ($, on) => {
    const w = world($, on, { flag: READY, place })
    await $.turn.complete(end({ answer: ANSWER }))
    await clearWith($, w, 'go')
    expect(w.notes.length).toBe(1)
    expect(w.notes[0]!).toContain('word for word')
    expect(w.calls.at(-1)).toBe(`prompt ${GO}`)
  })
}

test('the answer of a subagent is not the last answer, an empty one neither', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end({ answer: ANSWER }))
  await $.turn.complete(end({ answer: 'agent report', agentId: 'a1' }))
  await $.turn.complete(end({ answer: '' }))
  await clearWith($, w, 'go')
  expect(w.notes[0]!).toContain(ANSWER)
})

test('after a reload of the mod the last answer comes from the conversation', async ($, on) => {
  const w = world($, on, { flag: READY, saved: ANSWER })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await clearWith($, w, 'go')
  expect(w.notes[0]!).toContain(ANSWER)
})

test('no last answer: no row and no note, the clear goes on', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await clearWith($, w, 'go')
  expect(w.rows).toEqual([])
  expect(w.notes).toEqual([])
  expect(w.calls.at(-1)).toBe(`prompt ${GO}`)
})

test('a clear that failed shows no row', async ($, on) => {
  const w = world($, on, { flag: READY, clear: 'fail' })
  await $.turn.complete(end({ answer: ANSWER }))
  await clearWith($, w, 'go')
  expect(w.rows).toEqual([])
  expect(w.notes).toEqual([])
})

test('the rule above an answer keeps its own line on the screen, the model gets the text as it was', async ($, on) => {
  const rule = '\u2501'.repeat(30)
  const w = world($, on, { flag: READY })
  await $.turn.complete(end({ answer: `Handoff\n${rule}\nResult.\n\n- a\n- b` }))
  await clearWith($, w, 'go')
  const ui = await placed($, w.rows[0]!)
  expect((await ui.find({ type: 'Markdown' }))?.text).toBe(`Handoff\n\n${rule}\n\nResult.\n\n- a\n- b`)
  await ui.unmount()
  expect(w.notes[0]!).toContain(`Handoff\n${rule}\nResult.`)
})

const SIZE = 'CLEAR \u00b7 ~487K tokens \u00b7 is bitti \u00b7 handoff 15:06 \u00b7 /p/x-handoff.md'

test('the size line of the cleared conversation stays behind, for the user and for the model', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end({ answer: `Result.\n\nCLEAR yazma.\n\nSenden: yok.\n\n${SIZE}` }))
  await clearWith($, w, 'go')
  const ui = await placed($, w.rows[0]!)
  expect((await ui.find({ type: 'Markdown' }))?.text).toBe('Result.\n\nCLEAR yazma.\n\nSenden: yok.')
  await ui.unmount()
  expect(w.notes[0]!).not.toContain('487K')
  expect(w.notes[0]!).toContain('Senden: yok.')
})

test('a turn that ended with the size line alone: the answer before it is carried', async ($, on) => {
  const w = world($, on, { flag: READY, saved: `The answer.\n\n${SIZE}` })
  await $.turn.complete(end({ answer: 'an older answer' }))
  await $.turn.complete(end({ answer: SIZE }))
  await clearWith($, w, 'go')
  const ui = await placed($, w.rows[0]!)
  expect((await ui.find({ type: 'Markdown' }))?.text).toBe('The answer.')
  await ui.unmount()
})

test('control characters leave the text, a row of another plugin stays alone', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end({ answer: 'a\r\n\u001b[1mb\tc' }))
  await clearWith($, w, 'go')
  const ui = await placed($, w.rows[0]!)
  expect((await ui.find({ type: 'Markdown' }))?.text).toBe('a\n[1mb\tc')
  await ui.unmount()
  const other = await placed($, w.rows[0]!, 'desktop', 'notes')
  expect(await other.find({ type: 'Markdown' })).toBe(undefined)
  await other.unmount()
})

test('a second clear places a new row, and the old one draws nothing', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end({ answer: 'first' }))
  await clearWith($, w, 'go')
  w.disk.set(FLAG.replace(SID, NEW), JSON.stringify(READY))
  await $.turn.complete(end({ answer: 'second' }))
  await clearWith($, w, 'go')
  expect(new Set(w.rows).size).toBe(2)
  const old = await placed($, w.rows[0]!)
  expect(await old.find({ type: 'Markdown' })).toBe(undefined)
  await old.unmount()
  const now = await placed($, w.rows[1]!)
  expect((await now.find({ type: 'Markdown' }))?.text).toBe('second')
  await now.unmount()
})

test('a typed /clear inside the process shows the last answer when the notes are ready', async ($, on) => {
  const w = world($, on, { flag: READY })
  await $.turn.complete(end({ answer: ANSWER }))
  await $.session.end({ reason: 'clear', sessionId: SID, resume: { id: SID } } as never)
  await w.clock.advance(10_000)
  expect(w.calls).toEqual(['place', 'prompt devam (kullanıcı /clear yazdı)'])
  expect(w.notes[0]!).toContain(ANSWER)
})

// /devam without ready notes: the mod asks the session for the notes, and clears when they are
// there. One request for each /devam: the wait ends with a clear or with one toast.
const devam = ($: Kit, args = '') => $.command.run({ command: 'devam', args } as never)
// A prompt of a plugin as the turn gets it.
const framed = (text: string) => `The clear-flow plugin sent a message:\n${text}\n\nAddress the message above.`
// The turn that the request starts. The Stop hook of a turn that wrote good notes leaves the flag.
const noteTurn = async ($: Kit, w: ReturnType<typeof world>, flag: string | null = FLAG) => {
  await $.turn.start({ text: framed(ASK), turnId: 'n1' })
  if (flag !== null) w.disk.set(flag, JSON.stringify(READY))
  await $.turn.complete(end({ answer: 'Notlar yazıldı.', turnId: 'n1' }))
}

test('/devam without ready notes: asks for the notes, then clears and goes on', async ($, on) => {
  const w = world($, on)
  const r = await devam($)
  expect(r.text).toMatch(/not yazılıyor/)
  await w.clock.advance(100)
  expect(w.calls).toEqual([`prompt ${ASK}`])
  await noteTurn($, w)
  await w.clock.advance(10_000)
  expect(w.calls).toEqual([`prompt ${ASK}`, 'clear', 'reload-skills', `prompt ${DEVAM}`])
  expect(w.toasts).toEqual([])
})

test('the answer that stood on the screen at /devam is carried, not the reply of the note turn', async ($, on) => {
  const w = world($, on)
  await $.turn.complete(end({ answer: ANSWER }))
  await devam($)
  await w.clock.advance(100)
  await noteTurn($, w)
  await w.clock.advance(10_000)
  expect(w.notes.length).toBe(1)
  expect(w.notes[0]!).toContain(ANSWER)
  expect(w.notes[0]!).not.toContain('Notlar yazıldı.')
})

test('/devam without ready notes: a flag that the Stop hook writes late still clears', async ($, on) => {
  const w = world($, on)
  await devam($)
  await w.clock.advance(100)
  await noteTurn($, w, null)
  w.disk.set(FLAG, JSON.stringify(READY))
  await w.clock.advance(10_000)
  expect(w.calls).toEqual([`prompt ${ASK}`, 'clear', 'reload-skills', `prompt ${DEVAM}`])
  expect(w.toasts).toEqual([])
})

test('ready notes that background work holds back: the toast gives that reason, no clear', async ($, on) => {
  const w = world($, on)
  await devam($)
  await w.clock.advance(100)
  await noteTurn($, w, null)
  w.disk.set(HELD, JSON.stringify({ kinds: 'subagent:running', ts: 1 }))
  await w.clock.advance(20_000)
  expect(w.calls).toEqual([`prompt ${ASK}`])
  expect(w.toasts).toEqual([
    'Notlar hazır, ama arka planda iş sürüyor (subagent:running). Oturum temizlenmedi. İş bitince /devam yaz. Beklemeden temizlemek için /clear, sonra "devam" yaz.',
  ])
  // The toast is gone after seconds: the row keeps the reason.
  const ui = await mount($)
  expect((await ui.find({ type: 'Text', text: /arka planda/ }))?.text).toBe(HELD_ROW)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
})

test('the notes are not written: one toast, no clear and no second request', async ($, on) => {
  const w = world($, on)
  await devam($)
  await w.clock.advance(100)
  await noteTurn($, w, null)
  await w.clock.advance(20_000)
  expect(w.calls).toEqual([`prompt ${ASK}`])
  expect(w.toasts).toEqual(['Devir notu yazılamadı, oturum temizlenmedi.'])
  // The wait is over: a later turn with ready notes shows the row and clears nothing.
  await $.turn.start({ text: 'soru', turnId: 't9' })
  w.disk.set(FLAG, JSON.stringify(READY))
  await $.turn.complete(end({ turnId: 't9' }))
  await w.clock.advance(20_000)
  expect(w.calls).toEqual([`prompt ${ASK}`])
  expect(w.toasts.length).toBe(1)
  const ui = await mount($)
  expect(await labels(ui)).toEqual(['go', 'wait'])
  await ui.unmount()
})

for (const isContinued of [false, true]) {
  test(`the Stop hook sends the reply of the note turn back (${isContinued ? 'a new turn' : 'the same turn'}): the next end clears`, async ($, on) => {
    const w = world($, on)
    await devam($)
    await w.clock.advance(100)
    w.state.status = 'busy'
    await noteTurn($, w, null)
    if (isContinued) await $.turn.start({ text: '', turnId: 'n2' })
    await w.clock.advance(20_000)
    expect(w.calls).toEqual([`prompt ${ASK}`])
    expect(w.toasts).toEqual([])
    w.state.status = 'idle'
    w.disk.set(FLAG, JSON.stringify(READY))
    await $.turn.complete(end({ answer: SIZE, turnId: isContinued ? 'n2' : 'n1' }))
    await w.clock.advance(10_000)
    expect(w.calls).toEqual([`prompt ${ASK}`, 'clear', 'reload-skills', `prompt ${DEVAM}`])
    expect(w.toasts).toEqual([])
  })
}

test('a message of the user ends the wait: no clear, and the row comes as before', async ($, on) => {
  const w = world($, on)
  await devam($)
  await w.clock.advance(100)
  await $.prompt.submit(typed('başka iş'))
  await $.turn.start({ text: 'başka iş', turnId: 't2' })
  w.disk.set(FLAG, JSON.stringify(READY))
  await $.turn.complete(end({ turnId: 't2' }))
  await w.clock.advance(20_000)
  expect(w.calls).toEqual([`prompt ${ASK}`, 'prompt başka iş'])
  expect(w.toasts).toEqual([])
  const ui = await mount($)
  expect(await labels(ui)).toEqual(['go', 'wait'])
  await ui.unmount()
})

test('/devam while a turn runs: the turns before the request clear nothing and show no row', async ($, on) => {
  const w = world($, on)
  await devam($)
  await w.clock.advance(100)
  // The running turn ends with ready notes, then a prompt that waited longer gets its turn.
  w.disk.set(FLAG, JSON.stringify(READY))
  await $.turn.complete(end({ turnId: 't1' }))
  await $.turn.start({ text: 'eski soru', turnId: 't2' })
  await $.turn.complete(end({ turnId: 't2' }))
  await w.clock.advance(20_000)
  expect(w.calls).toEqual([`prompt ${ASK}`])
  expect(w.toasts).toEqual([])
  const ui = await mount($)
  expect(await labels(ui)).toEqual([])
  await ui.unmount()
  await noteTurn($, w)
  await w.clock.advance(10_000)
  expect(w.calls.at(-1)).toBe(`prompt ${DEVAM}`)
})

test('/devam twice without ready notes: one request, and the newest text goes along', async ($, on) => {
  const w = world($, on)
  await devam($)
  const r = await devam($, 'önce testleri çalıştır')
  expect(r.text).toMatch(/not yazılıyor/)
  await w.clock.advance(100)
  expect(w.calls).toEqual([`prompt ${ASK}`])
  await noteTurn($, w)
  await w.clock.advance(10_000)
  expect(w.calls.at(-1)).toBe(`prompt ${DEVAM}. Kullanıcının eklediği metin: önce testleri çalıştır`)
  expect(w.calls.filter(call => call === 'clear').length).toBe(1)
})

for (const ask of ['fail', 'drop'] as const) {
  test(`the request for the notes does not go out (${ask}): a toast, and the next /devam asks again`, async ($, on) => {
    const w = world($, on, { ask })
    await devam($)
    await w.clock.advance(100)
    expect(w.toasts).toEqual(['Devir notu isteği gitmedi, oturum temizlenmedi.'])
    await devam($)
    await w.clock.advance(100)
    expect(w.calls).toEqual([`prompt ${ASK}`, `prompt ${ASK}`])
  })
}

test('a typed /clear ends the wait', async ($, on) => {
  const w = world($, on)
  await devam($)
  await w.clock.advance(100)
  await $.session.end({ reason: 'clear', sessionId: SID, resume: { id: SID } } as never)
  await noteTurn($, w, FLAG.replace(SID, NEW))
  await w.clock.advance(20_000)
  expect(w.calls).toEqual([`prompt ${ASK}`])
  expect(w.toasts).toEqual([])
})

test('/devam while a turn runs: the answer of that turn is the one that is carried', async ($, on) => {
  const w = world($, on)
  await $.turn.complete(end({ answer: 'an older answer' }))
  await devam($)
  await w.clock.advance(100)
  await $.turn.complete(end({ answer: ANSWER, turnId: 't1' }))
  await noteTurn($, w)
  await w.clock.advance(10_000)
  expect(w.notes.length).toBe(1)
  expect(w.notes[0]!).toContain(ANSWER)
})

test('a second /devam while the request waits clears nothing, also with a ready flag', async ($, on) => {
  const w = world($, on)
  await devam($)
  await w.clock.advance(100)
  w.disk.set(FLAG, JSON.stringify(READY))
  const r = await devam($)
  expect(r.text).toMatch(/not yazılıyor/)
  await w.clock.advance(10_000)
  expect(w.calls).toEqual([`prompt ${ASK}`])
})
