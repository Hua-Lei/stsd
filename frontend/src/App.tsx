import { useEffect, useState } from 'react'
import AppLayout from './components/AppLayout'
import LibraryPage from './pages/LibraryPage'
import { getLibraryPreview } from './features/library/api'
import { pointIdsIn } from './features/library/tree'
import type { LibraryPreview } from './features/library/types'
import './styles/App.css'

/** 应用入口负责组合布局和页面，并保存顶栏、项目版本与提示的共享状态。 */
export default function App() {
  const [library] = useState<LibraryPreview>(getLibraryPreview)
  const [query, setQuery] = useState('')
  const [version, setVersion] = useState(library.project.versions[0].value)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(''), 4200)
    return () => clearTimeout(timer)
  }, [notice])

  return (
    <AppLayout
      project={library.project}
      version={version}
      query={query}
      onQueryChange={setQuery}
      onVersionChange={(value) => {
        setVersion(value)
        setNotice(`已切换到 ${value}；此原型共用一份示例数据。`)
      }}
      notice={notice}
      onNotice={setNotice}
      onDismissNotice={() => setNotice('')}
      pointCount={pointIdsIn(library.tree).length}
    >
      <LibraryPage
        library={library}
        query={query}
        onNotice={setNotice}
      />
    </AppLayout>
  )
}
