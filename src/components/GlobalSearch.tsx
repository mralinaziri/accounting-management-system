import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import { Package, ReceiptText, Search, Users, WalletCards } from 'lucide-react'
import { db } from '../db/db'
import { useAppSettings } from '../context/SettingsContext'
import { formatJalali } from '../lib/jalali'
import { formatMoney, parseNumber, toEnDigits } from '../lib/format'
import { Modal, SearchInput } from './ui'

function normalize(value: string): string {
  return toEnDigits(value).toLowerCase().trim()
}

export default function GlobalSearch({
  open,
  onClose,
}: {
  open: boolean
  onClose: () => void
}) {
  const settings = useAppSettings()
  const [query, setQuery] = useState('')
  const customers = useLiveQuery(() => db.customers.filter((item) => !item.deletedAt).toArray(), [])
  const products = useLiveQuery(() => db.products.filter((item) => !item.deletedAt).toArray(), [])
  const sales = useLiveQuery(() => db.sales.filter((item) => !item.deletedAt).toArray(), [])
  const payments = useLiveQuery(() => db.payments.filter((item) => !item.deletedAt).toArray(), [])

  const results = useMemo(() => {
    const q = normalize(query)
    if (q.length < 1) {
      return { customers: [], products: [], sales: [], payments: [] }
    }
    const numeric = parseNumber(q)
    const amountMatch = (amount: number) =>
      numeric > 0 && String(Math.round(amount)).includes(String(Math.round(numeric)))

    return {
      customers:
        customers
          ?.filter(
            (customer) =>
              normalize(customer.name).includes(q) || normalize(customer.phone).includes(q),
          )
          .slice(0, 5) ?? [],
      products:
        products
          ?.filter((product) =>
            [product.name, product.brand, product.model, product.category].some((field) =>
              normalize(field).includes(q),
            ),
          )
          .slice(0, 5) ?? [],
      sales:
        sales
          ?.filter(
            (sale) =>
              normalize(sale.invoiceNo).includes(q) ||
              amountMatch(sale.total) ||
              normalize(
                customers?.find((customer) => customer.id === sale.customerId)?.name ?? '',
              ).includes(q),
          )
          .slice(0, 5) ?? [],
      payments:
        payments
          ?.filter(
            (payment) =>
              amountMatch(payment.amount) ||
              normalize(payment.referenceNo).includes(q) ||
              normalize(
                customers?.find((customer) => customer.id === payment.customerId)?.name ?? '',
              ).includes(q),
          )
          .slice(0, 5) ?? [],
    }
  }, [query, customers, products, sales, payments])

  const total =
    results.customers.length + results.products.length + results.sales.length + results.payments.length

  return (
    <Modal open={open} onClose={onClose} title="جست‌وجوی سراسری" size="lg">
      <SearchInput
        value={query}
        onChange={setQuery}
        placeholder="نام مشتری، کالا، شماره فاکتور یا مبلغ…"
        className="mb-4"
      />
      {query.trim() === '' ? (
        <p className="flex items-center justify-center gap-2 py-8 text-sm text-slate-400">
          <Search size={16} />
          نام مشتری، کالا یا مبلغ را بنویسید
        </p>
      ) : total === 0 ? (
        <p className="py-8 text-center text-sm text-slate-400">نتیجه‌ای پیدا نشد</p>
      ) : (
        <div className="space-y-4">
          <ResultGroup icon={<Users size={14} />} title="مشتری‌ها">
            {results.customers.map((customer) => (
              <Link
                key={customer.id}
                to={`/customers/${customer.id}`}
                onClick={onClose}
                className="flex items-center justify-between rounded-lg px-3 py-2 text-sm hover:bg-slate-50"
              >
                <span>{customer.name}</span>
                <span className="text-xs text-slate-400" dir="ltr">
                  {customer.phone}
                </span>
              </Link>
            ))}
          </ResultGroup>

          <ResultGroup icon={<Package size={14} />} title="کالاها">
            {results.products.map((product) => (
              <Link
                key={product.id}
                to="/products"
                onClick={onClose}
                className="flex items-center justify-between rounded-lg px-3 py-2 text-sm hover:bg-slate-50"
              >
                <span>
                  {product.name}
                  {product.model ? <span className="text-xs text-slate-400"> — {product.model}</span> : null}
                </span>
                <span className="text-xs text-slate-400">
                  {formatMoney(product.defaultPrice, settings.currency)}
                </span>
              </Link>
            ))}
          </ResultGroup>

          <ResultGroup icon={<ReceiptText size={14} />} title="فاکتورها">
            {results.sales.map((sale) => (
              <Link
                key={sale.id}
                to={`/sales/${sale.id}`}
                onClick={onClose}
                className="flex items-center justify-between rounded-lg px-3 py-2 text-sm hover:bg-slate-50"
              >
                <span>
                  <span dir="ltr">{sale.invoiceNo}</span>
                  <span className="text-xs text-slate-400">
                    {' '}— {formatJalali(sale.saleDate)}
                  </span>
                </span>
                <span className="font-medium">{formatMoney(sale.total, settings.currency)}</span>
              </Link>
            ))}
          </ResultGroup>

          <ResultGroup icon={<WalletCards size={14} />} title="پرداخت‌ها">
            {results.payments.map((payment) => (
              <Link
                key={payment.id}
                to={`/payments?customer=${payment.customerId}`}
                onClick={onClose}
                className="flex items-center justify-between rounded-lg px-3 py-2 text-sm hover:bg-slate-50"
              >
                <span>{formatJalali(payment.paymentDate, 'long')}</span>
                <span className="font-medium text-emerald-700">
                  {formatMoney(payment.amount, settings.currency)}
                </span>
              </Link>
            ))}
          </ResultGroup>
        </div>
      )}
    </Modal>
  )
}

function ResultGroup({
  icon,
  title,
  children,
}: {
  icon: React.ReactNode
  title: string
  children: React.ReactNode
}) {
  const hasChildren = Array.isArray(children) ? children.length > 0 : !!children
  if (!hasChildren) return null
  return (
    <div>
      <p className="mb-1 flex items-center gap-1.5 px-1 text-xs font-medium text-slate-400">
        {icon}
        {title}
      </p>
      <div className="divide-y divide-slate-50 rounded-xl border border-slate-100">{children}</div>
    </div>
  )
}
