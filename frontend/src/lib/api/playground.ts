import apiClient from './client'
import { getAuthToken } from '@/lib/auth-token'
import type {
  PlaygroundBoard,
  PlaygroundBoardSummary,
  PlaygroundBoardUpdate,
  PlaygroundPane,
  PlaygroundPaneRestore,
  PlaygroundPaneUpdate,
} from '@/lib/types/playground'

const enc = encodeURIComponent

export const playgroundApi = {
  listBoards: async () =>
    (await apiClient.get<PlaygroundBoardSummary[]>('/playground/boards')).data,

  getBoard: async (id: string) =>
    (await apiClient.get<PlaygroundBoard>(`/playground/boards/${enc(id)}`)).data,

  createBoard: async (data: { name?: string; notebook_ids?: string[] }) =>
    (await apiClient.post<PlaygroundBoard>('/playground/boards', data)).data,

  updateBoard: async (id: string, data: PlaygroundBoardUpdate) =>
    (await apiClient.patch<PlaygroundBoard>(`/playground/boards/${enc(id)}`, data)).data,

  deleteBoard: async (id: string) => {
    await apiClient.delete(`/playground/boards/${enc(id)}`)
  },

  duplicateBoard: async (id: string) =>
    (await apiClient.post<PlaygroundBoard>(`/playground/boards/${enc(id)}/duplicate`)).data,

  /** Removes every pane; returns what was removed so it can be restored. */
  clearBoard: async (id: string) =>
    (await apiClient.post<PlaygroundPane[]>(`/playground/boards/${enc(id)}/clear`)).data,

  restorePanes: async (id: string, panes: PlaygroundPaneRestore[]) =>
    (await apiClient.post<PlaygroundPane[]>(`/playground/boards/${enc(id)}/panes/restore`, { panes })).data,

  updatePane: async (id: string, data: PlaygroundPaneUpdate) =>
    (await apiClient.patch<PlaygroundPane>(`/playground/panes/${enc(id)}`, data)).data,

  deletePane: async (id: string) => {
    await apiClient.delete(`/playground/panes/${enc(id)}`)
  },

  /** Streams the agent's turn as Server-Sent Events (see usePlaygroundChat). */
  chat: async (boardId: string, message: string, signal?: AbortSignal) => {
    const token = getAuthToken()
    const response = await fetch(`/api/playground/boards/${enc(boardId)}/chat`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token && { Authorization: `Bearer ${token}` }),
      },
      body: JSON.stringify({ message }),
      signal,
    })
    if (!response.ok) {
      let detail = `HTTP error! status: ${response.status}`
      try {
        const data = await response.json()
        detail = data.detail || data.message || detail
      } catch {
        detail = response.statusText || detail
      }
      throw new Error(detail)
    }
    if (!response.body) throw new Error('No response body received')
    return response.body
  },
}
