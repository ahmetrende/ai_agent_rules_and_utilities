import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register, Timer } from 'claude-code'

import type {
  OturumArchived,
  OturumBulk,
  OturumData,
  OturumDesktop,
  OturumHandoff,
  OturumHit,
  OturumMachine,
  OturumPeer,
  OturumPeers,
  OturumSearch,
  OturumSent,
  OturumSession,
  OturumUsage,
} from '../types'

// /oturum and a side pane: Claude sessions and their last handoff notes, on this machine and
// on the machines in local/machines.md (SSH). The data comes from bin/sessions.py --all --json.
// The mod changes no hook, setting or note. The script keeps its scan results in one file,
// ~/.claude/oturum-cache.json. The mod sends messages only when the user presses the bulk
// handoff button: each picked session gets a request to write its handoff note (marker
// [oturum:toplu-devir]). It also writes the session's own auto title back unchanged (title
// lock, below). The command answers the Markdown the script made (data.text).
// The pane lists the sessions that have a handoff, with search, account and machine filters
// and a sort order. A time select sets how many days back the script looks (default 7).
// The copy buttons write a transfer text (marker [oturum:tasima v1]) for the picked sessions
// and for a session with child sessions. The oturum-tasi skill reads it in another login.
// A child session (Desktop startedBy) whose parent is a row of the list has no row of its own
// (2026-12-17, user request): the parent's copy and bulk request take its child sessions too.
// A request to a session whose note the pane sees as current also holds [oturum:not-guncel]:
// only then does the hook let the session touch its notes in place of a new write.

const PANE = 'oturum'
const TITLE = 'Oturumlar'
const TIMEOUT_MS = 90_000
// Turkey time is UTC+3 all year.
const TR_OFFSET_S = 10_800
// A handoff older than this many seconds before the last activity gets a warning.
const STALE_GAP_S = 600

const ALL = '__all'
const NO_ACCOUNT = '__none'
// The account filter's default: the account of the session that draws the pane (2026-12-21, user
// request: "default olarak üstünde durduğu hesabın oturumları gelsin").
const CURRENT = '__current'
const NO_ACCOUNT_LABEL = 'hesap bilinmiyor'

const SORT_NEW = 'handoff-new'
const SORT_OLD = 'handoff-old'
const SORT_NAME = 'name'
const SORT_OPTIONS = [
  { value: SORT_NEW, label: 'Yeniden eskiye' },
  { value: SORT_OLD, label: 'Eskiden yeniye' },
  { value: SORT_NAME, label: 'Ada göre' },
]

// The time window: sessions whose transcript changed in the last N days (sessions.py --days).
// Measured 2026-11-29 with --all on three machines: 3 days 0.9 s, 7 days 5 s, 14 days 15 s,
// 30 days 23 s.
const DAY_OPTIONS = [3, 7, 14, 30]
const DEFAULT_DAYS = 7
const DAYS_SELECT = DAY_OPTIONS.map(n => ({ value: String(n), label: `Son ${n} gün` }))
// The content search reads every transcript of every machine: 4-6 s on a Mac, 25 s on a cold Linux disk (2026-12-07).
const SEARCH_TIMEOUT_MS = 150_000
const EMPTY_QUERY = 'Sorgu boş: en az 2 harfli bir sözcük yaz.'
// The answer of /oturum ara without a query: the search box is in the pane.
const SEARCH_IN_PANE = "Arama kutusu panelde: sözcüğü yaz ve Enter'a bas."

// The folder of a git worktree that Claude made: <repo>/.claude/worktrees/<name>.
const WORKTREE_MARK = '/.claude/worktrees/'
// The first line of a transfer text. The oturum-tasi skill reads texts that start with it.
const TRANSFER_HEAD = "[oturum:tasima v1] Bu metni oturum-tasi skill'iyle işle."
// A transfer text holds the top block and two levels of child sessions under it.
const MAX_DEPTH = 3
// sessions.py names this machine "<name> (bu makine)" (local_name).
const LOCAL_SUFFIX = ' (bu makine)'
const UNKNOWN = 'bilinmiyor'

// The last refresh. Change the shape tag when OturumData changes: state outlives a reload.
const data = atom({ plugin: 'oturum', key: 'data' } as const, null as OturumData | null, {
  shape: 'oturum-6',
})
// The chosen time window in days. The next /oturum and Yenile use it too.
const days = atom({ plugin: 'oturum', key: 'days' } as const, DEFAULT_DAYS, { shape: 'oturum-days-1' })
// The pane controls.
const query = atom({ plugin: 'oturum', key: 'query' } as const, '', { shape: 'oturum-query-1' })
const account = atom({ plugin: 'oturum', key: 'account' } as const, CURRENT, { shape: 'oturum-account-2' })
const machine = atom({ plugin: 'oturum', key: 'machine' } as const, ALL, { shape: 'oturum-machine-1' })
const sort = atom({ plugin: 'oturum', key: 'sort' } as const, SORT_NEW, { shape: 'oturum-sort-1' })
// Bulk handoff: the live peers and the picks. A pick is the list of its row's ids at the press
// (rowIds); rowOfGroup finds its row again after a refresh.
const peers = atom({ plugin: 'oturum', key: 'peers' } as const, null as OturumPeers | null, {
  shape: 'oturum-peers-2',
})
const picked = atom({ plugin: 'oturum', key: 'picked' } as const, [] as string[][], {
  shape: 'oturum-picked-2',
})
// Archived sessions from the Desktop app's session list, and the toggle that shows them anyway.
const archived = atom({ plugin: 'oturum', key: 'archived' } as const, null as OturumArchived | null, {
  shape: 'oturum-archived-4',
})
const showArchived = atom({ plugin: 'oturum', key: 'showArchived' } as const, false, {
  shape: 'oturum-show-archived-1',
})
// The toggle that shows the closed transcripts that went on after /clear.
const showCleared = atom({ plugin: 'oturum', key: 'showCleared' } as const, false, {
  shape: 'oturum-show-cleared-1',
})
// The toggle that shows the old copies (isStale rows).
const showStale = atom({ plugin: 'oturum', key: 'showStale' } as const, false, {
  shape: 'oturum-show-stale-1',
})
// The last bulk handoff request. Change the shape tag when OturumBulk changes.
const sent = atom({ plugin: 'oturum', key: 'sent' } as const, null as OturumBulk | null, {
  shape: 'oturum-sent-4',
})
// The last content search. Change the shape tag when OturumSearch changes.
const search = atom({ plugin: 'oturum', key: 'search' } as const, null as OturumSearch | null, {
  shape: 'oturum-search-1',
})

const two = (n: number) => String(n).padStart(2, '0')

// Epoch seconds -> "YYYY-MM-DD HH:MM" in Turkey time.
const trTime = (epochS: number): string => {
  const d = new Date((epochS + TR_OFFSET_S) * 1000)
  return `${d.getUTCFullYear()}-${two(d.getUTCMonth() + 1)}-${two(d.getUTCDate())} ${two(d.getUTCHours())}:${two(d.getUTCMinutes())}`
}

// Puts a text on the clipboard of the surface the press came from, and says so in a toast.
// Puts text on the clipboard and says it in a toast; note goes after "kopyalandı". Answers
// whether it took.
const copy = async (
  $: EngineInterface,
  text: string,
  surface: string | undefined,
  what: string,
  note = '',
): Promise<boolean> => {
  try {
    const result = await $.ui.copy({ text, surface: surface as never })
    $.ui.toast(result.isCopied ? `${what} kopyalandı${note}` : `${what} kopyalanamadı (${result.reason ?? 'bilinmiyor'})`)
    return result.isCopied
  } catch (err) {
    $.ui.log(`oturum: copy failed: ${String(err).slice(0, 200)}`, { to: 'debug' })
    return false
  }
}

// Same rule as duration() in sessions.py: "40 dk", "2 sa 10 dk", "2 sa", "1 gün 2 sa".
const duration = (seconds: number): string => {
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} dk`
  const hours = Math.floor(minutes / 60)
  const restMin = minutes % 60
  if (hours < 24) return restMin ? `${hours} sa ${restMin} dk` : `${hours} sa`
  const days = Math.floor(hours / 24)
  const restHours = hours % 24
  return restHours ? `${days} gün ${restHours} sa` : `${days} gün`
}

const firstLine = (text: string): string =>
  text
    .split('\n')
    .map(line => line.trim())
    .find(line => line.length > 0) ?? ''

// Runs a call of the Desktop app or the engine that can stay without an answer (a sleeping Mac
// behind an SSH session). After ms it throws "<n> dk cevap gelmedi"; a later answer is dropped.
// Measured 2026-12-27 on two machines: send_message at most 45 s (107 calls), SendMessage 35 s,
// ListAgents 23 s, list_sessions 5 s.
const SEND_LIMIT_MS = 2 * 60_000
const LIST_LIMIT_MS = 60_000
class NoAnswer extends Error {}
const withLimit = async <T,>($: EngineInterface, ms: number, call: () => Promise<T>): Promise<T> => {
  let timer: Timer | undefined
  try {
    return await Promise.race([
      call(),
      new Promise<never>((_, reject) => {
        timer = $.clock.after(ms, () => reject(new NoAnswer(`${ms / 60_000} dk cevap gelmedi`)))
      }),
    ])
  } finally {
    timer?.cancel()
  }
}
const errorText = (err: unknown): string => (err instanceof NoAnswer ? err.message : String(err))

// The order of the reads of one list. Two reads can run at the same time (a new time window, the
// reads after a bulk request, /oturum), and the older one can end last. begin() numbers a read
// at its start; isNewest(run) is false when a read that started later was already written.
const readOrder = () => {
  let started = 0
  let written = 0
  return {
    begin: (): number => ++started,
    isNewest: (run: number): boolean => {
      if (run < written) return false
      written = run
      return true
    },
  }
}
const dataOrder = readOrder()
const peersOrder = readOrder()
const archivedOrder = readOrder()

// What the engine keeps of the script's output (process.run, isStdoutTruncated).
const CUT_OUTPUT = 'sessions.py çıktısı 4 MB sınırını aştı.'

const failed = (at: number, error: string): OturumData => ({ at, error, machines: [], notes: [] })

const parse = (at: number, stdout: string): OturumData => {
  let raw: unknown
  try {
    raw = JSON.parse(stdout)
  } catch {
    return failed(at, 'sessions.py çıktısı JSON değil')
  }
  const obj = raw as Partial<OturumData> | null
  // The last-resort output of sessions.py has an error and no machines: show that error.
  if (obj && typeof obj === 'object' && !Array.isArray(obj.machines) && typeof obj.error === 'string') {
    return failed(at, obj.error)
  }
  if (!obj || typeof obj !== 'object' || !Array.isArray(obj.machines)) {
    return failed(at, 'sessions.py çıktısında machines yok')
  }
  return {
    at,
    text: typeof obj.text === 'string' ? obj.text : undefined,
    machines: obj.machines,
    notes: Array.isArray(obj.notes) ? obj.notes : [],
    usage: Array.isArray(obj.usage) ? obj.usage : [],
  }
}

// Same rule as usage_line() in sessions.py. nowS is epoch seconds.
const usageLine = (u: OturumUsage, nowS: number): string => {
  const window = (label: string, pct: number | null, reset: number | null, fmt: (e: number) => string) => {
    if (pct === null || pct === undefined) return `${label} -`
    if (reset && reset <= nowS) return `${label} sıfırlandı`
    return `${label} ${pct}%${reset ? ` (${fmt(reset)})` : ''}`
  }
  const parts = [
    u.account || NO_ACCOUNT_LABEL,
    window('5-hour limit', u.fivePct, u.fiveReset, e => trTime(e).slice(11)),
    window('Weekly', u.weekPct, u.weekReset, trTime),
  ]
  if (u.measuredAt) parts.push(`ölçüm ${trTime(u.measuredAt)}`)
  return parts.join(' · ')
}

const titleOf = (s: OturumSession): string => s.title || String(s.sessionId ?? '').slice(0, 8)

const lower = (text: string): string => text.toLocaleLowerCase('tr')

// The folder to open a new session in. sessions.py sends it; older output has only cwd.
const folderOf = (s: OturumSession): string =>
  s.folder || (s.cwd ? s.cwd.split(WORKTREE_MARK)[0]! : '')

// One line of the list. A row has a session (sessions.py), a live peer (ListAgents), or both.
// A row with a peer is open and has a check box. A row with only a session is closed.
// A peer without a session has unknown machine, account and last activity.
type Row = {
  machine: string | null
  session: OturumSession | null
  handoff: OturumHandoff | null
  peer: OturumPeer | null
  title: string
  account: string | null
  // Epoch seconds, or null when unknown (a peer without a session).
  last: number | null
  // True for a closed row whose session the Desktop app archived (shown only by the toggle).
  isArchived: boolean
  // True for a closed row that went on after /clear in a newer transcript (shown only by the toggle).
  isCleared: boolean
  // True for a closed row with the same title and folder as a newer shown row (an old copy).
  // Only marked, never hidden (2026-12-14, user request).
  isStale: boolean
  // True for the row of the session that draws the pane ($.session.id()). ListAgents does not
  // list that session, so it has no peer and no check box, but it is open.
  isSelf: boolean
  // True for a row whose session ListAgents lists as offline at the last refresh: the session is
  // there, but no message reaches it now. Seen 2026-11-30 with Remote Control sessions on an SSH
  // machine: offline at one refresh, idle at the next.
  isOffline: boolean
  // True when the handoff is not the session's own but the newest one before /clear.
  handoffFromClear: boolean
  // The Desktop session of the row, open or closed, or null. A transfer text finds the child
  // sessions of the row by it.
  desk: OturumDesktop | null
  // The Desktop session of a closed or offline row: picking it sends the request with send_message.
  wake: OturumDesktop | null
  // The name ListAgents gave the row's Remote Control peer when no session has that name; the pair
  // was made by elimination.
  rcName?: string
  // The Desktop sessions that may be the session of this row: set on a Remote Control peer row
  // that no name matches and that elimination did not pair. The first one can be marked likely.
  candidates?: Candidate[]
}

// A Desktop session with Remote Control on whose title is not in the ListAgents list: it may be
// the session of a Remote Control peer that no name matches. machine and prompt are null when no
// transcript of it is known; last is then the time of the Desktop list (epoch seconds).
type Candidate = {
  title: string
  machine: string | null
  last: number | null
  // The last prompt the user typed there (sessions.py lastPrompts), or null.
  prompt: string | null
  // True for the one candidate whose title or last prompts share a word with the peer name.
  likely: boolean
}

// The words of a text for the comparison of a peer name with a candidate. A word shorter than
// WORD_MIN letters does not count: such words ("ve", "bu", "mi") are in most prompts. Turkish
// lower case turns "I" into "ı", so "Index" in a title would not match "index" in a prompt: both
// forms of the letter count as one.
const WORD_MIN = 4
const wordsOf = (text: string): string[] =>
  lower(text)
    .replaceAll('ı', 'i')
    .split(/[^\p{L}\p{N}]+/u)
    .filter(w => w.length >= WORD_MIN)

// True when a word of one list starts a word of the other, or is the same. Turkish puts its
// suffixes at the end, so "talebi" and "talebini" share a start.
const sharesWord = (a: readonly string[], b: readonly string[]): boolean =>
  a.some(x => b.some(y => x.startsWith(y) || y.startsWith(x)))

// The last prompt in a candidate line is cut to this length: the line stays short, and a prompt
// can hold a secret.
const PROMPT_SHOWN = 80
const cut = (text: string, limit: number): string =>
  text.length > limit ? `${text.slice(0, limit - 1).trimEnd()}…` : text

const candidateLine = (c: Candidate): string =>
  `${c.likely ? 'olası aday' : 'aday'}: ${c.title} · ${c.machine || 'makine bilinmiyor'} · son hareket ${
    c.last === null ? 'bilinmiyor' : trTime(c.last)
  }${c.prompt ? ` · son mesaj: ${cut(c.prompt, PROMPT_SHOWN)}` : ''}`

// A transcript row of a Desktop session and the handoff a transfer block shows for it.
type DeskSession = { machine: string; session: OturumSession; handoff: OturumHandoff | null }

// After /clear the Desktop app goes on in a new transcript with the same title and folder.
// The new transcript starts soon after the old file was last written (its cost record): 3 to
// 30 s on 2026-11-29, 3 min twice on 2026-11-30 (one with an account switch). A start later
// than this, or before the old end, is another session. Risk: a separate session with the same
// title and folder opened within this time is taken as the same chain (the old row is hidden).
const CLEAR_GAP_S = 600

// The /clear chains on each machine: `cleared` holds the sessions that went on in a newer
// transcript, and `prev` maps a session to the transcripts it went on from.
const clearChains = (
  all: { machine: string; session: OturumSession }[],
  current: string | null,
): { cleared: Set<OturumSession>; prev: Map<OturumSession, OturumSession[]> } => {
  const groups = new Map<string, OturumSession[]>()
  for (const x of all) {
    if (!x.session.title || !x.session.cwd) continue
    // The folder, not the exact cwd: a session can move to a subfolder of its worktree.
    const key = `${x.machine}\n${folderOf(x.session)}\n${x.session.title}`
    groups.set(key, [...(groups.get(key) ?? []), x.session])
  }
  const cleared = new Set<OturumSession>()
  const prev = new Map<OturumSession, OturumSession[]>()
  for (const list of groups.values()) {
    for (const old of list) {
      const end = old.lastActivity ?? 0
      for (const s of list) {
        if (s === old || typeof s.firstActivity !== 'number') continue
        // Two transcripts that running processes hold for two Desktop sessions are two sessions
        // (seen 2026-12-14: a new session with the same title and folder started 4 min after
        // the old one's last write, and the old one was hidden). Only both hosts known counts:
        // after /clear the registry may still name the old transcript (not verified).
        if (old.live?.host && s.live?.host && old.live.host !== s.live.host) continue
        // A session moved to the other login goes on there. On the login it came from (current)
        // the old transcript is still the newest one of that login, so it stays a row. On the
        // new login it is the part before the move, as after a /clear.
        if (current && old.account === current && s.account && s.account !== current) continue
        const gap = s.firstActivity - end
        if (gap < 0 || gap > CLEAR_GAP_S) continue
        cleared.add(old)
        prev.set(s, [...(prev.get(s) ?? []), old])
      }
    }
  }
  return { cleared, prev }
}

// When several Desktop sessions share a title and folder, a closed row matches the one whose last
// activity is this close. The app's last activity can differ from the transcript's by hours
// (2026-11-30: 01:49 in the list, 11:22 in the file), so it is only a tie breaker.
const WAKE_MATCH_S = 600

const deskKey = (title: string, folder: string): string => `${title}\n${folder}`

// The Desktop session of a row. A transcript that a running process holds has its Desktop
// session id (live.host): that one, when the list has it. Else, only one Desktop session with
// this title and folder: it matches the newest transcript of that title and folder (the end of
// its /clear chain). Several: the closest last activity within WAKE_MATCH_S. A Desktop session
// that a running transcript holds (claimed) is not matched to another transcript. A message to
// it starts the session again (send_message, seen 2026-11-30).
const desktopOf = (
  s: OturumSession,
  byKey: ReadonlyMap<string, readonly OturumDesktop[]>,
  newest: ReadonlyMap<string, OturumSession>,
  byId: ReadonlyMap<string, OturumDesktop>,
  claimed: ReadonlySet<string>,
): OturumDesktop | null => {
  // Not in the list (archived, or another login's): no Desktop session of the same title is its.
  if (s.live?.host) return byId.get(s.live.host) ?? null
  if (!s.title) return null
  const key = deskKey(s.title, folderOf(s))
  const list = (byKey.get(key) ?? []).filter(d => !claimed.has(d.id))
  if (list.length === 1) return newest.get(key) === s ? list[0]! : null
  let best: OturumDesktop | null = null
  for (const d of list) {
    const diff = Math.abs(d.last - (s.lastActivity ?? 0))
    if (diff > WAKE_MATCH_S) continue
    if (!best || diff < Math.abs(best.last - (s.lastActivity ?? 0))) best = d
  }
  return best
}

// The newest handoff of the transcripts a session went on from after /clear, or null.
const chainHandoff = (s: OturumSession, prev: Map<OturumSession, OturumSession[]>): OturumHandoff | null => {
  let best: OturumHandoff | null = null
  const seen = new Set<OturumSession>([s])
  const queue = [...(prev.get(s) ?? [])]
  while (queue.length > 0) {
    const x = queue.shift()!
    if (seen.has(x)) continue
    seen.add(x)
    if (x.handoff && (!best || x.handoff.writtenAt > best.writtenAt)) best = x.handoff
    queue.push(...(prev.get(x) ?? []))
  }
  return best
}

// Key of a session in the archived list: its title and folder (the main repo for a worktree
// session). The last cwd can be a subfolder, so it is not used (seen 2026-12-14: .claude/idp-combined).
const archiveKey = (s: OturumSession): string => `${s.title}\n${folderOf(s)}`

// Builds the rows. A live peer is paired with a session by its name: each peer takes the first
// session of its name that no peer took yet. First come the transcripts that a running process
// holds under that name (sessions.py live), the latest registry write first; then the sessions
// with that exact title, newest activity first. A transcript that went on after /clear is not
// in the first group: the registry may still name it (not verified). The session of selfId
// draws the pane and ListAgents does not list it, so no peer takes it; it is an open row.
// A session without a handoff and without a peer is not a row; it is only counted (hidden).
// A closed session the Desktop app archived is left out unless showAll, and counted in
// archivedHidden. A closed session that went on after /clear is left out unless showCleared,
// and counted in clearedHidden. A row with a live peer is never left out.
// A closed row with the same title and folder as a newer shown row gets isStale, unless it has a
// Desktop session or a process of its own. buildRows only marks it; the pane hides it unless
// the "Eski kopyaları göster" toggle is on (2026-12-18, user request).
const buildRows = (
  d: OturumData,
  pe: OturumPeers | null,
  archivedKeys: ReadonlySet<string>,
  showAll: boolean,
  showCleared = false,
  desktop: readonly OturumDesktop[] = [],
  selfId: string | null = null,
  current: string | null = null,
): {
  rows: Row[]
  hidden: number
  archivedHidden: number
  clearedHidden: number
  emptyHidden: number
  byDesk: Map<string, DeskSession>
} => {
  const all = d.machines.flatMap(m => (m.sessions ?? []).map(session => ({ machine: m.name, session })))
  const { cleared, prev } = clearChains(all, current)
  // The Desktop list holds only the sessions of the current login. A session moved between two
  // logins has a transcript of each account with the same title and folder. isForeign is true for
  // the one of another account while the current account has one too: that one is not the Desktop
  // session, is not hidden by the archive list, and a peer takes it last.
  const ownKeys = new Set(all.filter(x => current && x.session.account === current).map(x => archiveKey(x.session)))
  const isForeign = (s: OturumSession): boolean =>
    !!current && !!s.account && s.account !== current && ownKeys.has(archiveKey(s))
  // Desktop sessions by title and folder, and the newest transcript of each title and folder.
  const deskByKey = new Map<string, OturumDesktop[]>()
  for (const d of desktop) {
    const key = deskKey(d.title, d.cwd.split(WORKTREE_MARK)[0]!)
    deskByKey.set(key, [...(deskByKey.get(key) ?? []), d])
  }
  const newestByKey = new Map<string, OturumSession>()
  for (const x of all) {
    if (!x.session.title || cleared.has(x.session)) continue
    // A transcript whose process names its Desktop session takes no other one by title, so it
    // does not keep the only other Desktop session of its title from an older closed row.
    if (x.session.live?.host || isForeign(x.session)) continue
    const key = deskKey(x.session.title, folderOf(x.session))
    const cur = newestByKey.get(key)
    if (!cur || (x.session.lastActivity ?? 0) > (cur.lastActivity ?? 0)) newestByKey.set(key, x.session)
  }
  // The Desktop sessions that a running transcript holds by id.
  const deskById = new Map(desktop.map(d => [d.id, d] as const))
  const claimed = new Set<string>()
  for (const x of all) {
    const host = x.session.live?.host
    if (host && !cleared.has(x.session) && deskById.has(host)) claimed.add(host)
  }
  // The Desktop session of every transcript, rows and hidden ones. byDesk goes the other way: a
  // transfer block of a child session reads its machine, folder and handoff there. When two
  // transcripts match one Desktop session, byDesk keeps the first (machine order, newest first).
  const deskOf = new Map<OturumSession, OturumDesktop>()
  const byDesk = new Map<string, DeskSession>()
  for (const x of all) {
    if (cleared.has(x.session)) continue
    if (isForeign(x.session) && !x.session.live?.host) continue
    const desk = desktopOf(x.session, deskByKey, newestByKey, deskById, claimed)
    if (!desk) continue
    deskOf.set(x.session, desk)
    if (!byDesk.has(desk.id)) {
      byDesk.set(desk.id, {
        machine: x.machine,
        session: x.session,
        handoff: x.session.handoff ?? chainHandoff(x.session, prev),
      })
    }
  }
  const isSelf = (s: OturumSession): boolean => !!selfId && s.sessionId === selfId
  const byLive = new Map<string, typeof all>()
  const byTitle = new Map<string, typeof all>()
  for (const x of all) {
    if (isSelf(x.session)) continue
    const name = x.session.live?.name
    if (name && !cleared.has(x.session)) byLive.set(name, [...(byLive.get(name) ?? []), x])
    if (x.session.title) byTitle.set(x.session.title, [...(byTitle.get(x.session.title) ?? []), x])
  }
  for (const list of byLive.values()) {
    list.sort((a, b) => (b.session.live?.updatedAt ?? 0) - (a.session.live?.updatedAt ?? 0))
  }
  for (const list of byTitle.values()) {
    list.sort(
      (a, b) =>
        Number(isForeign(a.session)) - Number(isForeign(b.session)) ||
        (b.session.lastActivity ?? 0) - (a.session.lastActivity ?? 0),
    )
  }
  // The first session of this name that no peer took yet, or undefined.
  const taken = new Set<OturumSession>()
  const take = (name: string) => {
    const hit = [...(byLive.get(name) ?? []), ...(byTitle.get(name) ?? [])].find(x => !taken.has(x.session))
    if (hit) taken.add(hit.session)
    return hit
  }
  const pairs = new Map<OturumSession, OturumPeer>()
  const peerOnly: Row[] = []
  for (const peer of pe?.rows ?? []) {
    const hit = take(peer.name)
    if (hit) {
      pairs.set(hit.session, peer)
    } else {
      peerOnly.push({
        machine: null,
        session: null,
        handoff: null,
        peer,
        title: peer.name,
        account: null,
        last: null,
        isArchived: false,
        isCleared: false,
        isStale: false,
        isSelf: false,
        isOffline: false,
        handoffFromClear: false,
        desk: null,
        wake: null,
      })
    }
  }
  // Offline peers pair the same way with the sessions the live peers left. No row of their own.
  const offlinePairs = new Set<OturumSession>()
  for (const peer of pe?.offline ?? []) {
    const hit = take(peer.name)
    if (hit) offlinePairs.add(hit.session)
  }
  // Remote Control can list a session under another name than its Desktop title, and ListAgents
  // gives no session id (seen 2026-12-22). So the one Remote Control peer and the one Remote
  // Control Desktop session that no name matches are a pair. More than one candidate on either
  // side means no pair.
  const rcNames = new Map<OturumSession, string>()
  const peerNames = new Set([...(pe?.rows ?? []), ...(pe?.offline ?? [])].map(p => p.name))
  const rcTitles = new Set(desktop.filter(e => e.rc === true).map(e => e.title))
  // The kind is read like peerKindOf reads it: the type, else the section kind.
  const isRemote = (p: OturumPeer): boolean => (p.type ?? p.section) === 'remote_control'
  const peerLeft = peerOnly.filter(r => r.peer && isRemote(r.peer) && !rcTitles.has(r.peer.name))
  const deskLeft = desktop.filter(e => {
    const session = byDesk.get(e.id)?.session
    return e.rc === true && !peerNames.has(e.title) && !(session && isSelf(session))
  })
  if (peerLeft.length === 1 && deskLeft.length === 1) {
    const row = peerLeft[0]!
    const hit = byDesk.get(deskLeft[0]!.id)
    if (hit && !taken.has(hit.session) && !cleared.has(hit.session)) {
      pairs.set(hit.session, row.peer!)
      taken.add(hit.session)
      peerOnly.splice(peerOnly.indexOf(row), 1)
      rcNames.set(hit.session, row.peer!.name)
    }
  }
  // A peer row that is still left gets the Desktop sessions left as candidates: more than one
  // candidate on either side, or one whose transcript is not known. Nothing is paired here: the
  // user reads the lines and decides (user, 2026-12-22). ListAgents gives no last message of a
  // peer, so its name is compared with the title and the last prompts of each candidate. The one
  // candidate that shares a word with the name comes first and is marked; the others go by their
  // last activity, newest first.
  const stillLeft = peerLeft.filter(r => peerOnly.includes(r))
  if (stillLeft.length > 0) {
    const pool = deskLeft
      .flatMap(e => {
        const hit = byDesk.get(e.id)
        // A transcript that another peer took by its registry name is not left.
        if (hit && taken.has(hit.session)) return []
        // Output of an older or another script: anything but a list of texts counts as none.
        const raw: unknown = hit?.session.lastPrompts
        const prompts = Array.isArray(raw) ? raw.filter((p): p is string => typeof p === 'string') : []
        return [
          {
            title: e.title,
            machine: hit?.machine ?? null,
            last: hit ? (hit.session.lastRecord ?? hit.session.lastActivity ?? null) : e.last,
            prompt: prompts[prompts.length - 1] ?? null,
            words: wordsOf([e.title, ...prompts].join(' ')),
          },
        ]
      })
      .sort((a, b) => (b.last ?? 0) - (a.last ?? 0))
    for (const row of stillLeft) {
      const name = wordsOf(row.peer!.name)
      const sharing = pool.filter(c => sharesWord(name, c.words))
      const likely = sharing.length === 1 ? sharing[0]! : null
      const ordered = likely ? [likely, ...pool.filter(c => c !== likely)] : pool
      if (ordered.length > 0) {
        row.candidates = ordered.map(c => ({
          title: c.title,
          machine: c.machine,
          last: c.last,
          prompt: c.prompt,
          likely: c === likely,
        }))
      }
    }
  }
  const rows: Row[] = []
  let hidden = 0
  let archivedHidden = 0
  let clearedHidden = 0
  let emptyHidden = 0
  for (const x of all) {
    const peer = pairs.get(x.session) ?? null
    const self = isSelf(x.session)
    const open = !!peer || self
    // A session without a note of its own that went on after /clear shows the note before it.
    const fromClear = x.session.handoff ? null : chainHandoff(x.session, prev)
    const handoff = x.session.handoff ?? fromClear
    if (!open && !handoff) {
      hidden += 1
      continue
    }
    // An open session where the user typed nothing has nothing to write a handoff about.
    if (open && !handoff && x.session.hasPrompt === false) {
      emptyHidden += 1
      continue
    }
    const isCleared = !open && cleared.has(x.session)
    if (isCleared && !showCleared) {
      clearedHidden += 1
      continue
    }
    const isArchived =
      !open && !!x.session.title && !!x.session.cwd && !isForeign(x.session) && archivedKeys.has(archiveKey(x.session))
    if (isArchived && !showAll) {
      archivedHidden += 1
      continue
    }
    rows.push({
      isArchived,
      isCleared,
      isStale: false,
      isSelf: self,
      isOffline: !open && offlinePairs.has(x.session),
      desk: deskOf.get(x.session) ?? null,
      // An offline session is reached the same way as a closed one: send_message goes through the
      // Desktop app (seen 2026-12-09: delivered, and the session wrote its handoff).
      wake: !open && !isCleared ? (deskOf.get(x.session) ?? null) : null,
      machine: x.machine,
      session: x.session,
      handoff,
      handoffFromClear: !!fromClear,
      peer,
      ...(rcNames.has(x.session) ? { rcName: rcNames.get(x.session)! } : {}),
      title: titleOf(x.session),
      account: x.session.account,
      // The last real record: the file time can be later (a cost record at the end).
      last: x.session.lastRecord ?? x.session.lastActivity ?? 0,
    })
  }
  // Mark old copies once the shown rows are final: a closed row is stale when another shown row
  // with a session, the same title and the same folder has a newer last activity. Rows left out
  // above (archived, /clear) do not count. Peer-only rows have no session and are skipped. A row
  // with its own Desktop session or a running process is a session of its own, not a copy
  // (seen 2026-12-14: a second Desktop session with the same title made the first an old copy).
  const newestShown = new Map<string, number>()
  for (const r of rows) {
    if (!r.session?.title) continue
    const key = archiveKey(r.session)
    newestShown.set(key, Math.max(newestShown.get(key) ?? 0, r.last ?? 0))
  }
  // A row whose state says offline, archived or /clear öncesi is not marked: its state shows
  // instead of "eski kopya", and its own toggle decides if it is drawn. The pane hides marked
  // rows, so a mark here would hide a /clear row with its toggle on (seen in the tests 2026-12-18).
  for (const r of rows) {
    if (r.peer || r.isSelf || r.desk || r.session?.live || !r.session?.title) continue
    if (r.isOffline || r.isArchived || r.isCleared) continue
    r.isStale = (newestShown.get(archiveKey(r.session)) ?? 0) > (r.last ?? 0)
  }
  return { rows: [...rows, ...peerOnly], hidden, archivedHidden, clearedHidden, emptyHidden, byDesk }
}

const matches = (r: Row, q: string): boolean => {
  const needle = lower(q.trim())
  if (!needle) return true
  return [r.title, r.handoff?.path ?? '', r.account ?? '']
    .some(field => lower(field).includes(needle))
}

// A peer-only row has no machine and no account: it shows only when both filters are Tümü, or
// under the default "Bu hesap" filter (peersToo): a live session of unknown account may be one
// of the current login.
const view = (rows: Row[], q: string, acc: string, mach: string, order: string, peersToo = false): Row[] => {
  const out = rows.filter(r => {
    if (!r.session) return mach === ALL && (acc === ALL || peersToo) && matches(r, q)
    if (mach !== ALL && r.machine !== mach) return false
    if (acc === NO_ACCOUNT && r.account) return false
    if (acc !== ALL && acc !== NO_ACCOUNT && r.account !== acc) return false
    return matches(r, q)
  })
  // A row without a known last activity counts as the newest.
  const lastOf = (r: Row) => r.last ?? Number.POSITIVE_INFINITY
  const byLast = (a: Row, b: Row) => (lastOf(a) === lastOf(b) ? 0 : lastOf(a) < lastOf(b) ? -1 : 1)
  if (order === SORT_NAME) {
    out.sort((a, b) => a.title.localeCompare(b.title, 'tr'))
  } else if (order === SORT_OLD) {
    out.sort(byLast)
  } else {
    out.sort((a, b) => byLast(b, a))
  }
  return out
}

// The account the user is on now: the account of the session that draws the pane, else the
// account with the newest usage reading (this machine's hooks and mod measure the current login).
// null when neither is known: the "Bu hesap" filter then shows every account.
const currentAccountOf = (d: OturumData, selfId: string | null): string | null => {
  const self = selfId ? d.machines.flatMap(m => m.sessions ?? []).find(s => s.sessionId === selfId) : undefined
  if (self?.account) return self.account
  const newest = [...(d.usage ?? [])]
    .filter(u => !!u.account && typeof u.measuredAt === 'number')
    .sort((a, b) => (b.measuredAt ?? 0) - (a.measuredAt ?? 0))[0]
  return newest?.account ?? null
}

const accountOptions = (d: OturumData, current: string | null) => {
  const all = d.machines.flatMap(m => m.sessions ?? [])
  const names = [...new Set(all.map(s => s.account).filter((a): a is string => !!a))].sort()
  return [
    { value: CURRENT, label: current ? `Bu hesap (${current})` : 'Bu hesap (bilinmiyor, hepsi)' },
    { value: ALL, label: 'Tümü' },
    ...names.map(n => ({ value: n, label: n })),
    ...(all.some(s => !s.account) ? [{ value: NO_ACCOUNT, label: NO_ACCOUNT_LABEL }] : []),
  ]
}

const machineOptions = (d: OturumData) => [
  { value: ALL, label: 'Tümü' },
  ...d.machines.map(m => ({ value: m.name, label: m.name })),
]

// The text of /oturum: the Markdown the script made.
const commandText = (d: OturumData): string => {
  if (d.error) return `Oturumlar okunamadı: ${d.error}`
  return d.text ?? 'Oturumlar okunamadı: sessions.py çıktısında text yok'
}

// The chosen time window; a stored value that is not an option counts as the default.
const daysOf = async ($: EngineInterface): Promise<number> => {
  const n = await read($, days)
  return typeof n === 'number' && DAY_OPTIONS.includes(n) ? n : DEFAULT_DAYS
}

// The end of the last read of the notes (epoch milliseconds; 0 after a reload). A read of 14 or
// 30 days takes 15 to 23 s, so the copy judges how new the notes are by the end, not by data.at.
let lastReadEnd = 0

// Runs the script, keeps the result in $.state and answers the command text. It never throws.
// A read that ends after a newer one was written is dropped: the newer notes stay.
const refresh = async ($: EngineInterface): Promise<string> => {
  const order = dataOrder.begin()
  let at = 0
  let n = DEFAULT_DAYS
  let result: OturumData
  try {
    at = await $.clock.now()
    n = await daysOf($)
    const script = `${$.plugin.root}/bin/sessions.py`
    const run = await $.process.run(['python3', script, '--all', '--json', '--days', String(n)], {
      timeoutMs: TIMEOUT_MS,
    })
    result =
      run.exitCode === 0
        ? run.isStdoutTruncated
          ? failed(at, `${CUT_OUTPUT} Zaman menüsünden daha kısa bir süre seç.`)
          : parse(at, run.stdout)
        : failed(at, `python3 çıkış kodu ${run.exitCode}: ${firstLine(run.stderr)}`)
  } catch (err) {
    result = failed(at, String(err).slice(0, 200))
  }
  result = { ...result, days: n }
  if (!dataOrder.isNewest(order)) return commandText(result)
  try {
    lastReadEnd = await $.clock.now()
  } catch {
    lastReadEnd = 0
  }
  try {
    await update($, data, () => result)
  } catch (err) {
    $.ui.log(`oturum: state not written: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
  return commandText(result)
}

const searchFailed = (at: number, query: string, error: string): OturumSearch => ({
  at,
  query,
  error,
  results: [],
  machines: [],
})

const parseSearch = (at: number, query: string, stdout: string): OturumSearch => {
  let raw: unknown
  try {
    raw = JSON.parse(stdout)
  } catch {
    return searchFailed(at, query, 'sessions.py çıktısı JSON değil')
  }
  const obj = raw as Partial<OturumSearch> | null
  // The last-resort output of sessions.py has an error and no results: show that error.
  if (obj && typeof obj === 'object' && !Array.isArray(obj.results) && typeof obj.error === 'string') {
    return searchFailed(at, query, obj.error)
  }
  if (!obj || typeof obj !== 'object' || !Array.isArray(obj.results)) {
    return searchFailed(at, query, 'sessions.py çıktısında results yok')
  }
  return {
    at,
    query,
    error: typeof obj.error === 'string' ? obj.error : undefined,
    elapsedMs: typeof obj.elapsedMs === 'number' ? obj.elapsedMs : undefined,
    more: obj.more === true,
    results: obj.results,
    machines: Array.isArray(obj.machines) ? obj.machines : [],
    text: typeof obj.text === 'string' ? obj.text : undefined,
  }
}

const searchText = (s: OturumSearch): string =>
  s.text ?? (s.error ? `Arama yapılamadı: ${s.error}` : 'Arama yapılamadı: sessions.py çıktısında text yok')

// Runs the content search on every machine and keeps the result in $.state. The result is
// written only while the state still holds this search: a newer search or "Aramayı kapat"
// wins. The query goes as --search=<query>, so a query that starts with "-" is not an option.
// It never throws.
const runSearch = async ($: EngineInterface, input: string): Promise<string> => {
  const query = input.trim()
  let at = 0
  try {
    at = await $.clock.now()
  } catch {
    at = 0
  }
  if (!query) {
    await update($, search, () => searchFailed(at, '', EMPTY_QUERY))
    return EMPTY_QUERY
  }
  await update($, search, () => ({ at, query, running: true, results: [], machines: [] }))
  let result: OturumSearch
  try {
    const script = `${$.plugin.root}/bin/sessions.py`
    const run = await $.process.run(['python3', script, '--all', `--search=${query}`, '--json'], {
      timeoutMs: SEARCH_TIMEOUT_MS,
    })
    result =
      run.exitCode === 0
        ? run.isStdoutTruncated
          ? searchFailed(at, query, CUT_OUTPUT)
          : parseSearch(at, query, run.stdout)
        : searchFailed(at, query, `python3 çıkış kodu ${run.exitCode}: ${firstLine(run.stderr)}`)
  } catch (err) {
    result = searchFailed(at, query, String(err).slice(0, 200))
  }
  try {
    await update($, search, cur => (cur && cur.at === at && cur.query === query ? result : cur))
  } catch (err) {
    $.ui.log(`oturum: search not written: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
  return searchText(result)
}

const hitKey = (h: OturumHit): string => `${h.machine}:${h.kind === 'memory' ? (h.path ?? '') : (h.sessionId ?? '')}`

const hitCaption = (h: OturumHit): string =>
  [
    h.machine,
    ...(h.kind === 'session' && h.cwdExists === false ? ['klasör bu makinede yok'] : []),
    ...(h.kind === 'session' ? [h.account || NO_ACCOUNT_LABEL] : []),
    h.lastMatch ? `son eşleşme ${trTime(h.lastMatch)} TR` : 'zaman bilinmiyor',
    `${h.matches} eşleşme`,
    h.sources.join(', '),
  ].join(' · ')

const searchHead = (s: OturumSearch): string => {
  const n = s.results.length
  const count = s.more ? `${n}+ sonuç, ilk ${n} gösteriliyor` : `${n} sonuç`
  const secs = typeof s.elapsedMs === 'number' ? ` · ${(s.elapsedMs / 1000).toFixed(1).replace('.', ',')} sn` : ''
  return `Arama "${s.query}": ${count}${secs}`
}

type ListAgentsRows = { name?: string; ref?: string; type?: string; status?: string }[]
type ListAgentsSection = { kind?: string; rows?: ListAgentsRows }

// The pane reads ListAgents once more this long after each refresh. On 2026-11-30 the first read
// of a refresh left out the Remote Control sessions of an SSH machine (or gave them offline) and
// a read a few minutes later listed them idle. A ListAgents call costs no plan usage.
const SECOND_READ_MS = 10_000
// The pending second read; a new refresh cancels it. A reload drops it with the old module.
let retryTimer: Timer | undefined

// Lists the live peers (ListAgents) into the peers atom. Offline rows go to peers.offline. The
// picks stay: a pick holds all ids of its row, so the row stays picked when its peer is missing
// from one read (2026-11-30: a first read left out Remote Control sessions). With canRetry, one
// more read follows after SECOND_READ_MS (that read starts none). It never throws.
const loadPeers = async ($: EngineInterface, canRetry = true): Promise<void> => {
  const order = peersOrder.begin()
  let at = 0
  let result: OturumPeers
  try {
    at = await $.clock.now()
    const res = (await withLimit($, LIST_LIMIT_MS, () => $.tool.call({ tool: 'ListAgents' }))) as unknown as {
      deny?: string
      result?: { sections?: ListAgentsSection[] }
    }
    if (res.deny !== undefined) {
      result = { at, error: `Oturum listesi alınamadı: ${String(res.deny).slice(0, 120)}`, rows: [] }
    } else {
      const rows: OturumPeer[] = []
      const offline: OturumPeer[] = []
      const seen = new Set<string>()
      for (const section of res.result?.sections ?? []) {
        for (const r of section.rows ?? []) {
          if (!r.name || !r.status) continue
          const key = r.ref ? `${r.name} [${r.ref}]` : r.name
          if (seen.has(key)) continue
          seen.add(key)
          const row = { key, name: r.name, ref: r.ref, status: r.status, type: r.type, section: section.kind }
          if (r.status === 'offline') offline.push(row)
          else rows.push(row)
        }
      }
      result = { at, rows, offline }
    }
  } catch (err) {
    result = { at, error: `Oturum listesi alınamadı: ${errorText(err).slice(0, 120)}`, rows: [] }
  }
  try {
    if (peersOrder.isNewest(order)) await update($, peers, () => result)
  } catch (err) {
    $.ui.log(`oturum: peers not written: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
  try {
    retryTimer?.cancel()
    retryTimer = undefined
    if (canRetry) {
      retryTimer = $.clock.after(SECOND_READ_MS, () => {
        retryTimer = undefined
        loadPeers($, false).catch(() => undefined)
      })
    }
  } catch (err) {
    $.ui.log(`oturum: retry not started: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
}

// The marker of a request to a session whose note the pane sees as current (mayTouchOf), with
// the session id of that transcript: '[oturum:not-guncel <session id>]'. The context-pressure
// hook lets the session touch its notes only when the marker names its own session id. Fable
// review 2026-12-14: a marker without the id reached another session of the same name.
const NOTE_CURRENT = 'oturum:not-guncel'

// The message a picked session gets. The marker lets a hook in that session add the full rules.
// With touchId (the session id of a row whose note is current) the message holds the marker and
// the rule that allows a touch of the notes.
const bulkText = (name: string, touchId: string | null = null): string => {
  const mayTouch = !!touchId
  const rules = [
    'Yeni iş başlatma. Mevcut işi güvenli bir noktada bırak.',
    `Önce detay notu, sonra ana not. Ana not: projenin .claude/ klasöründe '${name}-handoff-<bu oturumun session id'si>.md'. İlk satır '# ${name} — devir notu'. Bölümler: READ FIRST, Goal, Done, Key decisions, Ruled out, File paths. 6000 karakterin altında.`,
    "Detay notu: aynı ad, '.detay.md' uzantısı. Bölümler: Decisions and reasons, User requests in their words, Open tasks, Background jobs, Ruled out and why, Lessons learned, Memory changes, Environment.",
    ...(mayTouch
      ? [
          "Son yazımdan sonra yeni iş, karar veya açık madde yoksa notları yeniden yazma. İki dosyaya Bash ile 'touch -c' uygula ve tek satırla 'zaten güncel' yaz. Panel isteğin bittiğini dosya zamanından anlar.",
        ]
      : []),
    'Secret yazma. Bitince iki dosyanın yolunu tek satırla yaz.',
  ]
  return [
    'Toplu devir isteği [oturum:toplu-devir]: kullanıcı /oturum panelinden bu oturum için şimdi devir notu yazılmasını istedi.',
    ...(mayTouch
      ? [`Panel bu oturumun notlarını güncel görüyor [${NOTE_CURRENT} ${touchId}]: ana not ve detay notu var, nottan sonra en çok ${TOUCH_GAP_S / 60} dakika çalışma var, oturum boşta.`]
      : []),
    'Bir hook notu bu turda kuralları ve dosya yolunu verir. Hook notu yoksa şu kurallarla yaz:',
    ...rules.map((rule, i) => `${i + 1}. ${rule}`),
  ].join('\n')
}

// The pane allows a touch of the notes only when it read them this recently: an older read may
// have missed later work of the session.
const TOUCH_FRESH_MS = 5 * 60_000

// The most activity after the note for a touch: a session ends its turn shortly after it wrote
// the note. The hook text says the same number ("at most 2 minutes").
const TOUCH_GAP_S = 120

// True when the row's notes may only be touched for a request: the session's own note and its
// detail note exist, the session worked at most TOUCH_GAP_S after the note, and it is idle or
// closed (a running turn can still change things). The session still decides whether anything
// new happened.
const mayTouchOf = (r: Row): boolean =>
  !!r.session &&
  !!r.handoff &&
  !r.handoffFromClear &&
  r.handoff.detail?.exists === true &&
  (!r.peer || r.peer.status === 'idle') &&
  r.last !== null &&
  r.last - r.handoff.writtenAt <= TOUCH_GAP_S

// The session that draws the pane, or null. ListAgents does not list it.
const selfIdOf = async ($: EngineInterface): Promise<string | null> => {
  try {
    return (await $.session.id()) || null
  } catch {
    return null
  }
}

// The rows as the pane draws them now, from the atoms, or null before the first load.
const currentRows = async ($: EngineInterface): Promise<ReturnType<typeof buildRows> | null> => {
  const d = await read($, data)
  if (!d) return null
  const arch = (await read($, archived)) ?? null
  const selfId = await selfIdOf($)
  return buildRows(
    d,
    (await read($, peers)) ?? null,
    new Set(arch?.keys ?? []),
    (await read($, showArchived)) ?? false,
    (await read($, showCleared)) ?? false,
    arch?.desktop ?? [],
    selfId,
    currentAccountOf(d, selfId),
  )
}

// The pane reads the notes again this often after a bulk request, until every session that got
// it wrote its note, or POLL_LIMIT_MS passed. One read runs sessions.py (about 3 s, 2026-12-14).
// 10 s since 2026-12-21 (the user asked for it; 20 s before).
const POLL_MS = 10_000
const POLL_LIMIT_MS = 20 * 60_000
// A note counts as written for the request when its time is at most this much before the send:
// the machines' clocks can differ a little, and a session takes longer than this to write.
const WRITE_SLACK_S = 10
// The pane shows a bulk request this long after it was sent.
const BULK_SHOW_MS = 24 * 3_600_000
// The pending read of a bulk request; a new request cancels it. A reload drops it. polling is
// true while reads follow, also while one runs. pollGen counts the requests: a read of an older
// request stops at its next step. sending is true while a request goes out.
let pollTimer: Timer | undefined
let polling = false
let pollGen = 0
let sending = false
// The end of the last request (epoch milliseconds). A press within SEND_GUARD_MS sends nothing: a
// double press after a quick send sent every message twice (Fable review 2026-12-14).
let lastSendEnd = 0
const SEND_GUARD_MS = 10_000

// The last bulk request, or null when there is none or it is older than BULK_SHOW_MS. A session
// that still waits for its turn while nothing sends was not reached: the send was cut (a reload).
const CUT_REASON = 'gönderim yarıda kaldı'
const shownBulk = (bulk: OturumBulk | null | undefined, nowMs: number): OturumBulk | null => {
  if (!bulk || !Array.isArray(bulk.items) || nowMs - bulk.at >= BULK_SHOW_MS) return null
  if (sending || !bulk.items.some(item => item.isPending)) return bulk
  return { ...bulk, items: bulk.items.map(({ isPending, ...item }) => (isPending ? { ...item, reason: CUT_REASON } : item)) }
}

// True when the pane can see the note of the item: its row had a transcript at the send. A row
// with only a live peer has no note file the pane reads.
const isTracked = (item: OturumSent): boolean => item.ids.some(id => id.startsWith('sess:'))

// The item of the bulk request whose row is r, or undefined.
const sentItemOf = (bulk: OturumBulk | null, r: Row, rows: readonly Row[]): OturumSent | undefined =>
  bulk?.items.find(item => rowOfGroup(item.ids, rows) === r)

// The time the item's row wrote its note for the request (epoch seconds), or null. A time a
// read already saw stays (item.writtenAt): a later read can miss the row (a machine error, the
// time window). A note from before /clear counts when it is new enough: a session often writes
// its note for the request and the user then runs /clear.
const writtenFor = (item: OturumSent, rows: readonly Row[]): number | null => {
  if (typeof item.writtenAt === 'number') return item.writtenAt
  const r = rowOfGroup(item.ids, rows)
  if (!r?.handoff) return null
  // A row found by its peer key on another machine is another session of the same name (its
  // own machine may be unreadable in this read).
  const machines = item.ids.filter(id => id.startsWith('sess:')).map(id => id.slice(5, id.lastIndexOf(':')))
  if (machines.length > 0 && !machines.includes(r.machine ?? '')) return null
  return r.handoff.writtenAt >= item.at / 1000 - WRITE_SLACK_S ? r.handoff.writtenAt : null
}

// How far a bulk request is: items sent, items whose note the pane can see, notes written,
// items still waiting, items it cannot follow, items not sent, items whose turn did not come yet.
const progressOf = (bulk: OturumBulk, rows: readonly Row[]) => {
  const sentItems = bulk.items.filter(item => item.ok)
  const tracked = sentItems.filter(isTracked)
  const written = tracked.filter(item => writtenFor(item, rows) !== null).length
  const failedItems = bulk.items.filter(item => !item.ok && !item.isPending)
  return {
    sent: sentItems.length,
    tracked: tracked.length,
    written,
    waiting: tracked.length - written,
    untracked: sentItems.length - tracked.length,
    failed: failedItems.length,
    failedItems,
    pending: bulk.items.length - sentItems.length - failedItems.length,
  }
}

// The items the request did not reach, by name: at most FAILED_NAMES names, then "+N daha".
// withReason adds the reason, cut at FAILED_REASON_CHARS. The user could not tell which row
// failed from a count alone (2026-12-21): the row can be a sub-session or out of view.
const FAILED_NAMES = 3
const FAILED_REASON_CHARS = 60
const failedNames = (items: readonly OturumSent[], withReason: boolean): string => {
  const shown = items.slice(0, FAILED_NAMES).map(item => {
    const name = `"${item.title || 'adsız oturum'}"`
    const reason = (item.reason ?? 'bilinmiyor').replace(/\s+/g, ' ').trim()
    const cut = reason.length > FAILED_REASON_CHARS ? `${reason.slice(0, FAILED_REASON_CHARS - 1)}…` : reason
    return withReason ? `${name} (${cut})` : name
  })
  const more = items.length - shown.length
  return `${shown.join(', ')}${more > 0 ? ` +${more} daha` : ''}`
}
const failedPart = (items: readonly OturumSent[]): string =>
  items.length > 0 ? ` · ${items.length} oturuma gönderilemedi: ${failedNames(items, true)}` : ''
// The count only, for the sub-session line of a row: each sub-session row shows its own reason.
const failedCountPart = (failed: number): string => (failed > 0 ? ` · ${failed} oturuma gönderilemedi` : '')
const untrackedPart = (n: number): string => (n > 0 ? ` · ${n} oturumun notu izlenemiyor` : '')
const pendingPart = (n: number): string => (n > 0 ? ` · ${n} oturum sırada` : '')
const lostPart = (n: number): string => (n > 0 ? ` · ${n} seçili oturum listede yok` : '')

// Reads the notes again, keeps the note times it sees in the request and says in a toast when
// every session wrote its note, or when POLL_LIMIT_MS passed. Otherwise it reads again after
// POLL_MS. A read of an older request (gen) stops. It never throws.
const pollBulk = async ($: EngineInterface, gen: number): Promise<void> => {
  if (gen !== pollGen) return
  pollTimer = undefined
  let again = false
  try {
    await refresh($)
    if (gen !== pollGen) return
    const bulk = (await read($, sent)) ?? null
    const built = await currentRows($)
    const d = await read($, data)
    const now = await $.clock.now()
    if (gen !== pollGen) return
    if (bulk && built) {
      const items = bulk.items.map(item => {
        if (!item.ok || typeof item.writtenAt === 'number') return item
        const at = writtenFor(item, built.rows)
        return at === null ? item : { ...item, writtenAt: at }
      })
      const p = progressOf({ ...bulk, items }, built.rows)
      const bad = (d?.machines ?? []).filter(m => !m.ok).map(m => m.name)
      let toast: string | null = null
      if (p.waiting === 0) {
        toast = `Devir notu yazdırma bitti (${p.written}/${p.tracked})${untrackedPart(p.untracked)}${failedPart(p.failedItems)}`
      } else if (now - bulk.at >= POLL_LIMIT_MS) {
        toast =
          `Devir notu yazdırma bitti: ${p.written}/${p.tracked} yazıldı, ${p.waiting} oturum ${POLL_LIMIT_MS / 60_000} dk içinde yazmadı` +
          `${untrackedPart(p.untracked)}${failedPart(p.failedItems)}${bad.length > 0 ? ` · okunamayan makine: ${bad.join(', ')}` : ''}`
      } else {
        again = true
      }
      await update($, sent, cur =>
        cur && cur.at === bulk.at ? { ...cur, items, checkedAt: now, ...(again ? {} : { stoppedAt: now }) } : cur,
      )
      if (gen !== pollGen) return
      if (toast) $.ui.toast(toast)
    }
  } catch (err) {
    $.ui.log(`oturum: bulk poll failed: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
  if (gen !== pollGen) return
  if (again) schedulePoll($, gen)
  else polling = false
}

const schedulePoll = ($: EngineInterface, gen: number): void => {
  try {
    pollTimer?.cancel()
    polling = true
    pollTimer = $.clock.after(POLL_MS, () => {
      pollBulk($, gen).catch(() => undefined)
    })
  } catch (err) {
    polling = false
    $.ui.log(`oturum: bulk poll not started: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
}

// Sends the handoff request to each picked row, one at a time, and says the result in a toast:
// an open session by its peer key, a closed Desktop session with send_message. A row that no
// request reaches is listed as not sent. The request is in the sent atom from its start with
// every session, so a send that is cut leaves the names of the sessions it did not reach. Then
// the pane reads the notes until they are written. A press while a request goes out sends
// nothing (a second press sent every message twice and woke the closed sessions twice; Fable
// review 2026-12-14). It never throws.
const sendBulk = async ($: EngineInterface): Promise<void> => {
  if (sending) {
    $.ui.toast('Gönderim sürüyor, bitmesini bekle')
    return
  }
  sending = true
  try {
    if ((await $.clock.now()) - lastSendEnd < SEND_GUARD_MS) {
      $.ui.toast(`Devir isteği az önce gönderildi. Yeniden göndermek için ${SEND_GUARD_MS / 1000} sn bekle.`)
      return
    }
    const groups = picksOf(await read($, picked))
    if (groups.length === 0) {
      $.ui.toast('Önce oturum seç')
      return
    }
    const built = await currentRows($)
    const picks = built ? resolvePicks(groups, built.rows) : null
    if (!picks || picks.rows.length === 0) {
      $.ui.toast(`Seçilen oturumlar listede yok (${groups.length}). Yenile'ye bas.`)
      return
    }
    // The child sessions of the picked rows get the request too.
    const desktop = (await read($, archived))?.desktop ?? []
    const family = withChildren({ desktop, byDesk: built!.byDesk }, picks.rows, built!.rows, await selfIdOf($))
    // Open sessions in ListAgents order, then closed ones in Desktop list order, then the rest.
    const peerOrder = ((await read($, peers))?.rows ?? []).map(p => p.key)
    const deskOrder = desktop.map(d => d.id)
    const rank = (r: Row): [number, number] =>
      r.peer ? [0, peerOrder.indexOf(r.peer.key)] : r.wake ? [1, deskOrder.indexOf(r.wake.id)] : [2, 0]
    const list = family.rows
      .map((r, i) => ({ r, i, k: rank(r) }))
      .sort((a, b) => a.k[0] - b.k[0] || a.k[1] - b.k[1] || a.i - b.i)
      .map(x => x.r)
    const gen = ++pollGen
    pollTimer?.cancel()
    pollTimer = undefined
    polling = false
    const startedAt = await $.clock.now()
    // The notes may be touched only when the pane read them a short time ago.
    const fresh = startedAt - ((await read($, data))?.at ?? 0) <= TOUCH_FRESH_MS
    // The ids of the picks that found the row go with it: a row found by its peer key while its
    // machine could not be read keeps its transcript id, so its note can still be followed.
    const items: OturumSent[] = list.map(r => {
      const pickIds = groups.filter(g => rowOfGroup(g, built!.rows) === r).flat()
      const kidDesk = family.deskOf.get(r)
      const ids = [...new Set([...rowIds(r), ...pickIds, ...(kidDesk ? [`desk:${kidDesk}`] : [])])]
      return { ids, title: r.title, at: startedAt, ok: false, isPending: true }
    })
    // A failed state write is logged and does not stop the sends.
    const save = async (extra: Partial<OturumBulk> = {}) => {
      try {
        await update($, sent, () => ({ at: startedAt, items: [...items], ...extra }))
      } catch (err) {
        $.ui.log(`oturum: bulk state not written: ${String(err).slice(0, 200)}`, { to: 'debug' })
      }
    }
    await save()
    for (const [i, r] of list.entries()) {
      const base = { ids: items[i]!.ids, title: r.title, at: await $.clock.now() }
      const text = (name: string) => bulkText(name, fresh && mayTouchOf(r) ? r.session!.sessionId : null)
      try {
        if (r.peer) {
          const { key, name } = r.peer
          const res = await withLimit($, SEND_LIMIT_MS, () => $.session.send({ to: key, text: text(name) }))
          items[i] = res.isDelivered
            ? { ...base, ok: true }
            : { ...base, ok: false, reason: String(res.reason ?? 'bilinmiyor').slice(0, 120) }
        } else if (r.wake) {
          // A closed Desktop session: the app starts it again for the message.
          const { id, title } = r.wake
          const res = await withLimit($, SEND_LIMIT_MS, () =>
            $.mcp.call('ccd_session_mgmt', 'send_message', { session_id: id, message: text(title) }),
          )
          const out = res.content.find(b => b.type === 'text')?.text ?? ''
          items[i] =
            !res.isError && /delivery: (delivered|queued)/.test(out)
              ? { ...base, ok: true }
              : { ...base, ok: false, reason: out.slice(0, 120) || 'bilinmiyor' }
        } else {
          const reason = r.isSelf
            ? 'paneli açan oturum, devir notunu bu oturumda iste'
            : 'ulaşılamıyor: açık değil, Desktop listesinde de yok'
          items[i] = { ...base, ok: false, reason }
        }
      } catch (err) {
        const reason = err instanceof NoAnswer ? `${err.message}, istek gitmiş olabilir` : String(err).slice(0, 120)
        items[i] = { ...base, ok: false, reason }
      }
      await save()
    }
    const okCount = items.filter(item => item.ok).length
    const failCount = items.length - okCount
    // The reads start before the last write, so the pane that this write draws says so.
    const follow = items.some(item => item.ok && isTracked(item))
    if (follow) schedulePoll($, gen)
    // The last write draws the pane: the send is over by then.
    sending = false
    lastSendEnd = await $.clock.now()
    await save(follow ? {} : { stoppedAt: lastSendEnd })
    $.ui.toast(
      `${failCount === 0 ? `${okCount} oturuma gönderildi` : `${okCount} gönderildi, ${failCount} gönderilemedi: ${failedNames(items.filter(item => !item.ok), false)}`}` +
        `${family.children > 0 ? ` (${family.children} alt oturum dahil)` : ''}${lostPart(picks.lost)}`,
    )
  } catch (err) {
    $.ui.log(`oturum: bulk send failed: ${String(err).slice(0, 200)}`, { to: 'debug' })
  } finally {
    sending = false
  }
}

// A copy of the picked rows reads the notes again first, unless the last read ended this
// recently. After a copy that did not take, a press within COPY_RETRY_MS copies at once.
const COPY_FRESH_MS = 15_000
const COPY_RETRY_MS = 60_000
// The time of the last copy of the picked rows that did not take (epoch milliseconds), or 0.
let copyFailedAt = 0

// Copies the transfer text of the picked rows. It reads the notes again first, so the text has
// the newest notes without a press on Yenile. The toast gives the count and what is missing.
// It never throws.
const copyPicked = async ($: EngineInterface, surface: string | undefined): Promise<void> => {
  try {
    const groups = picksOf(await read($, picked))
    if (groups.length === 0) {
      $.ui.toast('Önce oturum seç')
      return
    }
    const now = await $.clock.now()
    const retry = copyFailedAt > 0 && now - copyFailedAt < COPY_RETRY_MS
    if (!retry && now - lastReadEnd >= COPY_FRESH_MS) {
      $.ui.toast('Devir notları yeniden okunuyor')
      await refresh($)
    }
    const d = await read($, data)
    const built = await currentRows($)
    const picks = built ? resolvePicks(groups, built.rows) : null
    if (!d || !built || !picks || picks.rows.length === 0) {
      $.ui.toast(`Seçilen oturumlar listede yok (${groups.length})${d?.error ? `: ${d.error}` : ''}. Kopyalanmadı.`)
      return
    }
    const ctx: TransferCtx = {
      machines: d.machines,
      desktop: (await read($, archived))?.desktop ?? [],
      byDesk: built.byDesk,
    }
    const transfer = transferOf(ctx, picks.rows)
    // The notes of the child sessions that a bulk request reached count too.
    const bulk = shownBulk(await read($, sent), await $.clock.now())
    const waiting = withChildren(ctx, picks.rows, built.rows, await selfIdOf($)).rows.filter(r => {
      const item = itemOfTarget(bulk, r, built.rows)
      return !!item?.ok && isTracked(item) && writtenFor(item, built.rows) === null
    }).length
    const bad = d.machines.filter(m => !m.ok).map(m => m.name)
    const note = [
      ` (${picks.rows.length} oturum${transfer.children > 0 ? `, ${transfer.children} alt oturum` : ''})`,
      ...(waiting > 0 ? [` · ${waiting} oturumun notu henüz yazılmadı`] : []),
      lostPart(picks.lost),
      ...(bad.length > 0 ? [` · okunamayan makine: ${bad.join(', ')}`] : []),
    ].join('')
    const isCopied = await copy($, transfer.text, surface, 'Seçilenlerin bilgileri', note)
    // A press in the retry window does not move it: the next press after it reads again.
    copyFailedAt = isCopied ? 0 : retry ? copyFailedAt : await $.clock.now()
    if (!isCopied) {
      $.ui.toast(`Notlar okundu. Kopyalamak için ${COPY_RETRY_MS / 60_000} dk içinde düğmeye tekrar bas.`)
    }
  } catch (err) {
    $.ui.log(`oturum: copy of picked failed: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
}

const STATUS_TR: Record<string, string> = { idle: 'boşta', running: 'çalışıyor', busy: 'meşgul' }

// The kind of a live peer that has no session: its ListAgents type, else its section kind. An
// unknown value is shown as it is, so a peer like "dba-e2" (2026-12-05) can be traced.
const TYPE_TR: Record<string, string> = { remote_control: 'Remote Control', local: 'yerel' }
const peerKindOf = (peer: OturumPeer): string => {
  const kind = peer.type ?? peer.section
  return kind ? `tür ${TYPE_TR[kind] ?? kind}` : 'tür bilinmiyor'
}

// A tool result over the engine's MCP output limit (about 25K tokens) does not reach $.mcp.call.
// The engine answers a note in its place, isError false: "Error: result (<n> characters across
// <m> lines) exceeds maximum allowed tokens. Output has been saved to <path>.", then more lines.
// The file holds the whole result text. Seen 2026-12-14: 137 Desktop sessions were 100,798
// characters, so the archived list was never read and archived rows showed as "kapalı".
const SAVED_TO = /exceeds maximum allowed tokens\. Output has been saved to (.+?)\.?[ \t]*(?:\r?\n|$)/

// The text of a tool result: the file the engine saved a long result to, or the text itself.
const fullText = async ($: EngineInterface, text: string): Promise<string> => {
  const saved = SAVED_TO.exec(text)
  return saved ? await $.fs.read(saved[1]!) : text
}

// Reads the Desktop app's session list (include_archived) into the archived atom. A key
// "<title>\n<folder>" is kept only when every session with that title and folder is archived.
// The folder is the cwd without its worktree part, as in archiveKey.
// On any failure the atom holds an error and no keys, so nothing is hidden. It never throws.
const loadArchived = async ($: EngineInterface): Promise<void> => {
  const order = archivedOrder.begin()
  let at = 0
  let result: OturumArchived
  try {
    at = await $.clock.now()
    const res = await withLimit($, LIST_LIMIT_MS, () =>
      $.mcp.call('ccd_session_mgmt', 'list_sessions', { include_archived: true, limit: 500 }),
    )
    const text = res.content.find(b => b.type === 'text')?.text
    if (res.isError) {
      result = { at, error: `araç hata verdi: ${String(text ?? '').slice(0, 80)}`, keys: [] }
    } else {
      let list: unknown
      try {
        list = JSON.parse(await fullText($, text ?? ''))
      } catch {
        list = null
      }
      if (!Array.isArray(list)) {
        const error = SAVED_TO.test(text ?? '') ? 'uzun cevabın dosyası okunamadı' : 'cevap JSON liste değil'
        result = { at, error, keys: [] }
      } else {
        const groups = new Map<string, boolean>()
        const desktop: OturumDesktop[] = []
        for (const row of list as {
          sessionId?: unknown
          title?: unknown
          cwd?: unknown
          isArchived?: unknown
          lastActivityAt?: unknown
          startedBy?: unknown
          remoteControlActive?: unknown
        }[]) {
          if (!row || typeof row.title !== 'string' || typeof row.cwd !== 'string' || !row.title || !row.cwd) continue
          const key = `${row.title}\n${row.cwd.split(WORKTREE_MARK)[0]}`
          groups.set(key, (groups.get(key) ?? true) && row.isArchived === true)
          const last = typeof row.lastActivityAt === 'string' ? Date.parse(row.lastActivityAt) / 1000 : NaN
          if (typeof row.sessionId === 'string' && row.sessionId && Number.isFinite(last) && row.isArchived !== true) {
            desktop.push({
              id: row.sessionId,
              title: row.title,
              cwd: row.cwd,
              last,
              ...(typeof row.startedBy === 'string' && row.startedBy ? { startedBy: row.startedBy } : {}),
              ...(row.remoteControlActive === true ? { rc: true } : {}),
            })
          }
        }
        result = { at, keys: [...groups].filter(([, all]) => all).map(([key]) => key), desktop }
      }
    }
  } catch (err) {
    result = { at, error: errorText(err).slice(0, 80), keys: [] }
  }
  try {
    if (archivedOrder.isNewest(order)) await update($, archived, () => result)
  } catch (err) {
    $.ui.log(`oturum: archived not written: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
}

// The time select: keep the choice and run the script again. A value that is not an option
// changes nothing.
const pickDays = async ($: EngineInterface, value: string): Promise<void> => {
  const n = Number(value)
  if (!DAY_OPTIONS.includes(n)) return
  await update($, days, () => n)
  $.ui.toast(`Son ${n} günün oturumları yükleniyor`)
  await refresh($)
}

// The sessions.py data, the live peers and the archived list, one after the other.
// It answers the command text.
// The three loads run at the same time. None of them throws.
const refreshAll = async ($: EngineInterface): Promise<string> => {
  const [text] = await Promise.all([refresh($), loadPeers($), loadArchived($)])
  return text
}

// The key a request reaches a row by: the peer key of an open session, 'desk:<id>' of a closed
// Desktop session that can be woken, or null.
const pickKeyOf = (r: Row): string | null => (r.peer ? r.peer.key : r.wake ? `desk:${r.wake.id}` : null)

// The id of a row's transcript: 'sess:<machine>:<session id>', or null for a peer without one.
const sessKeyOf = (r: Row): string | null => (r.session ? `sess:${r.machine ?? ''}:${r.session.sessionId}` : null)

// The ids of a row: its request key, its Desktop session and its transcript. A pick holds all
// of them, so the row stays picked when one of them changes. Seen 2026-12-14: 16 sessions were
// picked and some were missing from the copy: a woken closed row got a peer key, and a picked
// peer key was dropped when a ListAgents read left the peer out.
const rowIds = (r: Row): string[] => [
  ...new Set([pickKeyOf(r), r.desk ? `desk:${r.desk.id}` : null, sessKeyOf(r)].filter((id): id is string => !!id)),
]

// The key of a row's check box: every row has one, also a row that no request reaches (its
// notes can still be copied; 2026-12-14, user request).
const boxKeyOf = (r: Row): string => pickKeyOf(r) ?? sessKeyOf(r) ?? r.title

// The level of an id in rowOfGroup: 0 transcript, 1 Desktop session, 2 peer key.
const levelOf = (id: string): number => (id.startsWith('sess:') ? 0 : id.startsWith('desk:') ? 1 : 2)

// The row that a pick or a request item finds: its ids are the ids of a row at the press. The
// transcript id counts first, then the Desktop session, then the peer key: the first level with
// a match decides. The rows that did not go on after /clear are tried before the others. At
// the Desktop level the newest row wins. Answers null when no row holds any of the ids.
// Seen in the Fable review of 2026-12-14: "any id matches" moved a pick to another row (two
// peers of one name swapped their sessions, two rows shared a Desktop session, the old and new
// row of a /clear chain). The transcript id comes first because a resumed session keeps its
// session id (Claude Code default; --fork-session makes a new one; not verified directly).
// After /clear the old row is hidden, so the pick goes on by the Desktop session.
const rowOfGroup = (ids: readonly string[], rows: readonly Row[]): Row | null => {
  const levels = [0, 1, 2].map(level => new Set(ids.filter(id => levelOf(id) === level)))
  for (const pool of [rows.filter(r => !r.isCleared), rows]) {
    for (const want of levels) {
      if (want.size === 0) continue
      let best: Row | null = null
      for (const r of pool) {
        if (!rowIds(r).some(id => want.has(id))) continue
        if (!best || (r.last ?? 0) > (best.last ?? 0)) best = r
      }
      if (best) return best
    }
  }
  return null
}

// The picks of the atom: a list of id lists. Anything else counts as no pick.
const picksOf = (value: unknown): string[][] =>
  Array.isArray(value)
    ? value.filter((g): g is string[] => Array.isArray(g) && g.every(id => typeof id === 'string') && g.length > 0)
    : []

// The picked rows in list order, and the number of picks that find no row (lost: the session
// left the list, for example out of the time window or on a machine that could not be read).
const resolvePicks = (groups: readonly (readonly string[])[], rows: readonly Row[]): { rows: Row[]; lost: number } => {
  const hit = new Set<Row>()
  let lost = 0
  for (const g of groups) {
    const r = rowOfGroup(g, rows)
    if (r) hit.add(r)
    else lost += 1
  }
  return { rows: rows.filter(r => hit.has(r)), lost }
}

// What a transfer text is built from: the machines of the refresh, the Desktop list and the
// transcript row of each Desktop session.
type TransferCtx = {
  machines: readonly OturumMachine[]
  desktop: readonly OturumDesktop[]
  byDesk: ReadonlyMap<string, DeskSession>
}

// One block of a transfer text and the blocks of its child sessions.
type TransferNode = { title: string; machine: string; folder: string; prompt: string; children: TransferNode[] }

const oneLine = (text: string): string => text.replace(/\s*\n\s*/g, ' ').trim()

// The machine name a block carries: the host name for this machine, so that the session that
// reads the text can tell its own machine; the machines.md name for an SSH machine.
const machineLabel = (machines: readonly OturumMachine[], name: string | null): string => {
  if (!name) return UNKNOWN
  if (!name.endsWith(LOCAL_SUFFIX)) return name
  return machines.find(m => m.name === name)?.host || name.slice(0, -LOCAL_SUFFIX.length)
}

// The folder a block carries: the folder the session was opened in (a worktree stays a
// worktree), or the main repo when that worktree is gone from its machine.
const blockFolder = (s: OturumSession | null, d: OturumDesktop | null): string => {
  const opened = d?.cwd || s?.startCwd || s?.cwd || ''
  if (!opened) return UNKNOWN
  const gone = s?.cwdExists === false && opened.includes(WORKTREE_MARK)
  return gone ? opened.split(WORKTREE_MARK)[0]! : opened
}

const promptLine = (handoff: OturumHandoff | null, s: OturumSession | null): string =>
  handoff ? oneLine(handoff.prompt) : `devir notu yok. Transcript: ${s?.transcript || UNKNOWN}`

// The Desktop sessions that the session `id` started. The list holds no archived session.
const childrenOf = (ctx: TransferCtx, id: string): OturumDesktop[] => ctx.desktop.filter(d => d.startedBy === id)

// The blocks of the child sessions of `parentId` at `level` (the top block is level 1). A
// session deeper than MAX_DEPTH is not written: it and the sessions under it go to dropped.
// seen holds every id of the tree and stops a loop. written holds the ids of the blocks.
const childNodes = (
  ctx: TransferCtx,
  parentId: string,
  parentMachine: string,
  level: number,
  seen: Set<string>,
  written: Set<string>,
  dropped: Set<string>,
): TransferNode[] =>
  childrenOf(ctx, parentId).flatMap(d => {
    if (seen.has(d.id)) return []
    seen.add(d.id)
    if (level > MAX_DEPTH) {
      dropped.add(d.id)
      childNodes(ctx, d.id, parentMachine, level + 1, seen, written, dropped)
      return []
    }
    written.add(d.id)
    const hit = ctx.byDesk.get(d.id) ?? null
    const machine = hit ? machineLabel(ctx.machines, hit.machine) : parentMachine
    return [
      {
        title: d.title,
        machine,
        folder: blockFolder(hit?.session ?? null, d),
        prompt: promptLine(hit?.handoff ?? null, hit?.session ?? null),
        children: childNodes(ctx, d.id, machine, level + 1, seen, written, dropped),
      },
    ]
  })

const blockLines = (node: TransferNode, indent: string): string[] => [
  `${indent}Oturum ismi: ${node.title}`,
  `${indent}Makine: ${node.machine}`,
  `${indent}Klasör: ${node.folder}`,
  `${indent}Prompt: ${node.prompt}`,
  ...(node.children.length > 0
    ? [`${indent}Alt oturumlar:`, node.children.map(c => blockLines(c, `${indent}  `).join('\n')).join('\n\n')]
    : []),
]

// True when the row's Desktop session started at least one session that is not archived.
const hasChildren = (ctx: TransferCtx, r: Row): boolean => !!r.desk && childrenOf(ctx, r.desk.id).length > 0

// The Desktop sessions that the transfer text of the row writes under it: its child sessions
// and theirs, down to MAX_DEPTH levels, in the order of the text.
const descendantsOf = (ctx: Pick<TransferCtx, 'desktop'>, r: Row): OturumDesktop[] => {
  if (!r.desk) return []
  const seen = new Set<string>([r.desk.id])
  const out: OturumDesktop[] = []
  const walk = (id: string, level: number): void => {
    if (level > MAX_DEPTH) return
    for (const d of ctx.desktop) {
      if (d.startedBy !== id || seen.has(d.id)) continue
      seen.add(d.id)
      out.push(d)
      walk(d.id, level + 1)
    }
  }
  walk(r.desk.id, 2)
  return out
}

// The rows the list draws from the rows the filters let through (listed). A row is left out
// when a drawn row of listed writes it in its transfer text: a parent at most MAX_DEPTH - 1
// levels up that is in listed and is not left out itself. So a session too deep for the text of
// a drawn row has its own row. A picked row is drawn anyway (a pick from before a refresh or a
// search); it does not leave out the rows under it. Answers the rows and the count left out.
const topRows = (
  ctx: Pick<TransferCtx, 'desktop'>,
  listed: readonly Row[],
  picked: ReadonlySet<Row>,
): { rows: Row[]; children: number } => {
  const byId = new Map(ctx.desktop.map(d => [d.id, d] as const))
  const listedIds = new Set(listed.flatMap(r => (r.desk ? [r.desk.id] : [])))
  const memo = new Map<string, boolean>()
  // A session is started after the one that started it, so startedBy should have no loop. On a
  // broken list the walk stops where it comes back to a session it is on: a loop does not leave
  // out every row of it (Fable review 2026-12-18).
  const visiting = new Set<string>()
  const isUnder = (id: string): boolean => {
    const known = memo.get(id)
    if (known !== undefined) return known
    visiting.add(id)
    let under = false
    let up = byId.get(id)?.startedBy
    for (let level = 2; level <= MAX_DEPTH && up && !visiting.has(up); level++) {
      if (listedIds.has(up) && !isUnder(up)) {
        under = true
        break
      }
      up = byId.get(up)?.startedBy
    }
    visiting.delete(id)
    memo.set(id, under)
    return under
  }
  const rows = listed.filter(r => !r.desk || picked.has(r) || !isUnder(r.desk.id))
  return { rows, children: listed.length - rows.length }
}

// A row for a child session that the list has no row for (closed, without a note): its Desktop
// session, and its transcript when a transcript row matches it. A request wakes it, like a
// closed row. The session that draws the pane is not woken (a guard: that session has a row,
// and withChildren takes the row).
const deskOnlyRow = (ctx: Pick<TransferCtx, 'byDesk'>, d: OturumDesktop, selfId: string | null): Row => {
  const hit = ctx.byDesk.get(d.id) ?? null
  const isSelf = !!selfId && hit?.session.sessionId === selfId
  return {
    machine: hit?.machine ?? null,
    session: hit?.session ?? null,
    handoff: hit?.handoff ?? null,
    peer: null,
    title: d.title,
    account: hit?.session.account ?? null,
    last: hit ? (hit.session.lastRecord ?? hit.session.lastActivity ?? 0) : null,
    isArchived: false,
    isCleared: false,
    isStale: false,
    isSelf,
    isOffline: false,
    handoffFromClear: !!hit && !hit.session.handoff && !!hit.handoff,
    desk: d,
    wake: isSelf ? null : d,
  }
}

// An open row without a Desktop session that can be the Desktop session d: its transcript did
// not match d, it is a peer without a transcript (its machine could not be read), or it is the
// session that draws the pane. Same title, and the same folder when the row has a transcript.
// A transcript whose process names its Desktop session is not d (desktopOf: that session is not
// in the list). A row in `taken` already stands for another Desktop session.
// Fable review 2026-12-18: without it such a child session got the request twice (by its peer
// key and by send_message), and the session that draws the pane could get one.
const openRowOf = (d: OturumDesktop, rows: readonly Row[], taken: ReadonlySet<Row>): Row | undefined =>
  rows.find(
    r =>
      !taken.has(r) &&
      !r.desk &&
      (!!r.peer || r.isSelf) &&
      !r.session?.live?.host &&
      r.title === d.title &&
      (!r.session || folderOf(r.session) === d.cwd.split(WORKTREE_MARK)[0]),
  )

// The rows a bulk request goes to: the picked rows, then the child sessions that their transfer
// texts write (2026-12-17, user request: no need to pick the child sessions). A child session is
// its row when the list has one (openRowOf too), else a deskOnlyRow. A child session without a
// row where the user typed nothing gets no request: it has nothing to write a note about (as in
// buildRows). Each Desktop session is in the list once. Answers the rows, the number of child
// sessions among them, and the Desktop session of each child row (a request item holds it, so
// the line under the parent row counts it also when the row has no Desktop session of its own).
const withChildren = (
  ctx: Pick<TransferCtx, 'desktop' | 'byDesk'>,
  picks: readonly Row[],
  rows: readonly Row[],
  selfId: string | null,
): { rows: Row[]; children: number; deskOf: Map<Row, string> } => {
  const out = [...picks]
  const deskOf = new Map<Row, string>()
  const taken = new Set<Row>()
  const desks = new Set(picks.flatMap(r => (r.desk ? [r.desk.id] : [])))
  let children = 0
  for (const p of picks) {
    for (const d of descendantsOf(ctx, p)) {
      if (desks.has(d.id)) continue
      desks.add(d.id)
      const found = rowOfGroup([`desk:${d.id}`], rows) ?? openRowOf(d, rows, taken)
      if (found) taken.add(found)
      const hit = ctx.byDesk.get(d.id)
      if (!found && hit && !hit.handoff && hit.session.hasPrompt === false) continue
      const row = found ?? deskOnlyRow(ctx, d, selfId)
      // A picked row that is this child session too: its item holds the Desktop session as well.
      deskOf.set(row, d.id)
      if (out.includes(row)) continue
      out.push(row)
      children += 1
    }
  }
  return { rows: out, children, deskOf }
}

// The item of the bulk request for a row of withChildren: the item whose row it is, or for a
// deskOnlyRow the item that holds its Desktop session.
const itemOfTarget = (bulk: OturumBulk | null, r: Row, rows: readonly Row[]): OturumSent | undefined =>
  rows.includes(r)
    ? sentItemOf(bulk, r, rows)
    : r.desk
      ? bulk?.items.find(item => item.ids.includes(`desk:${r.desk!.id}`))
      : undefined

// The line under a parent row about the request items of its child sessions, or null.
const childSendLine = (bulk: OturumBulk | null, kids: readonly OturumDesktop[], rows: readonly Row[]): string | null => {
  const keys = new Set(kids.map(d => `desk:${d.id}`))
  const items = (bulk?.items ?? []).filter(item => item.ids.some(id => keys.has(id)))
  if (items.length === 0) return null
  const sentItems = items.filter(item => item.ok)
  const tracked = sentItems.filter(isTracked)
  const written = tracked.filter(item => writtenFor(item, rows) !== null).length
  const pending = items.filter(item => item.isPending).length
  return (
    `alt oturumlara devir isteği: ${sentItems.length} gönderildi · ${written}/${tracked.length} not yazıldı` +
    `${untrackedPart(sentItems.length - tracked.length)}${failedCountPart(items.length - sentItems.length - pending)}${pendingPart(pending)}`
  )
}

// The transfer text of some rows (transferText) and the number of child session blocks in it
// that are not picked rows themselves.
const transferOf = (ctx: TransferCtx, rows: readonly Row[]): { text: string; children: number } => {
  const tops = rows.map(r => {
    const seen = new Set<string>(r.desk ? [r.desk.id] : [])
    const written = new Set<string>()
    const dropped = new Set<string>()
    const machine = machineLabel(ctx.machines, r.machine)
    const node: TransferNode = {
      title: r.title,
      machine,
      folder: blockFolder(r.session, r.desk),
      prompt: promptLine(r.handoff, r.session),
      children: r.desk ? childNodes(ctx, r.desk.id, machine, 2, seen, written, dropped) : [],
    }
    return { r, node, written, dropped }
  })
  const kept = tops.filter(t => !t.r.desk || !tops.some(o => o !== t && o.written.has(t.r.desk!.id)))
  // A dropped session counts once, and not when the text writes it in another place.
  const shown = new Set(kept.flatMap(t => [...t.written, ...(t.r.desk ? [t.r.desk.id] : [])]))
  const dropped = new Set(kept.flatMap(t => [...t.dropped]).filter(id => !shown.has(id))).size
  const pickedDesks = new Set(rows.flatMap(r => (r.desk ? [r.desk.id] : [])))
  const children = new Set(kept.flatMap(t => [...t.written]).filter(id => !pickedDesks.has(id))).size
  const text = [
    TRANSFER_HEAD,
    ...kept.map(t => blockLines(t.node, '').join('\n')),
    ...(dropped > 0 ? [`yazılmayan ${dropped} oturum (${MAX_DEPTH} seviyeden derin)`] : []),
  ].join('\n\n')
  return { text, children }
}

// The transfer text of some rows: the marker line, then one top block per row with its child
// sessions. A row that is written in the tree of another row is written only in that tree. A
// row deeper than MAX_DEPTH under another row is its own top block.
const transferText = (ctx: TransferCtx, rows: readonly Row[]): string => transferOf(ctx, rows).text

// ---------------------------------------------------------------- title lock

// Since Claude app 19.39161.0 (2026-12-18) the Desktop app gives a session a new title after a
// /clear, made from the first message after it, when the source of the title is 'auto' or unset.
// It keeps a title the user typed ('user') and one set with set_session_title ('tool'). So the
// mod writes an auto title back, unchanged: its source becomes 'tool' and a /clear keeps it. The
// user can still rename the session. A title of another source is never written: on a user
// title, set_session_title asks the user first. Not checked: how the label shows an unset
// source. A title without the auto mark is not written.
const SESSIONS_MCP = 'ccd_session_mgmt'
// get_session names the source in its label: '"<title>" (auto-generated title), folder ...'.
const AUTO_TITLE = '(auto-generated title)'
// The app names a session a few seconds after a message (seen 2026-12-18: 3-4 s).
const TITLE_CHECK_MS = 20_000
// A new session first gets a passing auto title, then its real one: the main logs of 2026-12-05,
// 2026-12-11 and 2026-12-14 show two auto titles 2-3 s apart. So in a session younger than
// TITLE_NEW_MS (by createdAt) an auto title is written only after looks at least
// TITLE_STABLE_MS apart saw it. An older session's title is written at the first look: the
// Desktop app starts a new CLI on /clear, so the first look after a /clear is the first look of
// this module. createdAt is an ISO time that a /clear does not change (seen 2026-12-18: a session
// cleared that day still had its 2026-11-10 createdAt).
const TITLE_NEW_MS = 10 * 60_000
const TITLE_STABLE_MS = 10_000
// After TITLE_MAX_FAILURES failed looks in a row the mod waits TITLE_PAUSE_MS. A session with no
// Desktop app behind it (a terminal, claude -p) has no such server. An SSH session loses it
// while the Mac sleeps.
const TITLE_MAX_FAILURES = 3
const TITLE_PAUSE_MS = 30 * 60_000
// A look that has not ended after this long is a failed look: it no longer holds back the next
// one, and when it ends late it changes nothing.
const TITLE_STUCK_MS = 2 * 60_000
// After this many refused renames in all, the mod stops writing.
const TITLE_MAX_REFUSALS = 6
// After this many writes that the app did not keep, the mod stops writing.
const TITLE_MAX_WRITES = 3

// True once the title is not auto (the app keeps it), or after TITLE_MAX_WRITES writes or
// TITLE_MAX_REFUSALS refusals: no more looks until a reload starts the module again.
let titleDone = false
// No look starts before this time (ms): the pause after failed looks.
let titlePausedUntil = 0
let titleRefusals = 0
// The number of the running look, 0 when none runs.
let titleRun = 0
let titleRuns = 0
let titleFailures = 0
let titleWrites = 0
// The auto title of the last look and when a look first saw it.
let titleSeen: { name: string; at: number } | undefined
// The pending look; a new one replaces it.
let titleTimer: Timer | undefined

// Whether the label marks the title as made by the app. The title is quoted at the start of
// the label, raw or as JSON (not checked which, for a title with a quote mark).
const isAutoTitle = (name: string, label: string): boolean =>
  label.startsWith(`"${name}" ${AUTO_TITLE}`) || label.startsWith(`${JSON.stringify(name)} ${AUTO_TITLE}`)

// One look: reads this session and, when the app made its title, sets the same title again.
// The next look checks that the app kept it. It never throws.
const lockTitle = async ($: EngineInterface): Promise<void> => {
  if (titleDone || titleRun !== 0) return
  const run = ++titleRuns
  titleRun = run
  let stuck: Timer | undefined
  let outcome: 'wait' | 'done' | 'failed' = 'wait'
  let why = ''
  try {
    if ((await $.clock.now()) < titlePausedUntil) {
      titleRun = 0
      return
    }
    stuck = $.clock.after(TITLE_STUCK_MS, () => {
      if (titleRun !== run) return
      titleRun = 0
      titleFailed($, 'get_session or set_session_title gave no answer in 2 min').catch(() => undefined)
    })
    const got = await $.mcp.call(SESSIONS_MCP, 'get_session', { session_id: 'self' })
    // A look given up as stuck changes nothing.
    if (titleRun !== run) return
    const text = String(got.content.find(b => b.type === 'text')?.text ?? '')
    let info: unknown = null
    try {
      info = JSON.parse(text)
    } catch {
      info = null
    }
    const s = (info && typeof info === 'object' ? info : {}) as {
      sessionId?: unknown
      title?: unknown
      label?: unknown
      createdAt?: unknown
    }
    if (got.isError || typeof s.sessionId !== 'string') {
      outcome = 'failed'
      why = `get_session gave no session: ${text}`
    } else {
      const name = typeof s.title === 'string' ? s.title : ''
      const label = typeof s.label === 'string' ? s.label : ''
      if (!name.trim()) {
        // No title yet: look again after the next message.
        outcome = 'wait'
      } else if (!isAutoTitle(name, label)) {
        outcome = 'done'
        $.ui.log(`oturum: title not auto, left as it is: ${label.slice(0, 120)}`, { to: 'debug' })
      } else {
        const now = await $.clock.now()
        const created = typeof s.createdAt === 'string' ? Date.parse(s.createdAt) : NaN
        if (!Number.isFinite(created)) {
          $.ui.log(`oturum: title lock: no createdAt, the session counts as new: ${String(s.createdAt)}`, { to: 'debug' })
        }
        const isNew = !Number.isFinite(created) || now - created < TITLE_NEW_MS
        const first = titleSeen?.name === name ? titleSeen.at : now
        titleSeen = { name, at: first }
        if (isNew && now - first < TITLE_STABLE_MS) {
          outcome = 'wait'
        } else {
          const set = await $.mcp.call(SESSIONS_MCP, 'set_session_title', { session_id: 'self', title: name })
          if (set.isError) {
            titleRefusals += 1
            outcome = titleRefusals >= TITLE_MAX_REFUSALS ? 'done' : 'failed'
            why = `set_session_title failed: ${String(set.content.find(b => b.type === 'text')?.text ?? '')}`
            if (outcome === 'done') $.ui.log(`oturum: title lock stopped: ${why.slice(0, 200)}`, { to: 'debug' })
          } else {
            titleWrites += 1
            outcome = titleWrites >= TITLE_MAX_WRITES ? 'done' : 'wait'
            $.ui.log(`oturum: title locked (${titleWrites}): ${name.slice(0, 120)}`, { to: 'debug' })
          }
        }
      }
    }
  } catch (err) {
    outcome = 'failed'
    why = String(err)
  }
  stuck?.cancel()
  // A look given up as stuck leaves the state to the looks after it.
  if (titleRun !== run) return
  titleRun = 0
  if (outcome === 'done') {
    titleDone = true
  } else if (outcome === 'wait') {
    titleFailures = 0
  } else {
    await titleFailed($, why)
  }
}

// Counts one failed look and logs it. After TITLE_MAX_FAILURES in a row no look starts for
// TITLE_PAUSE_MS. It never throws.
const titleFailed = async ($: EngineInterface, why: string): Promise<void> => {
  titleFailures += 1
  try {
    $.ui.log(`oturum: title lock: ${why.slice(0, 200)}`, { to: 'debug' })
    if (titleFailures >= TITLE_MAX_FAILURES) {
      titleFailures = 0
      titlePausedUntil = (await $.clock.now()) + TITLE_PAUSE_MS
    }
  } catch {
    // Nothing to do: the next look tries again.
  }
}

// Looks at the title after ms, in place of a pending look. A look never holds up a turn: a
// Desktop app that does not answer (a sleeping Mac behind an SSH session) must not block it.
const lockTitleSoon = ($: EngineInterface, ms: number): void => {
  if (titleDone) return
  try {
    titleTimer?.cancel()
    titleTimer = $.clock.after(ms, () => {
      titleTimer = undefined
      lockTitle($).catch(() => undefined)
    })
  } catch (err) {
    $.ui.log(`oturum: title lock not started: ${String(err).slice(0, 200)}`, { to: 'debug' })
  }
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    try {
      await $.command.register({
        name: 'oturum',
        description: 'Claude oturumları, son devir notları ve içerik araması (yerel ve SSH)',
      })
    } catch (err) {
      $.ui.log(`oturum: command not registered: ${String(err).slice(0, 200)}`, { to: 'debug' })
    }
    // Title lock: the Desktop app starts a new process on /clear, so this look can come before
    // the app names the session from the first message after the /clear.
    lockTitleSoon($, 0)
    return next(e)
  })

  // Title lock: a main turn looks at its start, and again TITLE_CHECK_MS after its end, when the
  // app has named a new session. The turns of a subagent do not count. The looks stop once the
  // app keeps the title.
  on('turn.start', ($, e, next) => {
    if (e.agentId === undefined) lockTitleSoon($, 0)
    return next(e)
  })

  on('turn.complete', ($, e, next) => {
    if (e.agentId === undefined) lockTitleSoon($, TITLE_CHECK_MS)
    return next(e)
  })

  on('command.run', { command: 'oturum' }, async ($, e) => {
    const asked = /^ara(?:\s+([\s\S]*))?$/.exec(String(e.args ?? '').trim())
    const query = (asked?.[1] ?? '').trim()
    const text = !asked ? await refreshAll($) : query ? await runSearch($, query) : SEARCH_IN_PANE
    try {
      await $.ui.open({ id: PANE, title: TITLE })
    } catch (err) {
      $.ui.log(`oturum: pane not opened: ${String(err).slice(0, 200)}`, { to: 'debug' })
    }
    return { text }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button, Input, Select } = $.ui.resolve(e)
    const d = await read($, data)
    const sr = (await read($, search)) ?? null

    const searchBox = (
      <Input
        key="search"
        value={sr?.query ?? ''}
        placeholder="İçerikte ara: notlar, memory, transcript (bütün makineler)"
        onSubmit={v => runSearch($, v).then(() => undefined)}
      />
    )
    const hitCard = (hit: OturumHit, i: number) => {
      const id = hitKey(hit)
      const handoff = hit.handoff
      const folder = hit.folder
      const path = hit.path
      return [
        <Text bold>{`${i + 1}) ${hit.title || (hit.sessionId ?? '').slice(0, 8) || 'adsız'}`}</Text>,
        <Text dimColor size="caption">{hitCaption(hit)}</Text>,
        ...(hit.excerpt ? [<Text>{hit.excerpt}</Text>] : []),
        <Box flexDirection="row" gap={1}>
          {!!handoff && (
            <Button key={`hit:prompt:${id}`} onPress={press => copy($, handoff.prompt, press.surface, 'Prompt')}>
              Prompt'u kopyala
            </Button>
          )}
          {!!folder && (
            <Button key={`hit:folder:${id}`} onPress={press => copy($, folder, press.surface, 'Klasör')}>
              Klasörü kopyala
            </Button>
          )}
          {hit.kind === 'memory' && !!path && (
            <Button key={`hit:path:${id}`} onPress={press => copy($, path, press.surface, 'Yol')}>
              Yolu kopyala
            </Button>
          )}
        </Box>,
      ]
    }
    const unreadable = (sr?.machines ?? []).reduce((n, m) => n + (m.unreadable ?? 0), 0)
    const searchPart = !sr
      ? []
      : sr.running
        ? [<Text dimColor>{`Aranıyor: ${sr.query}…`}</Text>]
        : [
            <Box flexDirection="row" gap={1} alignItems="center">
              <Text bold>{searchHead(sr)}</Text>
              <Button key="search:close" onPress={() => update($, search, () => null).then(() => undefined)}>
                Aramayı kapat
              </Button>
            </Box>,
            ...(sr.error ? [<Text>{`Hata: ${sr.error}`}</Text>] : []),
            ...sr.results.flatMap(hitCard),
            ...sr.machines
              .filter(m => !m.ok)
              .map(m => <Text>{`Hata: ${m.name}: ${m.error ?? 'bilinmiyor'}`}</Text>),
            ...(unreadable > 0 ? [<Text dimColor size="caption">{`okunamayan ${unreadable} dosya`}</Text>] : []),
          ]

    if (!d) {
      return (
        <Box flexDirection="column" gap={1}>
          <Button key="refresh" variant="primary" onPress={() => refreshAll($).then(() => undefined)}>
            Yenile
          </Button>
          <Text dimColor>Henüz veri yok. Yenile'ye bas veya /oturum çalıştır.</Text>
          {searchBox}
          {searchPart}
        </Box>
      )
    }

    const q = (await read($, query)) ?? ''
    const accPick = (await read($, account)) ?? CURRENT
    const mach = (await read($, machine)) ?? ALL
    const order = (await read($, sort)) ?? SORT_NEW
    const dayN = await daysOf($)

    const pe = (await read($, peers)) ?? null
    const groups = picksOf(await read($, picked))
    const nowMs = await $.clock.now()
    const bulk = shownBulk(await read($, sent), nowMs)
    const arch = (await read($, archived)) ?? null
    const showAll = (await read($, showArchived)) ?? false
    const showClr = (await read($, showCleared)) ?? false
    const showOld = (await read($, showStale)) ?? false
    // The session that draws the pane: ListAgents does not list it.
    const selfId = await selfIdOf($)
    const currentAcc = currentAccountOf(d, selfId)
    const acc = accPick === CURRENT ? (currentAcc ?? ALL) : accPick
    const built = buildRows(d, pe, new Set(arch?.keys ?? []), showAll, showClr, arch?.desktop ?? [], selfId, currentAcc)
    const ctx: TransferCtx = { machines: d.machines, desktop: arch?.desktop ?? [], byDesk: built.byDesk }
    // The count is of rows, as the copy and the send take rows: a pick that finds no row does
    // not count; a line under the buttons counts those.
    const picks = resolvePicks(groups, built.rows)
    const pickedSet = new Set(picks.rows)
    const n = picks.rows.length
    // The child sessions that the send and the copy take with the picked rows.
    const sendKids = withChildren(ctx, picks.rows, built.rows, selfId).children
    const copyKids = n > 0 ? transferOf(ctx, picks.rows).children : 0
    // An old copy is hidden unless the toggle is on (2026-12-18, user request: "niye ihtiyacım
    // olsun onlara?"). A picked row stays drawn, so its box can be cleared. The footer counts
    // the hidden ones: a wrong mark would otherwise hide a row without a trace. An old copy also
    // stays drawn while the account or machine filter leaves its newer copy out: the session
    // would be in no row then (a session moved to the other login, seen from the old one).
    const inFilter = new Map<string, number>()
    for (const r of view(built.rows, '', acc, mach, order, accPick === CURRENT)) {
      if (!r.session) continue
      const key = archiveKey(r.session)
      inFilter.set(key, Math.max(inFilter.get(key) ?? 0, r.last ?? 0))
    }
    const hasNewer = (r: Row): boolean => {
      const newest = r.session ? inFilter.get(archiveKey(r.session)) : undefined
      return newest === undefined || newest > (r.last ?? 0)
    }
    const unstale = showOld ? built.rows : built.rows.filter(r => !r.isStale || pickedSet.has(r) || !hasNewer(r))
    const staleHidden = built.rows.length - unstale.length
    // A child session whose parent row is drawn has no row of its own.
    const listed = view(unstale, q, acc, mach, order, accPick === CURRENT)
    const tops = topRows(ctx, listed, pickedSet)
    const shown = tops.rows
    const liveShown = shown.filter(r => r.peer)
    // What "Tümünü seç" picks: the open drawn rows, and the open rows left out under a parent row
    // that is not open. A request to an open drawn row reaches the child sessions under it, so
    // those need no pick (Fable review 2026-12-18: a closed parent hid its open child sessions
    // from "Tümünü seç").
    const reached = new Set(liveShown.flatMap(r => descendantsOf(ctx, r).map(d => d.id)))
    const allOpen = [
      ...liveShown,
      ...listed.filter(r => r.peer && !shown.includes(r) && !!r.desk && !reached.has(r.desk.id)),
    ]
    const progress = bulk ? progressOf(bulk, built.rows) : null
    // The item of each row, found once per draw (the first item of a row wins).
    const itemOfRow = new Map<Row, OturumSent>()
    for (const item of bulk?.items ?? []) {
      const r = rowOfGroup(item.ids, built.rows)
      if (r && !itemOfRow.has(r)) itemOfRow.set(r, item)
    }
    // Bot sessions (Agent SDK, claude -p): sessions.py leaves them out and only counts them.
    const bots = d.machines.reduce((sum, m) => sum + (m.botsHidden ?? 0), 0)

    // One flat column: a nested Box per session drew a second line in the desktop app.
    const cards = shown.flatMap((r, i) => {
      const s = r.session
      const ho = r.handoff
      const peer = r.peer
      const boxKey = boxKeyOf(r)
      const ids = rowIds(r)
      const isOn = pickedSet.has(r)
      const sendInfo = itemOfRow.get(r)
      const sendAt = sendInfo ? trTime(sendInfo.at / 1000).slice(11) : ''
      const wroteAt = sendInfo?.ok ? writtenFor(sendInfo, built.rows) : null
      const gap = ho && r.last !== null ? r.last - ho.writtenAt : 0
      const id = String(s?.sessionId ?? peer?.key ?? i)
      const durum = peer
        ? (STATUS_TR[peer.status] ?? peer.status)
        : r.isSelf
          ? 'bu oturum'
          : r.isOffline
          ? "bağlantı yok (Yenile'yi dene)"
          : r.isArchived
          ? 'arşivlendi'
          : r.isCleared
            ? '/clear öncesi'
            : r.isStale
              ? 'eski kopya'
              : 'kapalı'
      const head = `${i + 1}. ${r.title}`
      const kids = descendantsOf(ctx, r)
      const kidPart = kids.length > 0 ? ` · ${kids.length} alt oturum` : ''
      const kidLine = childSendLine(bulk, kids, built.rows)
      const caption = s
        ? `${r.machine || 'makine bilinmiyor'} · ${r.account || NO_ACCOUNT_LABEL} · son hareket ${trTime(r.last ?? 0)} · ${durum}${kidPart}${r.rcName ? ` · Remote Control adı farklı: ${r.rcName}` : ''}`
        : `${peer ? `${peerKindOf(peer)} · ${peer.ref ? `ref ${peer.ref} · ` : ''}` : ''}${peer ? 'kaydı bulunamadı, ad eşleşmedi' : 'son hareket bilinmiyor'} · ${durum}${kidPart}`
      return [
        // A blank line between cards, no separator line (easier on the eyes).
        ...(i > 0 ? [<Text>{' '}</Text>] : []),
        <Button
          key={`pick:${boxKey}`}
          onPress={() =>
            update($, picked, cur => {
              const list = picksOf(cur)
              // Off removes every pick that finds this row, so none of them picks it again when
              // an id comes back (a peer missing from one read). On adds the row's ids now.
              const finds = (g: string[]) => rowOfGroup(g, built.rows) === r
              // A second press before the pane draws again adds no second pick.
              return isOn ? list.filter(g => !finds(g)) : list.some(finds) ? list : [...list, ids]
            }).then(() => undefined)
          }
        >
          {`${isOn ? '☑' : '☐'} ${head}`}
        </Button>,
        <Text dimColor size="caption">{caption}</Text>,
        // The Desktop sessions this peer row may be, when no name and no elimination paired it.
        ...(r.candidates ?? []).map(c => <Text dimColor size="caption">{candidateLine(c)}</Text>),
        ...(s && folderOf(s) ? [<Text>{`Klasör: ${folderOf(s)}`}</Text>] : []),
        ...(ho
          ? [<Text dimColor size="caption">{`devir notu ${trTime(ho.writtenAt)}${r.handoffFromClear ? ' (/clear öncesi)' : ''}`}</Text>]
          : s
            ? [<Text dimColor size="caption">devir notu yok</Text>]
            : []),
        ...(r.handoffFromClear
          ? [
              <Text>
                {`⚠ not /clear öncesinden, güncel değil${gap > STALE_GAP_S ? ` (nottan sonra ${duration(gap)} daha çalıştı)` : ''}`}
              </Text>,
            ]
          : gap > STALE_GAP_S
            ? [<Text>{`⚠ nottan sonra ${duration(gap)} daha çalıştı`}</Text>]
            : []),
        ...(ho && !ho.detail?.exists ? [<Text>⚠ detay notu yok</Text>] : []),
        ...(sendInfo
          ? [
              <Text dimColor size="caption">
                {sendInfo.isPending
                  ? 'devir isteği sırada'
                  : !sendInfo.ok
                  ? `gönderilemedi: ${sendInfo.reason ?? 'bilinmiyor'}`
                  : wroteAt !== null
                    ? `devir isteği gönderildi ${sendAt} TR · not yazıldı ${trTime(wroteAt).slice(11)} TR`
                    : !isTracked(sendInfo)
                      ? `devir isteği gönderildi ${sendAt} TR · not izlenemiyor`
                      : !!bulk && nowMs - bulk.at >= POLL_LIMIT_MS
                        ? `devir isteği gönderildi ${sendAt} TR · ${POLL_LIMIT_MS / 60_000} dk içinde not yazılmadı`
                        : `devir isteği gönderildi ${sendAt} TR · not bekleniyor`}
              </Text>,
            ]
          : []),
        ...(kidLine ? [<Text dimColor size="caption">{kidLine}</Text>] : []),
        ...(ho && s
          ? [
              <Box flexDirection="row" gap={1}>
                <Button
                  key={`prompt:${id}`}
                  onPress={press =>
                    hasChildren(ctx, r)
                      ? copy($, transferText(ctx, [r]), press.surface, 'Taşıma metni')
                      : copy($, ho.prompt, press.surface, 'Prompt')
                  }
                >
                  Prompt'u kopyala
                </Button>
                {!!folderOf(s) && (
                  <Button key={`folder:${id}`} onPress={press => copy($, folderOf(s), press.surface, 'Klasör')}>
                    Klasörü kopyala
                  </Button>
                )}
              </Box>,
            ]
          : []),
      ]
    })

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="row" gap={1} alignItems="center">
          <Text dimColor>{`Son yenileme ${trTime(d.at / 1000)} TR`}</Text>
          <Button key="refresh" variant="primary" onPress={() => refreshAll($).then(() => undefined)}>
            Yenile
          </Button>
        </Box>
        {(d.usage ?? []).map(u => (
          <Text dimColor size="caption">{usageLine(u, d.at / 1000)}</Text>
        ))}
        <Box flexDirection="column">
          {!!pe?.error && <Text>{pe.error}</Text>}
          <Box flexDirection="row" gap={1} flexWrap="wrap">
            <Button
              key="send"
              onPress={() => sendBulk($)}
              {...(n > 0 ? { variant: 'primary' as const } : { dimColor: true })}
            >
              {`Seçilenler için devir notu yazdır (${n}${sendKids > 0 ? ` + ${sendKids} alt oturum` : ''})`}
            </Button>
            <Button key="all" onPress={() => update($, picked, () => allOpen.map(rowIds)).then(() => undefined)}>
              Tümünü seç
            </Button>
            <Button key="clear" onPress={() => update($, picked, () => []).then(() => undefined)}>
              Seçimi temizle
            </Button>
            <Button
              key="copy-picked"
              onPress={press => copyPicked($, press.surface)}
              {...(n > 0 ? {} : { dimColor: true })}
            >
              {`Seçilenlerin bilgilerini kopyala (${n}${copyKids > 0 ? ` + ${copyKids} alt oturum` : ''})`}
            </Button>
          </Box>
          {picks.lost > 0 && (
            <Text dimColor size="caption">{`${picks.lost} seçili oturum listede yok. Yenile'ye bas veya seçimi temizle.`}</Text>
          )}
          {!!bulk && !!progress && bulk.items.length > 0 && (
            <Text>
              {progress.sent === 0
                ? sending
                  ? 'Devir isteği gönderiliyor'
                  : `Devir isteği hiçbir oturuma gönderilemedi (${progress.failed}): ${failedNames(progress.failedItems, true)}`
                : progress.tracked === 0
                  ? `Devir isteği ${progress.sent} oturuma gönderildi, notları izlenemiyor${failedPart(progress.failedItems)}`
                  : progress.waiting === 0
                    ? `Devir notu yazdırma bitti: ${progress.written}/${progress.tracked} yazıldı${untrackedPart(progress.untracked)}${failedPart(progress.failedItems)}`
                    : nowMs - bulk.at >= POLL_LIMIT_MS
                      ? `Devir notu yazdırma bitti: ${progress.written}/${progress.tracked} yazıldı, ${progress.waiting} oturum ${POLL_LIMIT_MS / 60_000} dk içinde yazmadı${untrackedPart(progress.untracked)}${failedPart(progress.failedItems)}`
                      : `Devir notu yazdırma sürüyor: ${progress.written}/${progress.tracked} yazıldı${untrackedPart(progress.untracked)}${failedPart(progress.failedItems)}${pendingPart(progress.pending)}${sending ? '. Gönderim sürüyor.' : polling && !bulk.stoppedAt ? `. Panel notları ${POLL_MS / 1000} sn'de bir okuyor.` : ". Notları okumak için Yenile'ye bas."}`}
            </Text>
          )}
          <Text dimColor size="caption">
            Her satırda kutu var. Devir isteği açık oturumlara ve Desktop listesindeki kapalı veya bağlantısı olmayan oturumlara gider. Kapalı oturum uyanır ve bir tur çalışır. Başka satıra istek gitmez, bilgileri yine kopyalanır. Kopyala düğmesi notları önce yeniden okur. Ana oturumu listede olan alt oturum ayrı satırda çıkmaz. Ana oturuma giden istek ve kopya alt oturumları da kapsar.
          </Text>
        </Box>
        <Input
          key="q"
          value={q}
          placeholder="Ara: oturum adı, yol veya hesap"
          onSubmit={v => update($, query, () => v).then(() => undefined)}
        />
        {searchBox}
        {searchPart}
        <Box flexDirection="row" gap={1} flexWrap="wrap">
          <Select
            key="days"
            label="Zaman"
            options={DAYS_SELECT}
            value={String(dayN)}
            onSelect={v => pickDays($, v)}
          />
          <Select
            key="account"
            label="Hesap"
            options={accountOptions(d, currentAcc)}
            value={accPick}
            onSelect={v => update($, account, () => v).then(() => undefined)}
          />
          <Select
            key="machine"
            label="Makine"
            options={machineOptions(d)}
            value={mach}
            onSelect={v => update($, machine, () => v).then(() => undefined)}
          />
          <Select
            key="sort"
            label="Sıralama"
            options={SORT_OPTIONS}
            value={order}
            onSelect={v => update($, sort, () => v).then(() => undefined)}
          />
          <Button key="archived:toggle" onPress={() => update($, showArchived, v => !v).then(() => undefined)}>
            {`${showAll ? '☑' : '☐'} Arşivlenenleri göster`}
          </Button>
          <Button key="cleared:toggle" onPress={() => update($, showCleared, v => !v).then(() => undefined)}>
            {`${showClr ? '☑' : '☐'} /clear öncesini göster`}
          </Button>
          <Button key="stale:toggle" onPress={() => update($, showStale, v => !v).then(() => undefined)}>
            {`${showOld ? '☑' : '☐'} Eski kopyaları göster`}
          </Button>
        </Box>
        {!!arch?.error && (
          <Text dimColor size="caption">{`Arşiv listesi okunamadı: ${arch.error}. Arşivlenenler de görünüyor. Kopyalanan metinde alt oturumlar yok.`}</Text>
        )}
        {!!d.error && <Text>{`Hata: ${d.error}`}</Text>}
        <Box flexDirection="column">
          {cards}
        </Box>
        <Text dimColor size="caption">{`Son ${d.days ?? dayN} gün · Gösterilen: ${shown.length} oturum · açık ${liveShown.length} · devir notu olmayan kapalı ${built.hidden} oturum gösterilmedi${tops.children > 0 ? ` · ana oturumu listede olan alt oturum ${tops.children} gizli` : ''}${built.archivedHidden > 0 && !showAll ? ` · arşivlenen ${built.archivedHidden} gizli` : ''}${built.clearedHidden > 0 && !showClr ? ` · /clear öncesi ${built.clearedHidden} gizli` : ''}${staleHidden > 0 ? ` · eski kopya ${staleHidden} gizli` : ''}${built.emptyHidden > 0 ? ` · geçmişi olmayan açık ${built.emptyHidden} gizli` : ''}${bots > 0 ? ` · bot ${bots} gizli` : ''}`}</Text>
        {d.machines
          .filter(m => !m.ok)
          .map(m => (
            <Text>{`Hata: ${m.name}: ${m.error ?? 'bilinmiyor'}`}</Text>
          ))}
        {d.notes.map(note => (
          <Text dimColor size="caption">{`Not: ${note}`}</Text>
        ))}
      </Box>
    )
  })
}
