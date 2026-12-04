import { BrowserRouter, Routes, Route } from 'react-router-dom'
import Layout from './components/layout/Layout'
import LandingPage from './pages/LandingPage'
import DashboardPage from './pages/DashboardPage'
import RecoveryPage from './pages/RecoveryPage'
import SoftwareDNAPage from './pages/SoftwareDNAPage'
import VerifiedResurrectionPage from './pages/VerifiedResurrectionPage'
import WorkshopPage from './pages/WorkshopPage'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Layout />}>
          <Route index element={<LandingPage />} />
          <Route path="dashboard" element={<DashboardPage />} />
          <Route path="recovery" element={<RecoveryPage />} />
          <Route path="architecture" element={<SoftwareDNAPage />} />
          <Route path="resurrection" element={<VerifiedResurrectionPage />} />
          <Route path="workshop" element={<WorkshopPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
