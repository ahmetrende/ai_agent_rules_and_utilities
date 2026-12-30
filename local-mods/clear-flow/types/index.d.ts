// Contract of the clear-flow mod. Ready is what hooks/context-pressure.sh writes to
// <state>/<session id>.ready when the notes of the session are ready for a clear: the path of
// the handoff, its last write time in epoch seconds, and the context size in tokens.
export type Ready = { handoff: string; written: number; tokens: number | null }

// The last answer of the cleared conversation and the id of the row that draws it.
export type Last = { id: string; text: string }

declare module 'claude-code' {
  interface PluginState {
    // heldBy: the kinds of running background work that hold the clear back while the notes
    // are ready (<state>/<session id>.held of that hook), or null.
    'clear-flow': { ready: Ready | null; last: Last | null; heldBy: string | null }
  }
}
