// Contract of the oturum mod: the shape of what bin/sessions.py --all --json prints, and the
// session state the pane draws from. Times in session and handoff fields are epoch seconds;
// OturumData.at is epoch milliseconds (the engine clock).

export type OturumFile = { path: string; exists: boolean }

export type OturumHandoff = {
  path: string
  prompt: string
  writtenAt: number
  title: string | null
  readFirst: string | null
  detail: OturumFile
  dump: OturumFile
}

// The running Claude Code process of a transcript (sessions.py live_sessions, from the
// registry <config>/sessions/<pid>.json). name is the session name, host the Desktop app's
// session id (local_...), updatedAt the epoch seconds of the last registry write.
export type OturumLive = { name: string | null; host: string | null; updatedAt: number | null }

export type OturumSession = {
  sessionId: string
  title: string | null
  cwd: string | null
  // The folder to open a new session in: the main repo for a worktree session.
  folder?: string | null
  project: string | null
  gitBranch: string | null
  orgId: string | null
  account: string | null
  lastActivity: number
  // Epoch seconds of the first record, or null. Older output has none.
  firstActivity?: number | null
  // Epoch seconds of the last record with a time; the file time can be later. Older output has none.
  lastRecord?: number | null
  // The first cwd: the folder the session was opened in. Older output has none.
  startCwd?: string | null
  // True when the user typed at least one prompt. Older output has none (counts as true).
  hasPrompt?: boolean
  // The last prompts the user typed, oldest first, each on one line and cut (sessions.py
  // PROMPT_KEEP and PROMPT_CHARS). The pane reads them only for the candidates of a Remote Control
  // peer that no name matches. Older output has none.
  lastPrompts?: string[]
  sizeBytes: number
  cwdExists: boolean
  // The transcript file on its machine. Older output has none.
  transcript?: string | null
  handoff: OturumHandoff | null
  // Set when a running process holds this transcript. Older output has none.
  live?: OturumLive | null
}

export type OturumMachine = {
  name: string
  // The host name of the machine (sessions.py short_host). A transfer text names this machine
  // by it. Missing when the machine did not answer.
  host?: string | null
  ok: boolean
  error: string | null
  sessions: OturumSession[]
  // Sessions a program started with the Agent SDK or claude -p. sessions.py leaves them out of
  // sessions and counts them here. Missing in the output of an older script.
  botsHidden?: number
}

// The last usage reading of one account (bin/sessions.py usage_summary). Times are epoch seconds.
export type OturumUsage = {
  orgId: string
  account: string | null
  fivePct: number | null
  fiveReset: number | null
  weekPct: number | null
  weekReset: number | null
  measuredAt: number | null
}

export type OturumData = {
  at: number
  // One entry per account on this machine, newest reading first. Older data has none.
  usage?: OturumUsage[]
  // Set when the whole refresh failed (the script did not run or printed no usable JSON).
  error?: string
  // Ready Markdown of the slash command, made by the script.
  text?: string
  // The time window of this refresh: sessions active in the last N days (sessions.py --days).
  days?: number
  machines: OturumMachine[]
  notes: string[]
}

// A live Claude session the engine can message (ListAgents). key is the SendMessage spelling:
// "name [ref]", or the bare name when there is no ref.
// section is the kind of the ListAgents section the peer was listed in (older data has none).
export type OturumPeer = { key: string; name: string; ref?: string; status: string; type?: string; section?: string }

// The last ListAgents answer. at is epoch milliseconds. error is set when the call failed.
export type OturumPeers = {
  at: number
  error?: string
  rows: OturumPeer[]
  // Peers ListAgents lists as offline: they cannot get a message, so they get no check box.
  // A session paired with one says "bağlantı yok" instead of "kapalı". Older data has none.
  offline?: OturumPeer[]
}

// One session of the last bulk handoff request. ids are the ids of its row at the send (its
// request key, Desktop session and transcript): they find the row after a refresh, the
// transcript first. at is epoch milliseconds. ok is false when the request did not reach the
// session. isPending is true while the session waits for its turn in the send (ok is false then).
// writtenAt is the note time (epoch seconds) a read of the pane saw for the request.
export type OturumSent = {
  ids: string[]
  title: string
  at: number
  ok: boolean
  isPending?: boolean
  reason?: string
  writtenAt?: number
}

// The last bulk handoff request: its start (epoch milliseconds) and one item per picked row.
// checkedAt is the end of the last read after it, stoppedAt the time the reads ended (epoch
// milliseconds).
export type OturumBulk = { at: number; items: OturumSent[]; checkedAt?: number; stoppedAt?: number }

// Sessions the Desktop app archived, from its session list. at is epoch milliseconds. Each key is
// "<title>\n<folder>" (the cwd without its worktree part) and is listed only when every session
// with that title and folder is archived.
// error is set when the list could not be read (then keys is empty and nothing is hidden).
export type OturumArchived = { at: number; error?: string; keys: string[]; desktop?: OturumDesktop[] }

// A session of the Desktop app's list that is not archived. id is its local_ id; last is the
// epoch seconds of its last activity. A closed row of the pane is matched to one of these.
// startedBy is the local_ id of the session that started it with start_session (list_sessions).
// rc is true when the Desktop app lists the session with Remote Control on (list_sessions
// remoteControlActive); older data has none.
export type OturumDesktop = { id: string; title: string; cwd: string; last: number; startedBy?: string; rc?: boolean }

export type OturumHit = {
  kind: 'session' | 'memory'
  machine: string
  sessionId?: string
  title: string | null
  folder?: string | null
  path?: string
  cwd?: string | null
  orgId?: string | null
  account?: string | null
  lastMatch: number | null
  matches: number
  sources: string[]
  excerpt: string | null
  handoff?: { path: string; prompt: string } | null
  cwdExists?: boolean
}

export type OturumSearchMachine = {
  name: string
  host?: string | null
  ok: boolean
  error: string | null
  count?: number
  unreadable?: number
}

export type OturumSearch = {
  at: number
  query: string
  running?: boolean
  error?: string
  elapsedMs?: number
  more?: boolean
  results: OturumHit[]
  machines: OturumSearchMachine[]
  text?: string
}

declare module 'claude-code' {
  interface PluginState {
    oturum: {
      data: Shaped<OturumData | null>
      // Pane controls: search text, account filter, machine filter, sort order, time window.
      query: Shaped<string>
      account: Shaped<string>
      machine: Shaped<string>
      sort: Shaped<string>
      days: Shaped<number>
      // Bulk handoff: live peers, the picks (each the ids of its row at the pick), and the last
      // bulk request.
      peers: Shaped<OturumPeers | null>
      picked: Shaped<string[][]>
      sent: Shaped<OturumBulk | null>
      // Archived sessions (Desktop app list) and the toggle that shows them anyway.
      archived: Shaped<OturumArchived | null>
      showArchived: Shaped<boolean>
      // The toggle that shows the closed transcripts that went on after /clear.
      showCleared: Shaped<boolean>
      // The toggle that shows the old copies (closed rows with a newer row of their title and folder).
      showStale: Shaped<boolean>
      search: Shaped<OturumSearch | null>
    }
  }
}
