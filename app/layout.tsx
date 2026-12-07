import type { Metadata, Viewport } from 'next'
import './globals.css'

export const metadata: Metadata = {
  title: 'Kawa Trust — Uganda Digital Trust Workspace',
  description: 'A human-reviewed digital trust and trustworthy AI demonstration for Uganda.',
}

export const viewport: Viewport = {
  colorScheme: 'light',
  themeColor: '#f6f8f6',
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    <html lang="en">
      <body className="antialiased">
        {children}
      </body>
    </html>
  )
}
