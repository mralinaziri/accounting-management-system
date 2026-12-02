import { useMemo, useState } from 'react'
import { useLiveQuery } from 'dexie-react-hooks'
import { Download, Package, Pencil, Plus, Trash2 } from 'lucide-react'
import { db } from '../db/db'
import type { Product } from '../db/types'
import { deleteProduct, saveProduct } from '../db/queries'
import { useAppSettings } from '../context/SettingsContext'
import { formatMoney, formatNumber, toEnDigits } from '../lib/format'
import { exportExcel } from '../lib/export'
import {
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  Field,
  Input,
  LoadingBlock,
  Modal,
  NumericInput,
  PageHeader,
  SearchInput,
  Textarea,
} from '../components/ui'

interface FormState {
  name: string
  brand: string
  model: string
  category: string
  defaultPrice: number
  note: string
}

const emptyForm: FormState = {
  name: '',
  brand: '',
  model: '',
  category: '',
  defaultPrice: 0,
  note: '',
}

export default function Products() {
  const settings = useAppSettings()
  const products = useLiveQuery(() => db.products.filter((p) => !p.deletedAt).toArray(), [])
  const [search, setSearch] = useState('')
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<Product | null>(null)
  const [form, setForm] = useState<FormState>(emptyForm)
  const [error, setError] = useState('')
  const [deleteTarget, setDeleteTarget] = useState<Product | null>(null)
  const [busy, setBusy] = useState(false)

  const filtered = useMemo(() => {
    const query = toEnDigits(search.trim()).toLowerCase()
    const rows = products ?? []
    const matched = query
      ? rows.filter((product) =>
          [product.name, product.brand, product.model, product.category].some((field) =>
            field.toLowerCase().includes(query),
          ),
        )
      : rows
    return [...matched].sort((a, b) => a.name.localeCompare(b.name, 'fa'))
  }, [products, search])

  const openCreate = () => {
    setEditing(null)
    setForm(emptyForm)
    setError('')
    setFormOpen(true)
  }

  const openEdit = (product: Product) => {
    setEditing(product)
    setForm({
      name: product.name,
      brand: product.brand,
      model: product.model,
      category: product.category,
      defaultPrice: product.defaultPrice,
      note: product.note,
    })
    setError('')
    setFormOpen(true)
  }

  const submit = async () => {
    if (!form.name.trim()) {
      setError('نام کالا را وارد کنید')
      return
    }
    setBusy(true)
    try {
      await saveProduct({ id: editing?.id, ...form })
      setFormOpen(false)
      setEditing(null)
      setForm(emptyForm)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ذخیره کالا انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  const remove = async () => {
    if (!deleteTarget?.id) return
    setBusy(true)
    try {
      await deleteProduct(deleteTarget.id)
      setDeleteTarget(null)
    } finally {
      setBusy(false)
    }
  }

  const exportList = () => {
    exportExcel('کالاها', [
      {
        name: 'کالاها',
        rows: filtered.map((product) => ({
          'نام کالا': product.name,
          برند: product.brand,
          مدل: product.model,
          دسته‌بندی: product.category,
          'قیمت پیش‌فرض': product.defaultPrice,
          توضیحات: product.note,
        })),
      },
    ])
  }

  if (!products) {
    return (
      <>
        <PageHeader title="کالاها" />
        <LoadingBlock />
      </>
    )
  }

  return (
    <>
      <PageHeader
        title="کالاها"
        description="فهرست کالاها با قیمت پیش‌فرض برای ثبت سریع فروش"
        actions={
          <>
            <Button variant="secondary" onClick={exportList} disabled={!filtered.length}>
              <Download size={16} />
              خروجی اکسل
            </Button>
            <Button onClick={openCreate}>
              <Plus size={17} />
              کالای جدید
            </Button>
          </>
        }
      />

      <Card className="p-3">
        <SearchInput
          value={search}
          onChange={setSearch}
          placeholder="جستجو با نام، مدل، برند یا دسته…"
          className="max-w-md"
        />
      </Card>

      <Card className="mt-4 overflow-hidden">
        {filtered.length === 0 ? (
          <EmptyState
            icon={Package}
            title={search ? 'کالایی پیدا نشد' : 'هنوز کالایی ثبت نشده'}
            description={
              search
                ? 'عبارت جستجو را تغییر دهید.'
                : 'کالاهای پرفروش فروشگاه را اضافه کنید تا ثبت فاکتور سریع‌تر شود.'
            }
            action={
              !search && (
                <Button onClick={openCreate}>
                  <Plus size={17} />
                  افزودن کالا
                </Button>
              )
            }
          />
        ) : (
          <div className="scroll-x">
            <table className="w-full min-w-[760px] border-collapse">
              <thead className="bg-slate-50">
                <tr>
                  <th className="table-head">کالا</th>
                  <th className="table-head">برند / مدل</th>
                  <th className="table-head">دسته</th>
                  <th className="table-head">قیمت پیش‌فرض</th>
                  <th className="table-head">عملیات</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtered.map((product) => (
                  <tr key={product.id} className="hover:bg-slate-50/60">
                    <td className="table-cell font-medium text-slate-800">{product.name}</td>
                    <td className="table-cell">
                      <span className="block text-slate-600">{product.brand || '—'}</span>
                      <span className="text-xs text-slate-400">{product.model}</span>
                    </td>
                    <td className="table-cell text-slate-500">{product.category || '—'}</td>
                    <td className="table-cell">
                      {formatMoney(product.defaultPrice, settings.currency)}
                    </td>
                    <td className="table-cell">
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => openEdit(product)}
                          className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                          aria-label="ویرایش"
                        >
                          <Pencil size={15} />
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(product)}
                          className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          aria-label="حذف"
                        >
                          <Trash2 size={15} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <p className="mt-3 text-xs text-slate-400">{formatNumber(filtered.length)} کالا نمایش داده می‌شود.</p>

      <Modal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        title={editing ? 'ویرایش کالا' : 'کالای جدید'}
        footer={
          <>
            <Button variant="secondary" onClick={() => setFormOpen(false)} disabled={busy}>
              انصراف
            </Button>
            <Button onClick={submit} disabled={busy}>
              {busy ? 'در حال ذخیره…' : 'ذخیره کالا'}
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <datalist id="product-brand-options">
            {products
              ?.filter((product) => product.brand)
              .map((product) => (
                <option key={product.id} value={product.brand} />
              ))}
          </datalist>
          <Field label="نام کالا *">
            <Input
              value={form.name}
              onChange={(event) => setForm({ ...form, name: event.target.value })}
              placeholder="مثلاً: یخچال فریزر ۳۱ فوت"
              autoFocus
            />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="برند">
              <Input
                value={form.brand}
                list="product-brand-options"
                onChange={(event) => setForm({ ...form, brand: event.target.value })}
                placeholder="اسنوا"
              />
            </Field>
            <Field label="مدل">
              <Input
                value={form.model}
                onChange={(event) => setForm({ ...form, model: event.target.value })}
                placeholder="SND-... "
                dir="ltr"
                className="text-left"
              />
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="دسته‌بندی">
              <Input
                value={form.category}
                onChange={(event) => setForm({ ...form, category: event.target.value })}
                placeholder="یخچال"
              />
            </Field>
            <Field label="قیمت پیش‌فرض">
              <NumericInput
                value={form.defaultPrice}
                onValueChange={(defaultPrice) => setForm({ ...form, defaultPrice })}
                placeholder="۰"
                words
                currency={settings.currency}
              />
            </Field>
          </div>
          <Field label="توضیحات">
            <Textarea
              value={form.note}
              onChange={(event) => setForm({ ...form, note: event.target.value })}
              placeholder="رنگ، ظرفیت، گارانتی…"
            />
          </Field>
          {error && <p className="text-sm text-rose-600">{error}</p>}
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="حذف کالا"
        message={`کالای «${deleteTarget?.name ?? ''}» حذف شود؟ فاکتورهای قبلی دست‌نخورده می‌مانند و این عملیات در لاگ ثبت می‌شود.`}
        confirmLabel="حذف کالا"
        busy={busy}
        onConfirm={remove}
        onClose={() => setDeleteTarget(null)}
      />
    </>
  )
}
