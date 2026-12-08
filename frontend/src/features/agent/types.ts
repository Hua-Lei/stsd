export type SessionStatus = 'idle' | 'running' | 'awaiting_op'
export interface ContextReference {
  kind: 'project_version' | 'section' | 'testpoint' | 'testpoint_revision' | 'task_run'
  target_id: string
  revision_ver?: number | null
}
export interface SessionSummary {
  session_id: string
  project_id: string
  title: string
  status: SessionStatus
  created_at: string | null
  updated_at: string | null
}
export interface ToolCall {
  call_id: string
  name: string
  arguments: string
}
export interface AgentMessage {
  message_id: string
  role: 'user' | 'assistant' | 'tool'
  content: string
  created_at: string | null
  tool_call_id?: string | null
  tool_calls: ToolCall[]
  references: ContextReference[]
}
export interface AgentOperation {
  operation_id: string
  session_id: string
  kind: string
  status: 'pending' | 'approved' | 'discarded'
  payload: Record<string, unknown>
  created_at: string | null
  result?: Record<string, unknown> | null
  error_code?: string | null
  error_message?: string | null
}
export interface SessionView extends SessionSummary {
  actor_id: string
  messages: AgentMessage[]
  operations: AgentOperation[]
}
export type AgentEvent =
  | {
      event: 'session_started'
      data: { session_id: string; project_id: string; status: SessionStatus }
    }
  | { event: 'thinking_delta' | 'message_delta'; data: { delta: string } }
  | {
      event: 'tool_call'
      data: { tool_call_id: string; name: string; arguments: Record<string, unknown> }
    }
  | { event: 'operation_created'; data: AgentOperation }
  | {
      event: 'done'
      data: { session_id: string; status: SessionStatus; pending_operation_ids: string[] }
    }
  | { event: 'error'; data: { error: { code: string; message: string } } }
