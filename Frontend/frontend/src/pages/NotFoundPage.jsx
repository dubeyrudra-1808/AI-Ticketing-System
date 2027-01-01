import { Link } from 'react-router-dom'
import { Page } from '../components/ui'

export default function NotFoundPage() {
  return (
    <Page title="Page not found" intro="This address does not exist, or your account cannot open it.">
      <Link to="/tickets" className="btn">
        Go to tickets
      </Link>
    </Page>
  )
}
