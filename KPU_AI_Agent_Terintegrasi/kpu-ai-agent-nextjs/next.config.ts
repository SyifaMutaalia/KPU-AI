import type { NextConfig } from 'next';

const isDev = process.env.NODE_ENV !== 'production';
const GOOGLE = 'https://accounts.google.com/gsi/';

// Content Security Policy: hanya sumber milik aplikasi sendiri, plus Google Identity Services untuk login admin.
// 'unsafe-inline' pada script dibutuhkan skrip hidrasi Next.js; 'unsafe-eval' hanya saat pengembangan.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ''} ${GOOGLE}client`,
  `style-src 'self' 'unsafe-inline' ${GOOGLE}style`,
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "media-src 'self' blob:", // audio jawaban (fitur Dengarkan) diputar dari blob
  `connect-src 'self' ${GOOGLE}`,
  `frame-src ${GOOGLE}`,
  "frame-ancestors 'none'", // tidak boleh disisipkan di situs lain (clickjacking)
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  ...(isDev ? [] : ['upgrade-insecure-requests']),
].join('; ');

const securityHeaders = [
  { key: 'Content-Security-Policy', value: csp },
  { key: 'X-Frame-Options', value: 'DENY' },
  { key: 'X-Content-Type-Options', value: 'nosniff' },
  { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
  // Mikrofon hanya untuk halaman ini sendiri (fitur tanya dengan suara); kamera, lokasi, dan pembayaran dimatikan.
  { key: 'Permissions-Policy', value: 'microphone=(self), camera=(), geolocation=(), payment=(), usb=(), interest-cohort=()' },
  { key: 'Cross-Origin-Opener-Policy', value: 'same-origin-allow-popups' }, // popup login Google tetap berfungsi
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  async headers() {
    return [{ source: '/:path*', headers: securityHeaders }];
  },
};

export default nextConfig;
