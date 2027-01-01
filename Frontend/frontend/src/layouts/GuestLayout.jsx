import { useAuth } from '../context/AuthContext'
import { useTitle } from '../lib/hooks'

export default function GuestLayout({ title, children }) {
  const { config } = useAuth()
  useTitle(title)

  return (
    <div className="grid min-h-screen grid-rows-[auto_1fr] lg:grid-cols-2 lg:grid-rows-1">
      <header className="flex flex-col justify-center gap-4 bg-bar px-6 py-8 text-bar-ink lg:px-16">
        <div className="flex items-center gap-2.5 font-semibold">
          <img src="/favicon.svg" alt="" width="28" height="28" className="rounded ring-1 ring-bar-dim/40" />
          {config.app_name}
        </div>
        <h1 className="max-w-lg lg:text-xl">
          Support tickets, sorted by an AI that acts alone only where your team has already shown it to be right.
        </h1>
      </header>
      <main className="mx-auto w-full max-w-md space-y-6 self-center px-4 py-8">{children}</main>
    </div>
  )
}
