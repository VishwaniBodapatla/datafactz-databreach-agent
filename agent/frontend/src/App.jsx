import { NavLink, Route, Routes } from 'react-router-dom'
import Dashboard from './pages/Dashboard.jsx'
import Exposure from './pages/Exposure.jsx'
import Person from './pages/Person.jsx'
import Reviews from './pages/Reviews.jsx'
import Runs from './pages/Runs.jsx'

const MENU = [
  { to: '/',         label: 'Dashboard' },
  { to: '/exposure', label: 'Exposure table' },
  { to: '/reviews',  label: 'Review queue' },
  { to: '/runs',     label: 'Runs & traces' },
]

export default function App() {
  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          DataFactZ
          <span>Breach Analytics</span>
        </div>
        <nav>
          {MENU.map(item => (
            <NavLink key={item.to} to={item.to} end>{item.label}</NavLink>
          ))}
        </nav>
      </aside>

      <main className="content">
        <Routes>
          <Route path="/"            element={<Dashboard />} />
          <Route path="/exposure"    element={<Exposure />} />
          <Route path="/people/:id"  element={<Person />} />
          <Route path="/reviews"     element={<Reviews />} />
          <Route path="/runs"        element={<Runs />} />
          <Route path="*"            element={<p>Page not found.</p>} />
        </Routes>
      </main>
    </div>
  )
}