/** @type {import('next').NextConfig} */
const config = {
  output: 'export',
  trailingSlash: true,
  images: { unoptimized: true },
  devIndicators: false,
  // Next dev also needs its HMR connection to hydrate the exported app on loopback.
  allowedDevOrigins: ['127.0.0.1'],
};

export default config;
