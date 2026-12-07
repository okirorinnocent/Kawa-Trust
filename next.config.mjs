/** @type {import('next').NextConfig} */
const platformUrl = process.env.TRUST_PLATFORM_URL?.replace(/\/+$/, '') ||
  (process.env.NODE_ENV === 'development' ? 'http://127.0.0.1:5000' : '')

const nextConfig = {
  images: {
    unoptimized: true,
  },
  async rewrites() {
    if (!platformUrl) return []
    return {
      beforeFiles: [{ source: '/:path*', destination: `${platformUrl}/:path*` }],
    }
  },
}

export default nextConfig
