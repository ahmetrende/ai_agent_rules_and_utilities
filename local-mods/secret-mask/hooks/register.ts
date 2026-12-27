import type { Register } from 'claude-code'

// Hides values that look like secrets in the output of a Bash command, before Claude reads it and
// before the transcript stores it. secret-guard checks the command; this mod checks its output.
// Design and measurements: docs/superpowers/specs/2026-12-27-cikti-gizleme-ve-haftalik-tahmin-design.md
//
// The rules are narrow on purpose: they know a value by its own form, not by a name in front of
// it. A wide rule set (name=value) changed 5 % of all outputs, this one 0.02 %.
//
// Only the result Claude reads changes. TOKEN=$(command) in the shell still gets the value.
// An error in here lets the output pass: the mod is an extra layer and must not stop Bash.

type Rule = { name: string; find: RegExp; hide: (m: RegExpMatchArray) => string | null }

// A variable, a pattern, a format or a word that stands for a value.
const PLACEHOLDER = /[$<>{}*[\]()\\|^]|%(?![0-9a-f]{2})/i
const PLACEHOLDER_WORD = /^(?:pass(?:word)?|pwd|secret|token|xxx+|changeme|your[\w-]*|sifre|parola|\.\.\.)$/i
const LOCAL_HOST = /^(?:localhost|127\.[\d.]+|0\.0\.0\.0|\[::1\])(?![\w.-])/i

const isRandom = (v: string) => /\d/.test(v) && /[A-Za-z]/.test(v) && new Set(v).size > 8
const isValue = (v: string) => !PLACEHOLDER.test(v) && !PLACEHOLDER_WORD.test(v)
const hidden = (name: string) => `[hidden: ${name}]`
// The amount of key data: base64 lines, without words and headers around them.
const keyData = (text: string) =>
  (text.match(/[A-Za-z0-9+/=]{40,}/g) ?? []).reduce((n, run) => n + run.length, 0)

// A rule for a token with a known prefix: the whole match is the value.
const token = (name: string, find: RegExp, isToken = isRandom): Rule => ({
  name,
  find,
  hide: m => (isToken(m[0]) ? hidden(name) : null),
})

const DASHES = '-----'
const KEY_HEAD = `${DASHES}BEGIN [A-Z ]{0,30}PRIVATE KEY${DASHES}`
const KEY_END = `${DASHES}END [A-Z ]{0,30}PRIVATE KEY${DASHES}`

// The order matters: a token inside a URL or after "Bearer" gets the name of its own form.
export const RULES: readonly Rule[] = [
  {
    // Up to the end mark; when it is missing or far away, as far as lines of key data follow.
    // An ed25519 key has 64 characters of data.
    name: 'private-key',
    find: new RegExp(
      `${KEY_HEAD}(?:[\\s\\S]{0,12000}?${KEY_END}` +
        `|[\\s\\S]{0,120}?[A-Za-z0-9+/=]{40,}(?:[\\s\\S]{0,40}?[A-Za-z0-9+/=]{40,})*)`,
      'g',
    ),
    hide: m => (keyData(m[0]) >= 60 ? hidden('private-key') : null),
  },
  token('github', /\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{40,})/g),
  token('gitlab', /\bglpat-[\w-]{20,}/g),
  token('slack', /\bxox[abeprs]-[A-Za-z0-9-]{20,}/g),
  token('google', /\bAIza[\w-]{35}(?![\w-])/g),
  token('sk', /\bsk-[\w-]{20,}/g, v => isRandom(v) && /[A-Z]/.test(v)),
  // No start inside a word: a long run of "-eyJ" would be read again from every one of them.
  token('jwt', /(?<![\w-])eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{16,}/g, () => true),
  {
    name: 'aws-secret',
    find: /(secret[_-]?access[_-]?key\\?["']?\s{0,3}[:=>]\s{0,3}\\?["']?)([A-Za-z0-9/+]{40})(?![A-Za-z0-9/+=])/gi,
    hide: m => (isRandom(m[2]!) ? m[1] + hidden('aws-secret') : null),
  },
  {
    name: 'bearer',
    find: /(\bbearer\s{1,3})([A-Za-z0-9._~+/=-]{20,})/gi,
    hide: m => (isRandom(m[2]!) ? m[1] + hidden('bearer') : null),
  },
  {
    // The password of a local service and one that repeats the user name are test values.
    name: 'url-password',
    find: /:\/\/([^\s:/@]{0,100}):([^\s@/]{1,200})@(\[[0-9a-f:.]{0,45}\]|[^\s/:'"]*)/gi,
    hide: m => {
      const [, user, password, host] = m as unknown as [string, string, string, string]
      if (password === user || LOCAL_HOST.test(host) || !isValue(password)) return null
      return `://${user}:${hidden('url-password')}@${host}`
    },
  },
]

// The text with every known value replaced, and the rule name of each value.
export const mask = (text: string): { text: string; names: string[] } => {
  const names: string[] = []
  let out = text
  for (const rule of RULES) {
    out = out.replace(rule.find, (...args) => {
      // The groups come before the place of the match, which is a number.
      const m = args.slice(0, args.findIndex(a => typeof a === 'number')) as RegExpMatchArray
      const seen = rule.hide(m)
      if (seen === null) return m[0]!
      names.push(rule.name)
      return seen
    })
  }
  return { text: out, names }
}

const unique = (names: readonly string[]) => [...new Set(names)].join(', ')

// What Claude reads after an output with hidden values.
export const note = (names: readonly string[]): string =>
  [
    `secret-mask hid ${names.length} value${names.length === 1 ? '' : 's'} in this output (${unique(names)}). The file or service still has the real value.`,
    'Do not write the text "[hidden: ...]" into a file and do not use it in an Edit.',
    'To use the value, pass it between commands in the shell. To see it, ask the user to run the command in a terminal.',
  ].join('\n')

export const register: Register = on => {
  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const ran = await next(e)
    if (ran.deny !== undefined) return ran
    const report = (names: readonly string[]) =>
      $.ui.log(`secret-mask: hid ${names.length} (${unique(names)})`, { to: 'debug' })
    try {
      if (ran.isError) {
        const { text, names } = mask(ran.text ?? '')
        if (names.length === 0) return ran
        report(names)
        // The one answer that keeps the call an error: { isError } is refused, { result } makes it
        // a success. It takes no context, so the note goes to the end of the text.
        return { deny: `${text}\n\n${note(names)}` }
      }
      const result = ran.result
      if (result.isImage) return ran
      const out = mask(result.stdout)
      const err = mask(result.stderr)
      const names = [...out.names, ...err.names]
      if (names.length === 0) return ran
      report(names)
      return {
        result: { ...result, stdout: out.text, stderr: err.text },
        context: [...(ran.context ?? []), note(names)],
      }
    } catch (error) {
      // The name alone: the message of an error can quote the output.
      const kind = error instanceof Error ? error.name : 'Error'
      $.ui.log(`secret-mask: output not checked: ${kind}`, { to: 'debug' })
      return ran
    }
  })
}
