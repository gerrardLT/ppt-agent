import { Routes, Route } from 'react-router-dom'
import { TopNav } from './components/layout/TopNav'
import { Home } from './pages/Home'
import { Projects } from './pages/Projects'
import { ProjectDetail } from './pages/ProjectDetail'
import { ProjectResult } from './pages/ProjectResult'

function App() {
  return (
    <div className="min-h-screen bg-canvas text-ink font-body">
      <TopNav />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/projects" element={<Projects />} />
        <Route path="/project/:id" element={<ProjectDetail />} />
        <Route path="/project/:id/result" element={<ProjectResult />} />
      </Routes>
    </div>
  )
}

export default App
