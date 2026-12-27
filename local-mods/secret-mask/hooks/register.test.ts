import { expect, test } from 'claude-code/testing'
import type { On } from 'claude-code'
import { mask, note } from './register'

// Every value here is made up. Each is joined from parts, so that no file of this repo holds a
// text that a secret scanner reports.
const join = (...parts: string[]) => parts.join('')
const CHARS = 'aB3dE5fG7hJ9kL2mN4pQ6rS8tU1vW0xYzAbCdEfGhIjKlMnOpQrStUvWxYz0123456789'
const some = (n: number, from = 0) => CHARS.repeat(Math.ceil((n + from) / CHARS.length)).slice(from, from + n)
const DASHES = '-----'
const pem = (kind: string, lines: readonly string[], nl = '\n') =>
  [`${DASHES}BEGIN ${kind}PRIVATE KEY${DASHES}`, ...lines, `${DASHES}END ${kind}PRIVATE KEY${DASHES}`].join(nl)
const KEY_LINES = Array.from({ length: 25 }, (_, i) => some(64, i))

const GITHUB = join('gh', 'p_', some(36))
const JWT = join('ey', 'J', some(20), '.', 'ey', 'J', some(40), '.', some(43))
const url = (user: string, pw: string, host: string) => join('postgres:/', '/', user, ':', pw, '@', host)

// name, output, the output Claude reads
const HIDDEN: [name: string, output: string, seen: string][] = [
  ['private-key', `a\n${pem('RSA ', KEY_LINES)}\nb`, 'a\n[hidden: private-key]\nb'],
  ['private-key', `a ${pem('OPENSSH ', KEY_LINES)} b`, 'a [hidden: private-key] b'],
  // An ed25519 key has one line of 64 characters.
  ['private-key', pem('', [some(64)]), '[hidden: private-key]'],
  ['private-key', `{"key":"${pem('', KEY_LINES, '\\n')}\\n","id":7}`, '{"key":"[hidden: private-key]\\n","id":7}'],
  // The end was cut off.
  ['private-key', pem('EC ', KEY_LINES).split('\n').slice(0, 5).join('\n'), '[hidden: private-key]'],
  // Indented, and with the headers of an encrypted key.
  ['private-key', pem('RSA ', ['Proc-Type: 4,ENCRYPTED', `DEK-Info: AES-256-CBC,${some(32)}`, '', ...KEY_LINES], '\n    '), '[hidden: private-key]'],
  ['url-password', url('app', some(12), 'db.example.com:5432/x'), url('app', '[hidden: url-password]', 'db.example.com:5432/x')],
  ['url-password', url('', some(12), 'cache.example.com'), url('', '[hidden: url-password]', 'cache.example.com')],
  ['url-password', url('app', 'p%40ss%21word', '10.0.0.5/x'), url('app', '[hidden: url-password]', '10.0.0.5/x')],
  // Names that only begin like a local address.
  ['url-password', url('app', some(12), 'localhost.example.com'), url('app', '[hidden: url-password]', 'localhost.example.com')],
  ['bearer', `Authorization: Bearer ${some(32)}\nAccept: x`, 'Authorization: Bearer [hidden: bearer]\nAccept: x'],
  ['aws-secret', `aws_secret_access_key = ${some(40)}\nregion = x`, 'aws_secret_access_key = [hidden: aws-secret]\nregion = x'],
  ['aws-secret', `"SecretAccessKey": "${some(40)}",`, '"SecretAccessKey": "[hidden: aws-secret]",'],
  ['aws-secret', `{\\"SecretAccessKey\\":\\"${some(40)}\\"}`, '{\\"SecretAccessKey\\":\\"[hidden: aws-secret]\\"}'],
  ['aws-secret', `export AWS_SECRET_ACCESS_KEY='${some(40)}'`, "export AWS_SECRET_ACCESS_KEY='[hidden: aws-secret]'"],
  ['github', `token ${GITHUB} ok`, 'token [hidden: github] ok'],
  ['github', join('github', '_pat_', some(60)), '[hidden: github]'],
  ['gitlab', join('gl', 'pat-', some(20)), '[hidden: gitlab]'],
  ['slack', join('xo', 'xb-', some(40)), '[hidden: slack]'],
  ['google', `k=${join('AI', 'za', some(35))};`, 'k=[hidden: google];'],
  ['sk', join('s', 'k-', 'ant-', some(40)), '[hidden: sk]'],
  ['jwt', `x ${JWT} y`, 'x [hidden: jwt] y'],
]
HIDDEN.forEach(([name, output, seen], i) => {
  test(`hidden ${i + 1}: ${name}`, () => {
    expect(mask(output)).toEqual({ text: seen, names: [name] })
  })
})

const KEPT: [why: string, output: string][] = [
  ['plain output', 'total 8\n-rw-r--r-- 1 u u 5 x\n'],
  ['name=value', `DB_PASSWORD=${some(12)}\ntoken: ${some(24)}\n--password ${some(12)}`],
  ['the id of an AWS access key', join('AK', 'IA', 'Q3EGABCD', 'EFGHIJKL')],
  ['the password of a local URL', url('app', some(12), 'localhost:5432/x')],
  ['the password of a loopback URL', url('app', some(12), '127.0.0.1/x')],
  ['the password of any-address', url('app', some(12), '0.0.0.0')],
  ['the password of an IPv6 loopback URL', url('app', some(12), '[::1]:5432/x')],
  ['a password equal to the user', url('postgres', 'postgres', 'db.example.com')],
  ['a variable', url('app', '$DB_PASS', 'db.example.com') + ' ' + url('app', '${PW}', 'db.example.com')],
  ['a place for a value', url('app', '<password>', 'h.example.com') + ' ' + url('user', 'changeme', 'h.example.com')],
  ['a format', url('%s', '%s', '%s') + ' ' + url('app', '***', 'h.example.com')],
  ['words after Bearer', 'Bearer authentication-is-required-here, Bearer <token>, Bearer $TOKEN'],
  ['a git hash after a name', `secret_access_key ${some(40)}`],
  ['sk- in a word', 'the task-list-of-the-long-running-session and sk-this-is-only-a-long-name'],
  ['a pattern', join('gh', 'p_[A-Za-z0-9]{36}') + ' ' + join('gh', 'p_', 'x'.repeat(36))],
  ['a header without a key', `grep "${DASHES}BEGIN RSA PRIVATE KEY${DASHES}" file\n${pem('', ['...'])}`],
  ['a public certificate', pem('', KEY_LINES).replaceAll('PRIVATE KEY', 'CERTIFICATE')],
  ['text that is hidden already', 'a [hidden: github] ' + url('app', '[hidden: url-password]', 'db.example.com')],
]
for (const [why, output] of KEPT) {
  test(`kept: ${why}`, () => {
    expect(mask(output)).toEqual({ text: output, names: [] })
  })
}

test('two values in one output are both hidden and both named', () => {
  const got = mask(`${GITHUB}\n${url('app', some(12), 'db.example.com')}\n${GITHUB}`)
  expect(got.text).toBe(`[hidden: github]\n${url('app', '[hidden: url-password]', 'db.example.com')}\n[hidden: github]`)
  expect(got.names).toEqual(['github', 'github', 'url-password'])
})

test('a token inside another form is named by its own form', () => {
  expect(mask(`Bearer ${JWT}`)).toEqual({ text: 'Bearer [hidden: jwt]', names: ['jwt'] })
  expect(mask(join('https:/', '/x:', GITHUB, '@github.com/a/b'))).toEqual({
    text: 'https://x:[hidden: github]@github.com/a/b',
    names: ['github'],
  })
})

test('a header without a key does not keep the key after it visible', () => {
  const got = mask(`$ grep "${DASHES}BEGIN PRIVATE KEY${DASHES}" *\n${pem('', KEY_LINES)}\nend`)
  expect(got.text).not.toContain(some(40))
  expect(got.text).toMatch(/\nend$/)
})

test('a key whose end is far away or missing is hidden, the text after it stays', () => {
  const cut = `${DASHES}BEGIN PRIVATE KEY${DASHES}\n${KEY_LINES.join('\n')}\n`
  const rest = 'one more line of the log\n'.repeat(1000)
  const got = mask(cut + rest)
  expect(got.names).toEqual(['private-key'])
  expect(got.text).toBe(`[hidden: private-key]\n${rest}`)
})

test('the note names each rule once and counts the values', () => {
  expect(note(['github'])).toMatch(/^secret-mask hid 1 value in this output \(github\)\. /)
  expect(note(['github', 'github', 'jwt'])).toMatch(/^secret-mask hid 3 values in this output \(github, jwt\)\. /)
  expect(note(['github'])).toContain('Do not write the text "[hidden: ...]" into a file')
})

// Long outputs that make a slow pattern look back again and again.
const LONG: [what: string, text: string][] = [
  ['one word', 'a'.repeat(1_000_000)],
  ['base64', some(1_000_000)],
  ['scheme marks', join(':/', '/').repeat(300_000)],
  ['URLs without a host', (join(':/', '/') + 'a'.repeat(99) + ':' + 'b'.repeat(199) + ' ').repeat(3000)],
  ['key headers', `${DASHES}BEGIN PRIVATE KEY${DASHES}\n`.repeat(3000)],
  ['JWT heads', join('ey', 'J').repeat(200_000)],
  ['JWT heads with dashes', join('-ey', 'J').repeat(100_000)],
  ['bearer', 'bearer '.repeat(140_000)],
  ['sk-', 'sk-'.repeat(200_000)],
]
for (const [what, text] of LONG) {
  test(`a long output stays fast: ${what}`, () => {
    const began = Date.now()
    mask(text)
    expect(Date.now() - began).toBeLessThan(1000)
  })
}

// The hook. The world answers every tool call with `answer`.
const OK = { stdout: '', stderr: '', interrupted: false, isImage: false }
const world = (on: On, answer: unknown) => {
  const logs: { text: string; to: string }[] = []
  on('tool.call', () => answer as never)
  on('ui.log', (_, e) => (logs.push({ text: e.text, to: e.to }), { value: undefined }))
  return logs
}

test('Bash: stdout and stderr are hidden, the other fields and the notes stay', async ($, on) => {
  const logs = world(on, {
    result: { ...OK, stdout: `a ${GITHUB}`, stderr: `b ${JWT}`, returnCodeInterpretation: 'x' },
    context: ['a note'],
  })
  const got = await $.tool.call({ tool: 'Bash', command: 'x' })
  expect(got.result).toEqual({ ...OK, stdout: 'a [hidden: github]', stderr: 'b [hidden: jwt]', returnCodeInterpretation: 'x' })
  expect(got.context).toEqual(['a note', note(['github', 'jwt'])])
  expect(JSON.stringify(got)).not.toContain(some(30))
  expect(logs).toEqual([{ text: 'secret-mask: hid 2 (github, jwt)', to: 'debug' }])
})

test('Bash: a result with nothing to hide is passed on as it came', async ($, on) => {
  const answer = { result: { ...OK, stdout: 'ok' }, context: ['a note'] }
  const logs = world(on, answer)
  expect(await $.tool.call({ tool: 'Bash', command: 'x' })).toEqual(answer)
  expect(logs).toEqual([])
})

test('Bash: a failed command stays an error, with the value hidden and the note at its end', async ($, on) => {
  world(on, { result: `Error: ${GITHUB}`, text: `Exit code 1\n${GITHUB}`, isError: true })
  const got = await $.tool.call({ tool: 'Bash', command: 'x' })
  expect(got).toEqual({ deny: `Exit code 1\n[hidden: github]\n\n${note(['github'])}` })
})

test('Bash: a failed command with nothing to hide is passed on', async ($, on) => {
  const answer = { result: 'Error: x', text: 'Exit code 1\nx', isError: true }
  world(on, answer)
  expect(await $.tool.call({ tool: 'Bash', command: 'x' })).toEqual(answer)
})

test('Bash: a refused call is passed on', async ($, on) => {
  world(on, { deny: `no ${GITHUB}` })
  expect(await $.tool.call({ tool: 'Bash', command: 'x' })).toEqual({ deny: `no ${GITHUB}` })
})

test('Bash: an image is not touched', async ($, on) => {
  const answer = { result: { ...OK, stdout: `data:image/png;base64,${GITHUB}`, isImage: true } }
  world(on, answer)
  expect(await $.tool.call({ tool: 'Bash', command: 'x' })).toEqual(answer)
})

for (const tool of ['Read', 'Grep', 'mcp__srv__get', 'WebFetch']) {
  test(`${tool}: the result is not touched`, async ($, on) => {
    const answer = { result: { stdout: GITHUB, text: GITHUB } }
    world(on, answer)
    expect(await $.tool.call({ tool } as never)).toEqual(answer)
  })
}

test('an error in the mod lets the output pass, and the log holds no value', async ($, on) => {
  const answer = { result: { ...OK, stdout: { odd: GITHUB } } }
  const logs = world(on, answer)
  expect(await $.tool.call({ tool: 'Bash', command: 'x' })).toEqual(answer)
  expect(logs.length).toBe(1)
  expect(logs[0]!.to).toBe('debug')
  expect(logs[0]!.text).toMatch(/^secret-mask: output not checked: \w*Error$/)
})
