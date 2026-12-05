import type { JsonObject } from './library'
export type AssistantMode = 'minimized' | 'floating' | 'docked'
export interface Proposal {
  pointId: string
  revision: number
  base: string
  json: JsonObject
  name: string
  frozen: boolean
}
export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  proposal?: Proposal
  applied?: boolean
  references?: string[]
  steps?: { name: string; status: string; detail: string }[]
  operation?: {
    id: string
    status: 'pending' | 'approved' | 'discarded'
    before: string
    after: string
  }
}
export interface Conversation {
  id: string
  title: string
  messages: ChatMessage[]
  updatedAt: string
  status?: 'idle' | 'awaiting_op'
}
export interface ConversationStore {
  schemaVersion: 1
  activeId: string
  conversations: Conversation[]
}
