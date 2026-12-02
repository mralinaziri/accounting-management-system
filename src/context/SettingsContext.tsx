import { createContext, useContext, type ReactNode } from 'react'
import type { AppSettings } from '../db/types'

const SettingsContext = createContext<AppSettings | null>(null)

export function SettingsProvider({
  value,
  children,
}: {
  value: AppSettings
  children: ReactNode
}) {
  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>
}

export function useAppSettings(): AppSettings {
  const settings = useContext(SettingsContext)
  if (!settings) throw new Error('SettingsProvider یافت نشد')
  return settings
}
