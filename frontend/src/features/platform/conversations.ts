import seed from '../../mock/conversations.json'
import type { Conversation, ConversationStore } from '../../types/assistant'
import { now } from '../library/workspace'
export function newConversation(): Conversation {
  return {
    id: crypto.randomUUID(),
    title: '新对话',
    updatedAt: now(),
    messages: [],
    status: 'idle',
  }
}
export function initialConversations(projectId: string): ConversationStore {
  if (projectId === 'demo-project')
    return structuredClone(seed) as ConversationStore
  const first = newConversation()
  return { schemaVersion: 1, activeId: first.id, conversations: [first] }
}
