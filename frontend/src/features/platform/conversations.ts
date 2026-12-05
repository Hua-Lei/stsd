import seed from '../../mock/conversations.json'
import type { Conversation, ConversationStore } from '../../types/assistant'
import { now } from '../library/workspace'
export const chatKey = (projectId: string) => `stsd.assistant.v1.${projectId}`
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
  if (projectId === 'demo-project') {
    const examples = structuredClone(seed) as ConversationStore
    try {
      const previous: unknown = JSON.parse(localStorage.getItem('stsd.assistant.v1') ?? 'null')
      if (isConversationStore(previous))
        return {
          ...previous,
          conversations: [
            ...previous.conversations,
            ...examples.conversations.filter(
              (c) => !previous.conversations.some((old) => old.id === c.id),
            ),
          ],
        }
    } catch {
      /* 保留旧存储，无法迁移时仍提供示例会话。 */
    }
    return examples
  }
  const first = newConversation()
  return { schemaVersion: 1, activeId: first.id, conversations: [first] }
}
export function isConversationStore(value: unknown): value is ConversationStore {
  if (!value || typeof value !== 'object') return false
  const s = value as Partial<ConversationStore>
  return (
    s.schemaVersion === 1 &&
    typeof s.activeId === 'string' &&
    Array.isArray(s.conversations) &&
    s.conversations.every(
      (c) =>
        typeof c.id === 'string' &&
        typeof c.title === 'string' &&
        Array.isArray(c.messages) &&
        c.messages.every(
          (m) => typeof m.text === 'string' && (m.role === 'user' || m.role === 'assistant'),
        ),
    )
  )
}
