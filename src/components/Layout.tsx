import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  BarChart3,
  LayoutDashboard,
  Menu,
  Package,
  Plus,
  ReceiptText,
  ScanLine,
  Search,
  Settings,
  Sparkles,
  Users,
  WalletCards,
  X,
} from 'lucide-react'
import { useAppSettings } from '../context/SettingsContext'
import { formatJalali } from '../lib/jalali'
import { cx } from './ui'
import GlobalSearch from './GlobalSearch'

const NAV_ITEMS = [
  { to: '/', label: 'داشبورد', icon: LayoutDashboard, end: true },
  { to: '/sales', label: 'فروش‌ها', icon: ReceiptText },
  { to: '/payments', label: 'پرداخت‌ها', icon: WalletCards },
  { to: '/customers', label: 'مشتری‌ها', icon: Users },
  { to: '/products', label: 'کالاها', icon: Package },
  { to: '/reports', label: 'گزارش‌ها', icon: BarChart3 },
  { to: '/assistant', label: 'دستیار هوشمند', icon: Sparkles },
  { to: '/import', label: 'ورود از عکس', icon: ScanLine },
  { to: '/settings', label: 'تنظیمات', icon: Settings },
]

const BOTTOM_ITEMS = NAV_ITEMS.slice(0, 4)

function Brand({ compact = false }: { compact?: boolean }) {
  const settings = useAppSettings()
  return (
    <div className="flex items-center gap-2.5">
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-2xl bg-brand-700 text-white shadow-sm">
        <ReceiptText size={20} />
      </span>
      <div className="min-w-0">
        <p className={cx('truncate font-bold text-slate-900', compact ? 'text-sm' : 'text-sm')}>
          {settings.storeName || 'فروشگاه من'}
        </p>
        <p className="truncate text-[11px] text-slate-400">دفتر فروش و اقساط</p>
      </div>
    </div>
  )
}

export default function Layout() {
  const settings = useAppSettings()
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const location = useLocation()
  const navigate = useNavigate()

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setSearchOpen(true)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    setDrawerOpen(false)
  }, [location.pathname])

  useEffect(() => {
    document.body.style.overflow = drawerOpen ? 'hidden' : ''
    return () => {
      document.body.style.overflow = ''
    }
  }, [drawerOpen])

  return (
    <div className="min-h-screen lg:flex">
      {/* سایدبار دسکتاپ */}
      <aside className="no-print sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-l border-slate-200 bg-white lg:flex">
        <div className="px-5 pb-3 pt-5">
          <Brand />
          <button
            type="button"
            onClick={() => setSearchOpen(true)}
            className="mt-3 flex w-full items-center gap-2 rounded-xl border border-slate-200 px-3 py-2 text-xs text-slate-400 hover:bg-slate-50"
          >
            <Search size={15} />
            جست‌وجوی سراسری…
            <span className="mr-auto text-[10px] text-slate-300">Ctrl K</span>
          </button>
        </div>
        <nav className="flex-1 space-y-1 overflow-y-auto px-3 pb-4">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                cx(
                  'flex items-center gap-2.5 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors',
                  isActive
                    ? 'bg-brand-50 text-brand-800'
                    : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900',
                )
              }
            >
              <item.icon size={18} />
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-slate-100 p-3">
          <Link
            to="/sales/new"
            className="flex h-11 items-center justify-center gap-2 rounded-xl bg-brand-700 text-sm font-medium text-white hover:bg-brand-800"
          >
            <Plus size={18} />
            ثبت فروش جدید
          </Link>
          <p className="mt-3 px-1 text-[11px] leading-5 text-slate-400">
            امروز {formatJalali(Date.now(), 'long')}
          </p>
        </div>
      </aside>

      <div className="min-w-0 flex-1">
        {/* هدر موبایل */}
        <header className="no-print sticky top-0 z-30 flex items-center justify-between gap-2 border-b border-slate-200 bg-white/95 px-4 py-2.5 backdrop-blur lg:hidden">
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="grid h-10 w-10 place-items-center rounded-xl text-slate-500 hover:bg-slate-100"
            aria-label="منو"
          >
            <Menu size={22} />
          </button>
          <Brand compact />
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setSearchOpen(true)}
              className="grid h-10 w-10 place-items-center rounded-xl text-slate-500 hover:bg-slate-100"
              aria-label="جست‌وجو"
            >
              <Search size={20} />
            </button>
            <button
              type="button"
              onClick={() => navigate('/sales/new')}
              className="grid h-10 w-10 place-items-center rounded-xl bg-brand-700 text-white"
              aria-label="ثبت فروش جدید"
            >
              <Plus size={20} />
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl px-4 pb-28 pt-4 lg:px-8 lg:pb-10 lg:pt-8">
          <Outlet />
        </main>
      </div>

      {/* نوار پایین موبایل */}
      <nav
        className="no-print fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-slate-200 bg-white/97 backdrop-blur lg:hidden"
        style={{ paddingBottom: 'env(safe-area-inset-bottom)' }}
      >
        {BOTTOM_ITEMS.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            className={({ isActive }) =>
              cx(
                'flex flex-col items-center gap-1 py-2 text-[10px] font-medium',
                isActive ? 'text-brand-700' : 'text-slate-400',
              )
            }
          >
            <item.icon size={20} />
            {item.label}
          </NavLink>
        ))}
        <button
          type="button"
          onClick={() => setDrawerOpen(true)}
          className="flex flex-col items-center gap-1 py-2 text-[10px] font-medium text-slate-400"
        >
          <Menu size={20} />
          بیشتر
        </button>
      </nav>

      <GlobalSearch open={searchOpen} onClose={() => setSearchOpen(false)} />

      {/* کشوی موبایل */}
      {drawerOpen && (
        <div className="no-print fixed inset-0 z-40 lg:hidden">
          <div
            className="absolute inset-0 bg-slate-900/40 backdrop-blur-[2px]"
            onClick={() => setDrawerOpen(false)}
          />
          <div className="absolute inset-y-0 right-0 flex w-72 max-w-[85%] flex-col bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 px-4 py-4">
              <Brand />
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                className="grid h-9 w-9 place-items-center rounded-xl text-slate-400 hover:bg-slate-100"
                aria-label="بستن منو"
              >
                <X size={18} />
              </button>
            </div>
            <nav className="flex-1 space-y-1 overflow-y-auto p-3">
              {NAV_ITEMS.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    cx(
                      'flex items-center gap-3 rounded-xl px-3 py-3 text-sm font-medium',
                      isActive
                        ? 'bg-brand-50 text-brand-800'
                        : 'text-slate-600 hover:bg-slate-50',
                    )
                  }
                >
                  <item.icon size={19} />
                  {item.label}
                </NavLink>
              ))}
            </nav>
            <div className="border-t border-slate-100 p-3">
              <Link
                to="/sales/new"
                className="flex h-11 items-center justify-center gap-2 rounded-xl bg-brand-700 text-sm font-medium text-white"
              >
                <Plus size={18} />
                ثبت فروش جدید
              </Link>
              <p className="mt-3 text-center text-[11px] text-slate-400">
                {settings.currency === 'rial' ? 'واحد: ریال' : 'واحد: تومان'} — داده‌ها روی همین
                دستگاه ذخیره می‌شوند
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
