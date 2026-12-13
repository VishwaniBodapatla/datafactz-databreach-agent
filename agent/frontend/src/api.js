// api.js — the only file that knows the API's URLs.
const BASE = '/api/v1'

async function request(path, options = {}) {
  const res = await fetch(BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!res.ok) {
    let detail = res.statusText
    try { detail = (await res.json()).detail ?? detail } catch { /* not JSON */ }
    throw new Error(`${res.status}: ${detail}`)
  }
  return res.json()
}

// drop empty filters, so ?search=&risk= is not sent
function query(params) {
  const clean = Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
  return clean.length ? '?' + new URLSearchParams(clean) : ''
}

export const api = {
  health:   ()             => request('/health'),
  summary:  ()             => request('/summary'),
  exposure: (params = {})  => request('/exposure' + query(params)),
  person:   (id)           => request(`/people/${id}`),
  reviews:  (status = 'open') => request('/reviews' + query({ status })),
  decide:   (id, body)     => request(`/reviews/${id}/decide`, { method: 'POST', body: JSON.stringify(body) }),
  runs:     ()             => request('/runs'),
  startRun: (body)         => request('/runs', { method: 'POST', body: JSON.stringify(body) }),
  qa:       (params = {})  => request('/qa' + query(params)),
}