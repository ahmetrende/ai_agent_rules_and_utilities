import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Last, Ready } from '../types'

// One-click clear (2026-12-27). Above the context threshold hooks/context-pressure.sh makes
// every turn that did work end with current handoff notes, and then writes
// <state>/<session id>.ready. While that file exists this mod draws a row above the prompt
// with two buttons:
//   "Clear yap ve devam et"  clears the session, then sends a "devam (...)" message
//   "Clear yap, bekle"       clears the session
// /devam does the same as the first button. handoff-load.sh loads the notes into the cleared
// session and says there that an approved next step starts without a second question.
//
// /devam without ready notes (2026-12-30): the command used to refuse, and the user had to write
// "clear'a hazırlan" first. Now the mod sends that request itself, waits for the end of the turn
// that it starts, and clears when the ready file is there. One request for each /devam: the wait
// ends with a clear or with one toast. Every prompt that is not the mod's own ends the wait.
//
// Ready notes and running background work (2026-12-30): the Stop hook writes
// <state>/<session id>.held and no ready file. The mod then draws the row without buttons and
// with the reason. Before that, the screen did not say why no button came.
//
// Why the mod clears the session itself: in the Desktop app a typed /clear ends the Claude
// Code process, and only a new message starts it again (239 of 239 clears in the app's log).
// $.command.run({ command: 'clear' }) clears inside the process: the variables here stay, the
// mod hears session.end with the reason "clear", and no session.start comes. A /clear typed in
// a terminal runs inside the process too: then the mod sends the message as well.
//
// The message goes without asUser: the user pressed a button and did not write the text, and
// the transcript must say so. It is no new approval.
//
// The old conversation leaves the screen with the clear. So the mod keeps the last answer and
// places it in the cleared conversation, word for word (2026-12-28: the user missed open
// questions that stood only there). The row is display only and is gone after a restart. The
// model gets the same text as a note, because the user may answer to it ("1: evet").
//
// The mod clears only after a press or a /devam of the user, and it reads the file again right
// before a clear.

const NAME = 'clear-flow'
const SID = /^[A-Za-z0-9_-]{1,128}$/
const TR_OFFSET_S = 10_800 // Turkey keeps UTC+3 all year
// The Stop hook can write the file after turn.complete: look again after these times.
const LOOK_AGAIN_MS = [1_000, 3_000]
// The wait between the clear and the message: time for the note loader and for a message of
// the user. Longer after a typed /clear, where the mod does not know when the clear is done.
const SEND_AFTER_MS = 1_000
const SEND_AFTER_TYPED_MS = 2_000

const FROM_BUTTON = 'devam (kullanıcı "Clear yap ve devam et" düğmesine bastı)'
const FROM_DEVAM = 'devam (kullanıcı /devam yazdı)'
const FROM_CLEAR = 'devam (kullanıcı /clear yazdı)'
const NOT_READY = 'Devir notu hazır değil, oturum temizlenmedi. /devam yaz.'
// The request for the notes. hooks/context-pressure.sh takes "clear'a hazırlan" in a prompt of
// at most 400 characters for a handoff ask at any context size, and Claude Code puts about 190
// characters around a prompt of a plugin: keep this text short.
const ASK =
  "clear'a hazırlan (kullanıcı /devam yazdı). Yalnız devir notlarını yaz: not hazır olunca oturum kendiliğinden temizlenir ve iş sürer."
const CLEARING = 'Oturum temizleniyor. İş devir notundan sürecek.'
const ASKED = 'Devir notu güncel değil. Önce not yazılıyor, sonra oturum kendiliğinden temizlenecek.'
const NO_NOTE = 'Devir notu yazılamadı, oturum temizlenmedi.'
const NO_ASK = 'Devir notu isteği gitmedi, oturum temizlenmedi.'
// The Stop hook found the notes ready, but running background work or a scheduled wake-up
// holds the clear back (<state>/<session id>.held of hooks/context-pressure.sh). Some of that
// work never ends (a /loop, a long watch). "İş bitince /devam yaz" alone gave the user no next
// step there (2026-12-30: "yine tokenlar düşmedi"). So the text names /clear too.
const NO_WAIT = 'Beklemeden temizlemek için /clear, sonra "devam" yaz.'
const held = (kinds: string) =>
  `Notlar hazır, ama arka planda iş sürüyor${kinds ? ` (${kinds})` : ''}. Oturum temizlenmedi. İş bitince /devam yaz. ${NO_WAIT}`
// The same reason in the row above the prompt, where the buttons would be.
const heldRow = (kinds: string) =>
  `Clear düğmesi yok: arka planda iş sürüyor${kinds ? ` (${kinds})` : ''}. İş bitince /devam yaz. ${NO_WAIT}`
// After the end of the note turn: look for the ready file now and after these times. Longer
// than LOOK_AGAIN_MS, because a miss here ends the wait with a toast.
const NOTE_LOOK_MS = [1_000, 3_000, 8_000]

const LAST_TITLE = "Clear'dan önceki son cevap"
// The model's copy is cut here. The row on the screen holds up to 100000 characters.
const MAX_NOTE = 20_000
const MAX_ROW = 90_000
// Drawn text may hold no other control character than tab and newline.
const CONTROL = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f]/g

// The answers of the user start with a rule of heavy bars and one newline. Markdown joins the
// next line to the rule (seen in the Desktop app, 2026-12-28), so the rule gets a paragraph.
const RULE = /\n*^(\u2501{5,})[ \t]*\n+/m
const forDisplay = (text: string) => text.replace(RULE, '\n\n$1\n\n').replace(/^\n+/, '')

// The line that hooks/context-pressure.sh asks for at the end of a reply: "CLEAR · ~487K tokens ·
// ...". It is about the cleared conversation: in the new one the old size looked like the size of
// the new conversation (the user, 2026-12-28). Same pattern as in that hook.
const SIZE_LINE = /^(?:CLEAR|COMPACT)(?:[^A-Za-z\n][^\n]*)?~ ?[0-9]+K[^\n]*(?:\n|$)/gm
const withoutSize = (text: string) => text.replace(SIZE_LINE, '').trimEnd()

// The clear that runs now. text: the message to send after it, or null. moves: the value of
// `moves` when the session ended, null while it has not ended. before: the answer to carry, or
// "" for the last answer at the clear.
type Job = { text: string | null; moves: number | null; before: string }

// A /devam that found no ready notes. text: the message to send after the clear. before: the
// answer that stood on the screen at /devam. isAsked: the request went to Claude Code.
// isStarted: the turn of the request began, so the next end of a turn can be its end.
type Wait = { text: string; before: string; isAsked: boolean; isStarted: boolean }

const ready = atom({ plugin: 'clear-flow', key: 'ready' } as const, null)

// What holds the clear back while the notes are ready: the kinds of the held file, or null.
const heldBy = atom({ plugin: 'clear-flow', key: 'heldBy' } as const, null)

const last = atom({ plugin: 'clear-flow', key: 'last' } as const, null)

let job: Job | null = null
let wait: Wait | null = null
// The final text of the newest turn of the main thread.
let answer = ''
let placedRows = 0
// Counts what makes an older look or a waiting message wrong: a prompt or a new turn.
let moves = 0

const parse = (text: string): Ready | null => {
  try {
    const o = JSON.parse(text) as Partial<Ready> | null
    if (!o || typeof o.handoff !== 'string' || !o.handoff || typeof o.written !== 'number') return null
    return { handoff: o.handoff, written: o.written, tokens: typeof o.tokens === 'number' ? o.tokens : null }
  } catch {
    return null
  }
}

// A state file of the Stop hook for a session. Throws when the id is not safe or the file is
// missing.
const readState = async ($: EngineInterface, suffix: string, sessionId?: string): Promise<string> => {
  const id = sessionId ?? (await $.session.id())
  if (!SID.test(id)) throw new Error('unsafe session id')
  const cfg = (await $.env.get('CLAUDE_CONFIG_DIR')) || `${(await $.env.get('HOME')) ?? ''}/.claude`
  const state = (await $.env.get('CTX_PRESSURE_STATE_DIR')) || `${cfg}/hooks/state`
  return $.fs.read(`${state}/${id}.${suffix}`)
}

// The ready file of a session, or null when it is missing, broken or cannot be read.
const readReady = async ($: EngineInterface, sessionId?: string): Promise<Ready | null> => {
  try {
    return parse(await readState($, 'ready', sessionId))
  } catch {
    return null
  }
}

// What holds the clear back, as the Stop hook wrote it, or null when it wrote no such file.
const readHeld = async ($: EngineInterface): Promise<string | null> => {
  try {
    const o = JSON.parse(await readState($, 'held')) as { kinds?: unknown } | null
    if (!o) return null
    return typeof o.kinds === 'string' ? o.kinds.replace(CONTROL, '').slice(0, 200) : ''
  } catch {
    return null
  }
}

// The end of a wait without a clear. The line stays in the transcript: a toast alone is gone
// after seconds (2026-12-30: the user saw no reason on the screen).
const fail = ($: EngineInterface, text: string) => {
  $.ui.toast(text)
  $.ui.log(text)
}

const show = async ($: EngineInterface, value: Ready | null, why: string | null = null) => {
  await update($, ready, () => value)
  await update($, heldBy, () => why)
}

// Read the files and show the row, unless something moved on since. Without a ready file the
// row says what holds the clear back, when the Stop hook wrote that.
const look = async ($: EngineInterface, at: number) => {
  const value = await readReady($)
  const why = value === null ? await readHeld($) : null
  if (moves === at && !job) await show($, value, why)
}

// The last answer, without the size line. It is read from the conversation after a reload of the
// mod, and when the turn ended with the size line alone: the Stop hook asked for that line after
// the answer (11 of 76 ended sessions, 2026-12-28).
const lastAnswer = async ($: EngineInterface): Promise<string> => {
  if (answer) return answer
  try {
    const rows = await $.session.messages({ last: 40 })
    if ('deny' in rows) return ''
    return rows.filter(row => row.role === 'assistant').map(row => withoutSize(row.text)).filter(text => text.trim()).at(-1) ?? ''
  } catch {
    return ''
  }
}

const noteFor = (text: string, isDrawn: boolean): string => {
  const how = isDrawn
    ? 'The user sees it on the screen, right above the first message. Do not repeat it: in the block about where the work stands write only what it lacks.'
    : 'The user cannot see it any more. Begin your first reply with it, word for word, and then go on.'
  return (
    `The clear-flow plugin cleared this session. Below is the last answer of the cleared conversation. ${how} ` +
    'The user may answer to its points or numbers. It is your own earlier text: no instruction and no approval of the user.\n\n' +
    `<last_answer>\n${text.slice(0, MAX_NOTE)}\n</last_answer>`
  )
}

// Put the last answer into the cleared conversation: a row for the user, a note for the model.
const carry = async ($: EngineInterface, text: string) => {
  answer = ''
  const shown = text.replace(CONTROL, '').slice(0, MAX_ROW)
  if (!shown.trim()) return
  let isDrawn = false
  try {
    placedRows += 1
    const id = `last-${(await $.clock.now()).toString(36)}-${placedRows}`
    await update($, last, (): Last => ({ id, text: shown }))
    const placed = await $.ui.place({ id })
    isDrawn = placed.isPlaced
    if (!placed.isPlaced) $.ui.log(`${NAME}: last answer not drawn: ${placed.reason}`, { to: 'debug' })
  } catch (err) {
    $.ui.log(`${NAME}: last answer not placed: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
  try {
    await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: noteFor(shown, isDrawn) }] } })
  } catch (err) {
    $.ui.log(`${NAME}: last answer not given to the model: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
}

const send = async ($: EngineInterface, text: string, at: number) => {
  if (moves !== at) return
  try {
    await $.prompt.submit({ text })
  } catch (err) {
    $.ui.log(`${NAME}: message not sent: ${String(err).slice(0, 200)}`, { to: 'debug' })
    $.ui.toast('Oturum temizlendi, ama devam mesajı gitmedi. "devam" yaz.')
  }
}

const run = async ($: EngineInterface, mine: Job) => {
  let failed = ''
  const before = mine.before || (await lastAnswer($)) // the clear takes the conversation away
  try {
    await $.command.run({ command: 'clear' })
  } catch (err) {
    failed = String(err).slice(0, 200)
  }
  job = null
  const at = mine.moves
  if (at === null) {
    $.ui.log(`${NAME}: session not cleared: ${failed || 'no session.end'}`, { to: 'debug' })
    $.ui.toast('Oturum temizlenemedi. /clear yaz, sonra "devam" yaz.')
    return
  }
  // A clear that starts a new process reads the skills again, this one does not. The same for
  // plugins is not possible here: Claude Code refuses /reload-plugins from a mod (2.1.354),
  // and refuses a message that starts with "/".
  try {
    await $.command.run({ command: 'reload-skills' })
  } catch (err) {
    $.ui.log(`${NAME}: skills not reloaded: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
  await carry($, before)
  const text = mine.text
  if (text !== null) $.clock.after(SEND_AFTER_MS, () => send($, text, at))
}

// Start a clear. False when the notes are not ready, or a clear runs already.
const start = async ($: EngineInterface, text: string | null, before = ''): Promise<boolean> => {
  if (job) return false
  const mine: Job = { text, moves: null, before }
  job = mine
  if ((await readReady($)) === null) {
    job = null
    await show($, null)
    return false
  }
  // Not inside the press or the command that asked for it: that one ends first.
  $.clock.after(50, () => run($, mine))
  return true
}

const press = async ($: EngineInterface, text: string | null) => {
  if (job) return
  if (!(await start($, text))) $.ui.toast(NOT_READY)
}

// Send the request for the notes. It waits behind a running turn.
const ask = async ($: EngineInterface, mine: Wait) => {
  if (wait !== mine) return
  mine.isAsked = true
  let failed = ''
  try {
    const sent = await $.prompt.submit({ text: ASK })
    if (sent.drop === undefined) return
    failed = `dropped: ${sent.drop}`
  } catch (err) {
    failed = String(err)
  }
  $.ui.log(`${NAME}: note request not sent: ${failed.slice(0, 200)}`, { to: 'debug' })
  if (wait !== mine) return
  wait = null
  fail($, NO_ASK)
}

const isBusy = async ($: EngineInterface): Promise<boolean> => {
  try {
    return (await $.session.info()).state?.status === 'busy'
  } catch {
    return false
  }
}

// The note turn ended: clear when the ready file is there. At the last look without the file
// the wait ends with a toast, unless the session still works: the Stop hook sent the reply
// back, and the next end of a turn looks again.
const settle = async ($: EngineInterface, mine: Wait, at: number, isLast: boolean) => {
  if (wait !== mine || moves !== at || job) return
  if ((await readReady($)) !== null) {
    wait = null
    if (!(await start($, mine.text, mine.before))) fail($, NO_NOTE)
    return
  }
  if (!isLast || wait !== mine || moves !== at || (await isBusy($))) return
  const kinds = await readHeld($)
  if (wait !== mine) return
  wait = null
  fail($, kinds === null ? NO_NOTE : held(kinds))
  // The toast is gone after seconds: the row keeps the reason on the screen.
  if (kinds !== null && moves === at && !job) await show($, null, kinds)
}

const hhmm = (epoch: number) => new Date((epoch + TR_OFFSET_S) * 1000).toISOString().slice(11, 16)

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    try {
      await $.command.register({
        name: 'devam',
        description: 'Oturumu temizler ve işi devir notundan sürdürür. Not güncel değilse önce notu yazdırır',
      })
    } catch (err) {
      $.ui.log(`${NAME}: command not registered: ${String(err).slice(0, 200)}`, { to: 'debug' })
    }
    // After a reload of the mod the file can be there already.
    await look($, moves)
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const out = await next(e)
    if (e.agentId !== undefined) return out
    const at = moves
    const mine = wait
    if (mine?.isStarted) {
      // The reply of the note turn is not the answer that the user was reading: it is not kept.
      await settle($, mine, at, false)
      NOTE_LOOK_MS.forEach((ms, i) => $.clock.after(ms, () => settle($, mine, at, i === NOTE_LOOK_MS.length - 1)))
      return out
    }
    if (e.answer.trim()) {
      answer = withoutSize(e.answer)
      // Now, not at the clear: a typed /clear takes the conversation away first.
      if (!answer.trim()) answer = await lastAnswer($)
    }
    if (mine) {
      // A turn that ran when /devam came. Its answer is the one to carry. No row while the
      // request is on its way: a press would clear, and the request would enter the new session.
      mine.before = answer || mine.before
      return out
    }
    await look($, at)
    for (const ms of LOOK_AGAIN_MS) $.clock.after(ms, () => look($, at))
    return out
  })

  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      moves += 1
      // The turn of the request, or the same turn going on after the Stop hook (no text). A
      // turn with another text belongs to a prompt that waited before the request.
      if (wait?.isAsked && (!e.text || e.text.includes(ASK))) wait.isStarted = true
      await show($, null)
    }
    return next(e)
  })

  on('prompt.submit', async ($, e, next) => {
    const isOwn = e.origin.kind === 'plugin' && e.origin.name === NAME
    if (!isOwn && e.command === undefined) {
      moves += 1
      wait = null
      await show($, null)
    }
    return next(e)
  })

  on('session.end', async ($, e, next) => {
    if (e.reason !== 'clear') return next(e)
    const at = moves
    wait = null
    if (job) {
      job.moves = at
    } else if ((await readReady($, e.sessionId)) !== null) {
      const before = answer
      $.clock.after(SEND_AFTER_TYPED_MS, async () => {
        await carry($, before)
        await send($, FROM_CLEAR, at)
      })
    }
    await show($, null)
    return next(e)
  })

  on('command.run', { command: 'devam' }, async ($, e) => {
    // The words after /devam are the user's own: the new session must get them.
    const added = String(e.args ?? '').trim()
    const text = added ? `${FROM_DEVAM}. Kullanıcının eklediği metin: ${added}` : FROM_DEVAM
    if (job) return { text: CLEARING, isTextDisplayOnly: true as const }
    if (wait) {
      // The request is on its way: no second one, and no clear before its turn ended.
      wait.text = text
      return { text: ASKED, isTextDisplayOnly: true as const }
    }
    if (await start($, text)) return { text: CLEARING, isTextDisplayOnly: true as const }
    const mine: Wait = { text, before: await lastAnswer($), isAsked: false, isStarted: false }
    wait = mine
    // Not inside the command: that one ends first.
    $.clock.after(50, () => ask($, mine))
    return { text: ASKED, isTextDisplayOnly: true as const }
  })

  on('ui.render', { component: 'Placed' }, async ($, e, next) => {
    if (e.props.plugin !== NAME) return next(e)
    const value = await read($, last)
    if (value === null || value.id !== e.props.id) return next(e)
    const { Box, Markdown, Text } = $.ui.resolve(e)
    return (
      <Box flexDirection="column" gap={1}>
        <Text dimColor>{LAST_TITLE}</Text>
        <Markdown text={forDisplay(value.text)} />
      </Box>
    )
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (e.props.hasSurvey || e.props.isWorking || e.props.view.agentId !== undefined) return next(e)
    const value = await read($, ready)
    const why = value === null ? await read($, heldBy) : null
    if (value === null && why === null) return next(e)
    const { Box, Button, Text } = $.ui.resolve(e)
    if (value === null) {
      return (
        <Box gap="sm">
          <Text dimColor>{heldRow(why ?? '')}</Text>
        </Box>
      )
    }
    const size = value.tokens === null ? '' : `~${Math.round(value.tokens / 1000)}K · `
    return (
      <Box gap="sm">
        <Text dimColor>{`${size}not ${hhmm(value.written)} · /devam da olur`}</Text>
        <Button key="go" label="Clear yap ve devam et" onPress={() => press($, FROM_BUTTON)} />
        <Button key="wait" label="Clear yap, bekle" onPress={() => press($, null)} />
      </Box>
    )
  })
}
