import { LoaderCircle, ShieldAlert, X } from 'lucide-react'
import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState } from 'react'
import { errorMessage } from '../api/client'

export function Modal({ title, description, children, onClose, onSubmit, submitLabel, danger = false }: {
  title: string
  description?: string
  children?: ReactNode
  onClose: () => void
  onSubmit: (data: FormData) => Promise<void>
  submitLabel: string
  danger?: boolean
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const submission = useRef(false)
  const titleId = useId()
  const descriptionId = useId()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submission.current) return
    submission.current = true
    setBusy(true)
    setError('')
    try {
      await onSubmit(new FormData(event.currentTarget))
      onClose()
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      submission.current = false
      setBusy(false)
    }
  }

  return (
    <dialog
      ref={dialog} className="modal" aria-labelledby={titleId}
      aria-describedby={description ? descriptionId : undefined}
      onCancel={(event) => { event.preventDefault(); if (!busy) onClose() }}
    >
      <form onSubmit={submit}>
        <div className="modal-header">
          <div>
            <h2 id={titleId}>{danger && <ShieldAlert size={20} aria-hidden="true" />} {title}</h2>
            {description && <p id={descriptionId}>{description}</p>}
          </div>
          <button type="button" className="icon-button" aria-label="Đóng" disabled={busy} onClick={onClose}><X size={20} /></button>
        </div>
        <div className="modal-body">
          <fieldset disabled={busy} className="fields">{children}</fieldset>
          {error && <p className="form-error" role="alert">{error}</p>}
        </div>
        <div className="modal-footer">
          <button type="button" className="button secondary" disabled={busy} onClick={onClose}>Hủy</button>
          <button type="submit" className={`button ${danger ? 'danger' : 'primary'}`} disabled={busy}>
            {busy && <LoaderCircle className="animate-spin" size={16} />}
            {busy ? 'Đang xử lý' : submitLabel}
          </button>
        </div>
      </form>
    </dialog>
  )
}
