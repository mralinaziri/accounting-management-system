import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  ArrowLeft,
  Banknote,
  CalendarDays,
  ChartPie,
  HandCoins,
  ReceiptText,
  Users,
  WalletCards,
} from 'lucide-react'
import { db } from '../db/db'
import { useAppSettings } from '../context/SettingsContext'
import {
  addDays,
  endOfDay,
  formatJalali,
  jalaliMonthRange,
  shortJalali,
  startOfDay,
} from '../lib/jalali'
import { formatMoney, formatNumber } from '../lib/format'
import { customerBalance } from '../lib/calc'
import { customerTotals, paymentsBySale, sumSales, sumPayments } from '../lib/stats'
import { dueStatuses } from '../lib/dues'
import { salePaymentTypeLabel } from '../lib/constants'
import { Badge, Card, EmptyState, LoadingBlock, PageHeader, StatCard } from '../components/ui'

const inRange = (value: number, range: { from: number; to: number }) =>
  value >= range.from && value <= range.to

export default function Dashboard() {
  const settings = useAppSettings()
  const customers = useLiveQuery(() => db.customers.filter((c) => !c.deletedAt).toArray(), [])
  const sales = useLiveQuery(() => db.sales.filter((s) => !s.deletedAt).toArray(), [])
  const payments = useLiveQuery(() => db.payments.filter((p) => !p.deletedAt).toArray(), [])
  const sellers = useLiveQuery(() => db.sellers.toArray(), [])
  const dues = useLiveQuery(() => db.dues.filter((due) => !due.deletedAt).toArray(), [])

  const loading = !customers || !sales || !payments || !sellers || !dues
  const customerList = customers ?? []
  const salesList = sales ?? []
  const paymentList = payments ?? []
  const sellerList = sellers ?? []
  const duesList = dues ?? []

  const data = useMemo(() => {
    const today = { from: startOfDay(Date.now()), to: endOfDay(Date.now()) }
    const month = jalaliMonthRange(Date.now())
    const todaySales = salesList.filter((sale) => inRange(sale.saleDate, today))
    const monthSales = salesList.filter((sale) => inRange(sale.saleDate, month))
    const todayPayments = paymentList.filter((payment) => inRange(payment.paymentDate, today))
    const totals = customerTotals(salesList, paymentList)
    const receivables = customerList.reduce((total, customer) => {
      const t = totals.get(customer.id!)
      return total + customerBalance(t?.totalSales ?? 0, t?.totalPaid ?? 0)
    }, 0)

    const chart = Array.from({ length: 14 }, (_, index) => {
      const start = startOfDay(addDays(Date.now(), index - 13))
      const end = endOfDay(start)
      return {
        label: shortJalali(start),
        فروش: sumSales(salesList.filter((sale) => inRange(sale.saleDate, { from: start, to: end }))),
        پرداخت: sumPayments(
          paymentList.filter((payment) => inRange(payment.paymentDate, { from: start, to: end })),
        ),
      }
    })

    const nameOf = (id: number) => customerList.find((c) => c.id === id)?.name ?? 'حذف‌شده'
    const sellerName = (id: number) => sellerList.find((s) => s.id === id)?.name ?? '—'
    const paidMap = paymentsBySale(paymentList)

    const weekEnd = endOfDay(addDays(Date.now(), 7))
    const upcomingDues: Array<{
      key: string
      dueDate: number
      remaining: number
      overdue: boolean
      customerName: string
      invoiceNo: string
      saleId: number
    }> = []
    for (const sale of salesList) {
      const saleDues = duesList.filter((due) => due.saleId === sale.id)
      if (!saleDues.length) continue
      const statuses = dueStatuses(saleDues, paidMap.get(sale.id!) ?? 0, Date.now())
      for (const status of statuses) {
        if (status.remaining <= 0.000001 || status.due.dueDate > weekEnd) continue
        upcomingDues.push({
          key: `${sale.id}-${status.due.id}`,
          dueDate: status.due.dueDate,
          remaining: status.remaining,
          overdue: status.overdue,
          customerName: nameOf(sale.customerId),
          invoiceNo: sale.invoiceNo,
          saleId: sale.id!,
        })
      }
    }
    upcomingDues.sort((a, b) => a.dueDate - b.dueDate)

    return {
      todaySales,
      monthSales,
      todayPayments,
      receivables,
      chart,
      totalSales: sumSales(salesList),
      recentSales: [...salesList].sort((a, b) => b.saleDate - a.saleDate).slice(0, 6),
      recentPayments: [...paymentList].sort((a, b) => b.paymentDate - a.paymentDate).slice(0, 6),
      nameOf,
      sellerName,
      paidMap,
      upcomingDues: upcomingDues.slice(0, 8),
    }
  }, [customerList, salesList, paymentList, sellerList, duesList])

  if (loading) {
    return (
      <>
        <PageHeader title="داشبورد" />
        <LoadingBlock />
      </>
    )
  }

  return (
    <>
      <PageHeader
        title="داشبورد"
        description={`امروز ${formatJalali(Date.now(), 'long')} — ${settings.storeName}`}
        actions={
          <>
            <Link
              to="/sales/new"
              className="inline-flex h-11 items-center gap-2 rounded-xl bg-brand-700 px-4 text-sm font-medium text-white hover:bg-brand-800"
            >
              <ReceiptText size={17} />
              ثبت فروش
            </Link>
            <Link
              to="/payments?new=1"
              className="inline-flex h-11 items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              <HandCoins size={17} />
              ثبت پرداخت
            </Link>
          </>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        <StatCard
          label="فروش امروز"
          value={formatMoney(sumSales(data.todaySales), settings.currency)}
          hint={`${formatNumber(data.todaySales.length)} فاکتور`}
          icon={Banknote}
        />
        <StatCard
          label="فروش این ماه"
          value={formatMoney(sumSales(data.monthSales), settings.currency)}
          hint={`${formatNumber(data.monthSales.length)} فاکتور`}
          icon={CalendarDays}
          tone="sky"
        />
        <StatCard
          label="کمیسیون من امروز"
          value={formatMoney(
            data.todaySales.reduce((sum, sale) => sum + sale.commissionAmount, 0),
            settings.currency,
          )}
          icon={ChartPie}
          tone="emerald"
        />
        <StatCard
          label="کمیسیون من این ماه"
          value={formatMoney(
            data.monthSales.reduce((sum, sale) => sum + sale.commissionAmount, 0),
            settings.currency,
          )}
          icon={ChartPie}
          tone="emerald"
        />
        <StatCard
          label="مجموع مطالبات مشتری‌ها"
          value={formatMoney(data.receivables, settings.currency)}
          hint={`${formatNumber(customerList.length)} مشتری`}
          icon={Users}
          tone="rose"
        />
        <StatCard
          label="پرداخت‌های امروز"
          value={formatMoney(sumPayments(data.todayPayments), settings.currency)}
          hint={`${formatNumber(data.todayPayments.length)} پرداخت`}
          icon={WalletCards}
          tone="amber"
        />
      </div>

      <Card className="mt-4 p-4">
        <div className="mb-3 flex items-center justify-between gap-2">
          <h2 className="text-sm font-bold text-slate-800">نمودار فروش و پرداخت ۱۴ روز اخیر</h2>
          <Link to="/reports" className="text-xs font-medium text-brand-700 hover:underline">
            گزارش کامل
          </Link>
        </div>
        <div className="h-[260px] w-full" dir="ltr">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data.chart} margin={{ top: 8, right: 8, left: 8, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
              <XAxis
                dataKey="label"
                tick={{ fontSize: 11, fontFamily: 'Vazirmatn' }}
                tickLine={false}
                axisLine={{ stroke: '#e2e8f0' }}
              />
              <YAxis
                tick={{ fontSize: 11, fontFamily: 'Vazirmatn' }}
                tickLine={false}
                axisLine={false}
                width={70}
                tickFormatter={(value: number) =>
                  new Intl.NumberFormat('fa-IR', { notation: 'compact' }).format(value)
                }
              />
              <Tooltip
                contentStyle={{
                  fontFamily: 'Vazirmatn',
                  borderRadius: 12,
                  border: '1px solid #e2e8f0',
                  fontSize: 12,
                  direction: 'rtl',
                }}
                formatter={(value: number, name: string) => [
                  formatMoney(value, settings.currency),
                  name,
                ]}
              />
              <Legend wrapperStyle={{ fontFamily: 'Vazirmatn', fontSize: 12 }} />
              <Bar dataKey="فروش" fill="#0f766e" radius={[6, 6, 0, 0]} maxBarSize={22} />
              <Bar dataKey="پرداخت" fill="#f59e0b" radius={[6, 6, 0, 0]} maxBarSize={22} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Card>

      <Card className="mt-4 overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
          <div>
            <h2 className="text-sm font-bold text-slate-800">سررسیدهای امروز و این هفته</h2>
            <p className="mt-0.5 text-[11px] text-slate-400">اقساط پرداخت‌نشده تا هفت روز آینده و معوق‌ها</p>
          </div>
          <Link to="/reports" className="text-xs font-medium text-brand-700 hover:underline">
            گزارش اقساط
          </Link>
        </div>
        {data.upcomingDues.length === 0 ? (
          <EmptyState
            icon={CalendarDays}
            title="سررسید نزدیکی نیست"
            description="برای فاکتورهای اقساطی، برنامه اقساط از صفحه فروش ثبت می‌شود."
          />
        ) : (
          <ul className="divide-y divide-slate-100">
            {data.upcomingDues.map((item) => (
              <li key={item.key}>
                <Link
                  to={`/sales/${item.saleId}`}
                  className="flex flex-wrap items-center gap-3 px-4 py-3 hover:bg-slate-50"
                >
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-slate-800">{item.customerName}</p>
                    <p className="mt-0.5 text-[11px] text-slate-400">
                      فاکتور {item.invoiceNo} · {formatJalali(item.dueDate, 'long')}
                    </p>
                  </div>
                  {item.overdue && <Badge tone="rose">معوق</Badge>}
                  <span className="text-sm font-bold text-slate-700">
                    {formatMoney(item.remaining, settings.currency)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
            <h2 className="text-sm font-bold text-slate-800">آخرین فروش‌ها</h2>
            <Link to="/sales" className="inline-flex items-center gap-1 text-xs text-brand-700">
              همه فروش‌ها <ArrowLeft size={13} />
            </Link>
          </div>
          {data.recentSales.length === 0 ? (
            <EmptyState
              icon={ReceiptText}
              title="هنوز فروشی ثبت نشده"
              description="اولین فاکتور خود را ثبت کنید تا خلاصه اینجا نمایش داده شود."
            />
          ) : (
            <ul className="divide-y divide-slate-100">
              {data.recentSales.map((sale) => {
                const paid = data.paidMap.get(sale.id!) ?? 0
                const remaining = sale.total - paid
                return (
                  <li key={sale.id}>
                    <Link
                      to={`/sales/${sale.id}`}
                      className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-slate-50"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-slate-800">
                          {data.nameOf(sale.customerId)}
                        </p>
                        <p className="mt-0.5 text-[11px] text-slate-400">
                          {formatJalali(sale.saleDate, 'datetime')} · {data.sellerName(sale.sellerId)}
                        </p>
                      </div>
                      <div className="shrink-0 text-left">
                        <p className="text-sm font-bold text-slate-800">
                          {formatMoney(sale.total, settings.currency)}
                        </p>
                        <p className="mt-0.5 text-[11px]">
                          {remaining <= 0 ? (
                            <span className="text-emerald-600">تسویه</span>
                          ) : (
                            <span className="text-rose-500">
                              مانده {formatMoney(remaining, settings.currency)}
                            </span>
                          )}
                        </p>
                      </div>
                    </Link>
                  </li>
                )
              })}
            </ul>
          )}
        </Card>

        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
            <h2 className="text-sm font-bold text-slate-800">آخرین پرداخت‌ها</h2>
            <Link to="/payments" className="inline-flex items-center gap-1 text-xs text-brand-700">
              همه پرداخت‌ها <ArrowLeft size={13} />
            </Link>
          </div>
          {data.recentPayments.length === 0 ? (
            <EmptyState
              icon={WalletCards}
              title="هنوز پرداختی ثبت نشده"
              description="پرداخت نقدی یا قسط مشتری را ثبت کنید."
            />
          ) : (
            <ul className="divide-y divide-slate-100">
              {data.recentPayments.map((payment) => (
                <li key={payment.id} className="flex items-center justify-between gap-3 px-4 py-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-slate-800">
                      {data.nameOf(payment.customerId)}
                    </p>
                    <p className="mt-0.5 text-[11px] text-slate-400">
                      {formatJalali(payment.paymentDate, 'datetime')}
                      {payment.posName ? ` · ${payment.posName}` : ''}
                    </p>
                  </div>
                  <div className="shrink-0 text-left">
                    <p className="text-sm font-bold text-emerald-700">
                      {formatMoney(payment.amount, settings.currency)}
                    </p>
                    <Badge tone="slate">
                      {payment.method === 'pos'
                        ? `کارت‌خوان ${payment.posName || ''}`
                        : payment.method === 'cash'
                          ? 'نقدی'
                          : payment.method === 'cardToCard'
                            ? 'کارت به کارت'
                            : payment.method === 'bankTransfer'
                              ? 'واریز بانکی'
                              : payment.method === 'cheque'
                                ? 'چک'
                                : 'سایر'}
                    </Badge>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card className="mt-4 flex flex-wrap items-center justify-between gap-3 p-4">
        <div>
          <p className="text-sm font-medium text-slate-700">
            مجموع فروش کل: {formatMoney(data.totalSales, settings.currency)}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            آخرین فاکتورها با نوع پرداخت{' '}
            {data.recentSales[0] ? salePaymentTypeLabel(data.recentSales[0].paymentType) : '—'}
          </p>
        </div>
        <Link to="/reports" className="text-sm font-medium text-brand-700 hover:underline">
          مشاهده گزارش‌ها
        </Link>
      </Card>
    </>
  )
}
