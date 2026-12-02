import React from 'react'
import ReactDOM from 'react-dom/client'
import '@fontsource/vazirmatn/400.css'
import '@fontsource/vazirmatn/500.css'
import '@fontsource/vazirmatn/600.css'
import '@fontsource/vazirmatn/700.css'
import './index.css'
import App from './App'
import { initDatabase } from './db/db'

const root = ReactDOM.createRoot(document.getElementById('root')!)

initDatabase()
  .then(() => {
    root.render(
      <React.StrictMode>
        <App />
      </React.StrictMode>,
    )
  })
  .catch((error: unknown) => {
    console.error(error)
    root.render(
      <div className="flex min-h-screen items-center justify-center bg-canvas p-6 text-center">
        <div className="card max-w-md p-6">
          <h1 className="text-base font-bold text-rose-700">دیتابیس محلی باز نشد</h1>
          <p className="mt-2 text-sm leading-7 text-slate-600">
            مرورگر اجازه ذخیره‌سازی محلی (IndexedDB) را نداده است. حالت ناشناس/خصوصی را ببندید یا
            تنظیمات حریم خصوصی مرورگر را بررسی کنید و صفحه را دوباره باز کنید.
          </p>
        </div>
      </div>,
    )
  })
