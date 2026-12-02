import { useEffect, useRef, useState } from 'react'
import { HashRouter, Link, Route, Routes } from 'react-router-dom'
import { SettingsProvider } from './context/SettingsContext'
import { useSettings } from './hooks/useSettings'
import Layout from './components/Layout'
import Dashboard from './pages/Dashboard'
import Customers from './pages/Customers'
import CustomerDetail from './pages/CustomerDetail'
import Products from './pages/Products'
import Sales from './pages/Sales'
import SaleForm from './pages/SaleForm'
import SaleDetail from './pages/SaleDetail'
import Payments from './pages/Payments'
import Reports from './pages/Reports'
import SettingsPage from './pages/Settings'
import AiSettings from './pages/AiSettings'
import ImportPages from './pages/ImportPages'
import ImportReview from './pages/ImportReview'
import ReceiptScan from './pages/ReceiptScan'
import Assistant from './pages/Assistant'
import LockScreen from './pages/Lock'
import { runAutoBackup } from './lib/autoBackup'
import { Card } from './components/ui'

const UNLOCK_KEY = 'hesabdar:unlocked'

function NotFound() {
  return (
    <Card className="p-10 text-center">
      <p className="text-lg font-bold text-slate-800">صفحه پیدا نشد</p>
      <p className="mt-2 text-sm text-slate-500">آدرس وارد شده معتبر نیست.</p>
      <Link to="/" className="mt-4 inline-block text-sm font-medium text-brand-700 hover:underline">
        بازگشت به داشبورد
      </Link>
    </Card>
  )
}

export default function App() {
  const settings = useSettings()
  const [unlocked, setUnlocked] = useState(
    () => sessionStorage.getItem(UNLOCK_KEY) === '1',
  )
  // فقط رمزی که هنگام باز شدن برنامه وجود داشته قفل می‌کند؛
  // تنظیم رمز جدید در همین نشست کاربر را بیرون نمی‌اندازد.
  const startupPinHash = useRef('')
  if (settings?.pinHash && !startupPinHash.current) {
    startupPinHash.current = settings.pinHash
  }

  useEffect(() => {
    if (settings?.autoBackup) {
      void runAutoBackup().catch(() => undefined)
    }
  }, [settings?.autoBackup])

  if (!settings) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-canvas text-sm text-slate-500">
        <span className="h-8 w-8 animate-spin rounded-full border-2 border-slate-300 border-t-brand-700" />
        در حال آماده‌سازی دفتر…
      </div>
    )
  }

  if (startupPinHash.current && !unlocked) {
    return (
      <LockScreen
        settings={settings}
        onUnlocked={() => {
          sessionStorage.setItem(UNLOCK_KEY, '1')
          setUnlocked(true)
        }}
      />
    )
  }

  return (
    <SettingsProvider value={settings}>
      <HashRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<Dashboard />} />
            <Route path="customers" element={<Customers />} />
            <Route path="customers/:id" element={<CustomerDetail />} />
            <Route path="products" element={<Products />} />
            <Route path="sales" element={<Sales />} />
            <Route path="sales/new" element={<SaleForm />} />
            <Route path="sales/:id" element={<SaleDetail />} />
            <Route path="sales/:id/edit" element={<SaleForm />} />
            <Route path="payments" element={<Payments />} />
            <Route path="reports" element={<Reports />} />
            <Route path="assistant" element={<Assistant />} />
            <Route path="import" element={<ImportPages />} />
            <Route path="import/:id" element={<ImportReview />} />
            <Route path="receipt" element={<ReceiptScan />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="settings/ai" element={<AiSettings />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      </HashRouter>
    </SettingsProvider>
  )
}
