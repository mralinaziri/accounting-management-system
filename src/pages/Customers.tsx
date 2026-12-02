import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useLiveQuery } from 'dexie-react-hooks'
import { Download, Pencil, Plus, Trash2, Users } from 'lucide-react'
import { db } from '../db/db'
import type { Customer } from '../db/types'
import { deleteCustomer, saveCustomer } from '../db/queries'
import { useAppSettings } from '../context/SettingsContext'
import { customerTotals } from '../lib/stats'
import { customerBalance } from '../lib/calc'
import { formatMoney, formatNumber, toEnDigits } from '../lib/format'
import { exportExcel } from '../lib/export'
import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  Field,
  Input,
  LoadingBlock,
  Modal,
  PageHeader,
  SearchInput,
  Textarea,
} from '../components/ui'

interface FormState {
  name: string
  phone: string
  address: string
  note: string
}

const emptyForm: FormState = { name: '', phone: '', address: '', note: '' }

export default function Customers() {
  const settings = useAppSettings()
  const customers = useLiveQuery(() => db.customers.filter((c) => !c.deletedAt).toArray(), [])
  const sales = useLiveQuery(() => db.sales.filter((s) => !s.deletedAt).toArray(), [])
  const payments = useLiveQuery(() => db.payments.filter((p) => !p.deletedAt).toArray(), [])

  const [search, setSearch] = useState('')
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<Customer | null>(null)
  const [form, setForm] = useState<FormState>(emptyForm)
  const [error, setError] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<Customer | null>(null)
  const [busy, setBusy] = useState(false)

  const loading = !customers || !sales || !payments
  const totals = useMemo(() => customerTotals(sales ?? [], payments ?? []), [sales, payments])

  const filtered = useMemo(() => {
    const query = toEnDigits(search.trim()).toLowerCase()
    const rows = customers ?? []
    if (!query) return [...rows].sort((a, b) => a.name.localeCompare(b.name, 'fa'))
    return rows
      .filter(
        (customer) =>
          customer.name.toLowerCase().includes(query) ||
          toEnDigits(customer.phone).includes(query),
      )
      .sort((a, b) => a.name.localeCompare(b.name, 'fa'))
  }, [customers, search])

  const openCreate = () => {
    setEditing(null)
    setForm(emptyForm)
    setError('')
    setFormOpen(true)
  }

  const openEdit = (customer: Customer) => {
    setEditing(customer)
    setForm({
      name: customer.name,
      phone: customer.phone,
      address: customer.address,
      note: customer.note,
    })
    setError('')
    setFormOpen(true)
  }

  const submit = async () => {
    if (!form.name.trim()) {
      setError('نام مشتری را وارد کنید')
      return
    }
    setBusy(true)
    try {
      await saveCustomer({ id: editing?.id, ...form })
      setFormOpen(false)
      setForm(emptyForm)
      setEditing(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ذخیره مشتری انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  const remove = async () => {
    if (!deleteTarget?.id) return
    setBusy(true)
    try {
      await deleteCustomer(deleteTarget.id)
      setDeleteTarget(null)
    } finally {
      setBusy(false)
    }
  }

  const exportList = () => {
    exportExcel('مشتریان', [
      {
        name: 'مشتریان',
        rows: filtered.map((customer) => {
          const t = totals.get(customer.id!)
          const balance = customerBalance(t?.totalSales ?? 0, t?.totalPaid ?? 0)
          return {
            'نام مشتری': customer.name,
            موبایل: customer.phone,
            آدرس: customer.address,
            'مجموع خرید': t?.totalSales ?? 0,
            'مجموع پرداخت': t?.totalPaid ?? 0,
            'مانده بدهی': balance,
            توضیحات: customer.note,
          }
        }),
      },
    ])
  }

  if (loading) {
    return (
      <>
        <PageHeader title="مشتری‌ها" />
        <LoadingBlock />
      </>
    )
  }

  return (
    <>
      <PageHeader
        title="مشتری‌ها"
        description="خرید، پرداخت و مانده بدهی هر مشتری"
        actions={
          <>
            <Button variant="secondary" onClick={exportList} disabled={!filtered.length}>
              <Download size={16} />
              خروجی اکسل
            </Button>
            <Button onClick={openCreate}>
              <Plus size={17} />
              مشتری جدید
            </Button>
          </>
        }
      />

      <Card className="p-3">
        <SearchInput
          value={search}
          onChange={setSearch}
          placeholder="جستجو با نام یا شماره موبایل…"
          className="max-w-md"
        />
      </Card>

      <Card className="mt-4 overflow-hidden">
        {filtered.length === 0 ? (
          <EmptyState
            icon={Users}
            title={search ? 'مشتری‌ای پیدا نشد' : 'هنوز مشتری‌ای ثبت نشده'}
            description={
              search
                ? 'عبارت جستجو را تغییر دهید.'
                : 'برای ثبت فروش، ابتدا مشتری را اضافه کنید.'
            }
            action={
              !search && (
                <Button onClick={openCreate}>
                  <Plus size={17} />
                  افزودن مشتری
                </Button>
              )
            }
          />
        ) : (
          <div className="scroll-x">
            <table className="w-full min-w-[720px] border-collapse">
              <thead className="bg-slate-50">
                <tr>
                  <th className="table-head">مشتری</th>
                  <th className="table-head">مجموع خرید</th>
                  <th className="table-head">پرداخت‌شده</th>
                  <th className="table-head">مانده بدهی</th>
                  <th className="table-head">عملیات</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtered.map((customer) => {
                  const t = totals.get(customer.id!)
                  const balance = customerBalance(t?.totalSales ?? 0, t?.totalPaid ?? 0)
                  return (
                    <tr key={customer.id} className="hover:bg-slate-50/60">
                      <td className="table-cell">
                        <Link to={`/customers/${customer.id}`} className="group block">
                          <span className="block font-medium text-slate-800 group-hover:text-brand-700">
                            {customer.name}
                          </span>
                          <span className="mt-0.5 block text-xs text-slate-400" dir="ltr">
                            {customer.phone || '—'}
                          </span>
                        </Link>
                      </td>
                      <td className="table-cell">{formatMoney(t?.totalSales ?? 0, settings.currency)}</td>
                      <td className="table-cell">
                        {formatMoney(t?.totalPaid ?? 0, settings.currency)}
                      </td>
                      <td className="table-cell">
                        {balance > 0 ? (
                          <Badge tone="rose">{formatMoney(balance, settings.currency)}</Badge>
                        ) : balance < 0 ? (
                          <Badge tone="sky">
                            بستانکار {formatMoney(Math.abs(balance), settings.currency)}
                          </Badge>
                        ) : (
                          <Badge tone="emerald">تسویه</Badge>
                        )}
                      </td>
                      <td className="table-cell">
                        <div className="flex items-center gap-1">
                          <Link
                            to={`/customers/${customer.id}`}
                            className="rounded-lg px-2 py-1 text-xs font-medium text-brand-700 hover:bg-brand-50"
                          >
                            جزئیات
                          </Link>
                          <button
                            type="button"
                            onClick={() => openEdit(customer)}
                            className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                            aria-label="ویرایش"
                          >
                            <Pencil size={15} />
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteTarget(customer)}
                            className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                            aria-label="حذف"
                          >
                            <Trash2 size={15} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <p className="mt-3 text-xs text-slate-400">
        {formatNumber(filtered.length)} مشتری نمایش داده می‌شود.
      </p>

      <Modal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={editing ? 'ویرایش مشتری' : 'مشتری جدید'}
        footer={
          <>
            <Button variant="secondary" onClick={() => setFormOpen(false)} disabled={busy}>
              انصراف
            </Button>
            <Button onClick={submit} disabled={busy}>
              {busy ? 'در حال ذخیره…' : 'ذخیره مشتری'}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <Field label="نام و نام خانوادگی *">
            <Input
              value={form.name}
              onChange={(event) => setForm({ ...form, name: event.target.value })}
              placeholder="مثلاً: خانم رضایی"
              autoFocus
            />
          </Field>
          <Field label="شماره موبایل">
            <Input
              value={form.phone}
              onChange={(event) => setForm({ ...form, phone: event.target.value })}
              placeholder="۰۹۱۲۱۲۳۴۵۶۷"
              dir="ltr"
              className="text-left tnum"
              inputMode="tel"
            />
          </Field>
          <Field label="آدرس">
            <Input
              value={form.address}
              onChange={(event) => setForm({ ...form, address: event.target.value })}
              placeholder="آدرس مشتری"
            />
          </Field>
          <Field label="توضیحات">
            <Textarea
              value={form.note}
              onChange={(event) => setForm({ ...form, note: event.target.value })}
              placeholder="توضیح اختیاری"
            />
          </Field>
          {error && <p className="text-sm text-rose-600">{error}</p>}
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="حذف مشتری"
        message={`مشتری «${deleteTarget?.name ?? ''}» حذف شود؟ تاریخچه فروش و پرداخت‌های او باقی می‌ماند و می‌توانید بعداً آن را در گزارش‌ها ببینید. این عملیات در لاگ ثبت می‌شود.`}
        confirmLabel="حذف مشتری"
        busy={busy}
        onConfirm={remove}
        onClose={() => setDeleteTarget(null)}
      />
    </>
  )
}
