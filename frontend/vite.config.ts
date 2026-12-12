/// <reference types="vitest" />
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    host: true, // listen on 0.0.0.0 so the app is reachable over LAN / Wi-Fi
    // Vite rejects unknown Host headers (403). Allow VS Code port forwarding (dev tunnels).
    // Add a domain here if you reach the app through another hostname.
    allowedHosts: ['.devtunnels.ms'],
    port: 5260,
    strictPort: true,
    proxy: { '/api': { target: process.env.VITE_PROXY_TARGET || 'http://localhost:8070', changeOrigin: true } },
  },
  build: { sourcemap: false, chunkSizeWarningLimit: 1500 },
  test: { environment: 'jsdom', globals: true, setupFiles: './src/setupTests.ts' },
});
