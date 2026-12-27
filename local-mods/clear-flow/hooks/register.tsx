import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Ready } from '../types'

// One-click clear (2026-12-27). Above the context threshold hooks/context-pressure.sh makes
// every turn that did work end with current handoff notes, and then writes
// <state>/<session id>.ready. While that file exists this mod draws a row above the prompt
// with two buttons:
//   "Clear yap ve devam et"  clears the session, then sends a "devam (...)" message
//   "Clear yap, bekle"       clears the session
// /devam does the same as the first button. handoff-load.sh loads the notes into the cleared
// session and says there that an approved next step starts without a second question.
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
// The mod never clears on its own, and it reads the file again right before a clear.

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
const NOT_READY = 'Devir notu hazır değil, oturum temizlenmedi. Önce "clear\'a hazırlan" yaz.'

// The clear that runs now. text: the message to send after it, or null. moves: the value of
// `moves` when the session ended, null while it has not ended.
type Job = { text: string | null; moves: number | null }

const ready = atom({ plugin: 'clear-flow', key: 'ready' } as const, null)

let job: Job | null = null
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

// The ready file of a session, or null when it is missing, broken or cannot be read.
const readReady = async ($: EngineInterface, sessionId?: string): Promise<Ready | null> => {
  try {
    const id = sessionId ?? (await $.session.id())
    if (!SID.test(id)) return null
    const cfg = (await $.env.get('CLAUDE_CONFIG_DIR')) || `${(await $.env.get('HOME')) ?? ''}/.claude`
    const state = (await $.env.get('CTX_PRESSURE_STATE_DIR')) || `${cfg}/hooks/state`
    return parse(await $.fs.read(`${state}/${id}.ready`))
  } catch {
    return null
  }
}

const show = ($: EngineInterface, value: Ready | null) => update($, ready, () => value)

// Read the file and show the row, unless something moved on since.
const look = async ($: EngineInterface, at: number) => {
  const value = await readReady($)
  if (moves === at && !job) await show($, value)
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
  const text = mine.text
  if (text !== null) $.clock.after(SEND_AFTER_MS, () => send($, text, at))
}

// Start a clear. False when the notes are not ready, or a clear runs already.
const start = async ($: EngineInterface, text: string | null): Promise<boolean> => {
  if (job) return false
  const mine: Job = { text, moves: null }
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

const hhmm = (epoch: number) => new Date((epoch + TR_OFFSET_S) * 1000).toISOString().slice(11, 16)

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    try {
      await $.command.register({
        name: 'devam',
        description: 'Oturumu temizler ve işi devir notundan sürdürür (not hazırsa)',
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
    await look($, at)
    for (const ms of LOOK_AGAIN_MS) $.clock.after(ms, () => look($, at))
    return out
  })

  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      moves += 1
      await show($, null)
    }
    return next(e)
  })

  on('prompt.submit', async ($, e, next) => {
    const isOwn = e.origin.kind === 'plugin' && e.origin.name === NAME
    if (!isOwn && e.command === undefined) {
      moves += 1
      await show($, null)
    }
    return next(e)
  })

  on('session.end', async ($, e, next) => {
    if (e.reason !== 'clear') return next(e)
    const at = moves
    if (job) {
      job.moves = at
    } else if ((await readReady($, e.sessionId)) !== null) {
      $.clock.after(SEND_AFTER_TYPED_MS, () => send($, FROM_CLEAR, at))
    }
    await show($, null)
    return next(e)
  })

  on('command.run', { command: 'devam' }, async ($, e) => {
    // The words after /devam are the user's own: the new session must get them.
    const added = String(e.args ?? '').trim()
    const text = added ? `${FROM_DEVAM}. Kullanıcının eklediği metin: ${added}` : FROM_DEVAM
    return {
      text: (await start($, text)) ? 'Oturum temizleniyor. İş devir notundan sürecek.' : NOT_READY,
      isTextDisplayOnly: true as const,
    }
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const value = await read($, ready)
    if (value === null || e.props.hasSurvey || e.props.isWorking || e.props.view.agentId !== undefined) return next(e)
    const { Box, Button, Text } = $.ui.resolve(e)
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
