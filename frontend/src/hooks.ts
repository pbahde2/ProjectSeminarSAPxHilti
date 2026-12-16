import { useEffect, useState } from 'react'
import { api } from './api'

/** POST a JSON body and keep the latest result. Re-runs when the body or version changes. */
export function usePost<T>(url: string | null, body: unknown, version = 0) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const key = JSON.stringify(body)

  useEffect(() => {
    if (!url) return
    let cancelled = false
    setLoading(true)
    setError(null)
    api
      .post<T>(url, JSON.parse(key))
      .then((result) => !cancelled && setData(result))
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [url, key, version])

  return { data, error, loading }
}

export function useGet<T>(url: string | null, version = 0) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    if (!url) return
    let cancelled = false
    api
      .get<T>(url)
      .then((result) => !cancelled && setData(result))
      .catch((e: Error) => !cancelled && setError(e.message))
    return () => {
      cancelled = true
    }
  }, [url, version])
  return { data, error }
}
