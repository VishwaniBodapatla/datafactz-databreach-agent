import { useParams } from 'react-router-dom'

export default function Person() {
  const { id } = useParams()                 // the :id from /people/:id
  return <h1>Person #{id}</h1>
}