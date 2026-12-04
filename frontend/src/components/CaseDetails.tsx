import StatusMark from './StatusMark'
import type { CaseAction, TestPoint } from '../features/library/types'

interface CaseDetailsProps {
  point: TestPoint | null
  onAction: (action: CaseAction) => void
}

export default function CaseDetails({ point, onAction }: CaseDetailsProps) {
  return (
    <div className="details-column">
      <div className="action-toolbar" aria-label="用例操作">
        <button className="outline-button action-button" onClick={() => onAction('Try Run')}><span className="play-symbol" aria-hidden="true" />Try Run</button>
        <button className="outline-button action-button" onClick={() => onAction('Add to Task')}>Add to Task</button>
        <button className="outline-button action-button" onClick={() => onAction('Freeze')}><StatusMark status="frozen" />Freeze</button>
        <button className="outline-button action-button" onClick={() => onAction('Revise')}><StatusMark status="draft" />Revise</button>
      </div>
      <article className="detail-card" aria-label="测试点详情">
        <section className="description-section">
          <h1>Description</h1>
          {point && <p className="description-text">{point.description}</p>}
        </section>
        <section className="json-section" aria-label="测试点 JSON">
          <h2>JSON</h2>
          {point && <pre className="json-code"><code>{JSON.stringify(point.json, null, 2)}</code></pre>}
        </section>
      </article>
      <section className="revision-card" aria-label="修订历史">
        <h2>Revision History</h2>
        {point && (point.revisions.length ? (
          <div className="revision-scroll">
            <table>
              <thead><tr><th>Revision</th><th>Status</th><th>Updated</th><th>Summary</th></tr></thead>
              <tbody>{point.revisions.map((revision) => (
                <tr key={revision.version}>
                  <td>{revision.version}</td>
                  <td><span className="revision-status"><StatusMark status={revision.status} />{revision.status === 'frozen' ? 'Frozen' : revision.status === 'draft' ? 'In revision' : 'Pending'}</span></td>
                  <td>{revision.date}</td><td>{revision.summary}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <p className="revision-empty">暂无修订记录。</p>)}
      </section>
    </div>
  )
}
