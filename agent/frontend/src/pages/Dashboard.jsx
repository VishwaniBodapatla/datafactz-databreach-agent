import { useEffect, useState } from 'react'
import { api } from '../api.js'

export default function Dashboard() {
  const [data, setData] = useState(null)      // the API answer
  const [error, setError] = useState(null)    // or what went wrong

  useEffect(() => {                           // runs once, when the page opens
    api.summary().then(setData).catch(e => setError(e.message))
  }, [])

  if (error) return <p className="error">Could not load the summary: {error}</p>
  if (!data) return <p>Loading…</p>

  return (
    <>
      <h1>Dashboard</h1>
      <pre>{JSON.stringify(data, null, 2)}</pre>
    </>
  )
}