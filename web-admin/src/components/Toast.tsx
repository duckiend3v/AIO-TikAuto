import { CheckCircle2, CircleAlert, X } from 'lucide-react'
import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from 'react'

type Kind = 'success' | 'error'
interface Notification { id: number; message: string; kind: Kind }
type Notify = (message: string, kind?: Kind) => void
const ToastContext = createContext<Notify | null>(null)
let sequence = 0

function Toast({ item, dismiss }: { item: Notification; dismiss: (id: number) => void }) {
  useEffect(() => {
    const timer = window.setTimeout(() => dismiss(item.id), 5000)
    return () => window.clearTimeout(timer)
  }, [dismiss, item.id])

  const Icon = item.kind === 'success' ? CheckCircle2 : CircleAlert
  return (
    <div className={item.kind === 'success' ? 'toast' : 'toast toast-error'} role={item.kind === 'success' ? 'status' : 'alert'}>
      <Icon size={20} aria-hidden="true" />
      <p>{item.message}</p>
      <button className="icon-button" type="button" aria-label="Đóng thông báo" onClick={() => dismiss(item.id)}>
        <X size={16} />
      </button>
    </div>
  )
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Notification[]>([])
  const dismiss = useCallback((id: number) => setItems((current) => current.filter((item) => item.id !== id)), [])
  const notify = useCallback<Notify>((message, kind = 'success') => {
    const id = ++sequence
    setItems((current) => [...current.slice(-3), { id, message, kind }])
  }, [])

  return (
    <ToastContext.Provider value={notify}>
      {children}
      <div className="toast-region">
        {items.map((item) => <Toast key={item.id} item={item} dismiss={dismiss} />)}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast() {
  const notify = useContext(ToastContext)
  if (!notify) throw new Error('ToastProvider is required.')
  return notify
}
