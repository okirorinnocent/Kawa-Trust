/** @type {import('next').NextConfig} */
const nextConfig = {
  typescript: {
    ignoreBuildErrors: true,
  },
  images: {
    unoptimized: true,
  },
  async rewrites() {
    if (process.env.NODE_ENV !== 'development') return []
    return {
      beforeFiles: [{ source: '/:path*', destination: 'http://127.0.0.1:5000/:path*' }],
    }
  },
}

export default nextConfig
