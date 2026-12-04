export type PaneKind = 'html' | 'markdown' | 'mermaid' | 'svg' | 'sheet'
export type PaneTint = 'lake' | 'honey' | 'jade' | 'clay'

export interface PlaygroundPane {
  id: string
  board: string
  title: string
  kind: PaneKind
  content: string
  x: number
  y: number
  w: number
  h: number
  z: number
  tint?: PaneTint | null
  created?: string | null
  updated?: string | null
}

export interface PlaygroundMessage {
  role: 'user' | 'assistant'
  content: string
  panes?: string[]
  at?: string
}

export interface PlaygroundViewport {
  x: number
  y: number
  s: number
}

export interface PlaygroundBoard {
  id: string
  name: string
  notebook_ids: string[]
  viewport: PlaygroundViewport
  messages: PlaygroundMessage[]
  model_override?: string | null
  panes: PlaygroundPane[]
  created?: string | null
  updated?: string | null
}

export interface PlaygroundBoardSummary {
  id: string
  name: string
  notebook_ids: string[]
  pane_count: number
  updated?: string | null
}

export interface PlaygroundBoardUpdate {
  name?: string
  notebook_ids?: string[]
  viewport?: PlaygroundViewport
  model_override?: string | null
}

export type PlaygroundPaneUpdate = Partial<Pick<PlaygroundPane, 'title' | 'x' | 'y' | 'w' | 'h' | 'z' | 'tint'>>

export type PlaygroundPaneRestore = Pick<PlaygroundPane, 'title' | 'kind' | 'content' | 'x' | 'y' | 'w' | 'h' | 'z' | 'tint'>

export type PlaygroundStreamEvent =
  | { type: 'status'; label: string }
  | { type: 'pane'; op: 'created' | 'updated'; pane: PlaygroundPane }
  | { type: 'message'; content: string; panes: string[] }
  | { type: 'complete' }
  | { type: 'error'; message: string }
