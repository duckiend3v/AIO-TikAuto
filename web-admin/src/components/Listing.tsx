import { ChevronLeft, ChevronRight, Inbox, LoaderCircle, RefreshCw } from 'lucide-react'
import { type ReactNode, useEffect, useState } from 'react'
import type { Page } from '../api/adminApi'
import { errorMessage } from '../api/client'

type Load<T> = (cursor: string | null, signal: AbortSignal) => Promise<Page<T>>

export function useCursorPage<T>(load: Load<T>) {
  const [history, setHistory] = useState<(string | null)[]>([null])
  const [version, setVersion] = useState(0)
  const [result, setResult] = useState<{
    version: number
    load: Load<T>
    cursor: string | null
    page?: Page<T>
    error?: string
  }>()
  const cursor = history[history.length - 1]

  useEffect(() => {
    const controller = new AbortController()
    load(cursor, controller.signal).then(
      (page) => {
        if (!controller.signal.aborted) setResult({ load, cursor, version, page })
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setResult({ load, cursor, version, error: errorMessage(error) })
      },
    )
    return () => controller.abort()
  }, [cursor, load, version])

  const current = result?.load === load && result.cursor === cursor && result.version === version
    ? result : undefined
  const nextCursor = current?.page?.next_cursor

  return {
    items: current?.page?.items ?? [],
    error: current?.error,
    loading: !current,
    page: history.length,
    hasNext: Boolean(nextCursor),
    next: () => { if (nextCursor) setHistory((previous) => [...previous, nextCursor]) },
    previous: () => setHistory((previous) => previous.length > 1 ? previous.slice(0, -1) : previous),
    first: () => setHistory((previous) => previous.length === 1 ? previous : [null]),
    reload: () => setVersion((previous) => previous + 1),
  }
}

export function PageHeading({ title, description, actions }: {
  title: string
  description: string
  actions?: ReactNode
}) {
  return (
    <div className="page-heading">
      <div><h1>{title}</h1><p>{description}</p></div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

export function ReloadButton({ reload }: { reload: () => void }) {
  return <button type="button" className="button secondary" onClick={reload}><RefreshCw size={16} /> Làm mới</button>
}

export function Listing<T>({ listing, empty, children }: {
  listing: ReturnType<typeof useCursorPage<T>>
  empty: string
  children: ReactNode
}) {
  return (
    <>
      {listing.loading ? <div className="table-state" role="status"><LoaderCircle className="animate-spin" size={23} /> Đang tải dữ liệu</div>
        : listing.error ? <div className="table-state" role="alert">
          <p>{listing.error}</p>
          <button className="button secondary" onClick={() => { listing.first(); listing.reload() }}>Tải lại</button>
        </div>
        : listing.items.length === 0 ? <div className="table-state"><Inbox size={25} /><p>{empty}</p></div>
        : <div className="table-scroll">{children}</div>}
      <div className="pagination">
        <span>{listing.loading || listing.error ? 'Trang' : `${listing.items.length} bản ghi · Trang`} {listing.page}</span>
        <div className="flex gap-2">
          <button type="button" className="button secondary small" disabled={listing.page <= 1 || listing.loading} onClick={listing.previous}>
            <ChevronLeft size={15} aria-hidden="true" /> Trước
          </button>
          <button type="button" className="button secondary small" disabled={!listing.hasNext} onClick={listing.next}>
            Tiếp <ChevronRight size={15} aria-hidden="true" />
          </button>
        </div>
      </div>
    </>
  )
}

const badgeColors = {
  green: 'badge-green',
  red: 'badge-red',
  neutral: 'badge-neutral',
  purple: 'badge-purple',
}

export function Badge({ tone, children, dot = false }: {
  tone: 'green' | 'red' | 'neutral' | 'purple'
  children: ReactNode
  dot?: boolean
}) {
  return <span className={`badge ${badgeColors[tone]}`}>{dot && <span aria-hidden="true" className="badge-dot" />}{children}</span>
}

const dateFormat = new Intl.DateTimeFormat('vi-VN', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
})

export function displayDate(value: string | null | undefined) {
  return value ? dateFormat.format(new Date(value)) : '—'
}

export function localDateInput(date: Date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}

export function suggestedExpiry(value?: string) {
  const start = Math.max(Date.now(), value ? Date.parse(value) : 0)
  const date = new Date(start)
  date.setDate(date.getDate() + 30)
  return localDateInput(date)
}

export function readExpiry(value: string) {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime()) || date.getTime() <= Date.now()) {
    throw new Error('Hạn sử dụng phải nằm trong tương lai.')
  }
  return date.toISOString()
}

export const uuidPattern = '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'
